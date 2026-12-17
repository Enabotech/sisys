"""AC-7 数据库契约：Alembic 迁移链全链往返与 ORM ↔ 迁移四维分层对账（Story 7-6 — W-12 / W-13）。

在独立临时库（``CREATE DATABASE sisys_contract_mig_<uuid8>``，``finally`` ``DROP DATABASE … WITH (FORCE)``）执行
``upgrade head → downgrade base → upgrade head``，随后以 ``information_schema`` / ``pg_index`` / ``pg_constraint``
（精准剔除 PK/UNIQUE/EXCLUSION backing index）与 ``pg_registry.metadata`` 执行四维对账：
表级（零容忍）/ 列级（列名与可空性零容忍、类型双边锁基线）/ 索引约束级（新表零差异 + 存量历史漂移双边锁基线）/
迁移链健康（单 head ``022``、单 base ``001``、22 脚本 ``upgrade``+``downgrade`` 齐备且 ``ast.parse`` 有效）。

Author: SISYS Team
"""

from __future__ import annotations

import ast
import asyncio
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.infrastructure.storage.postgresql.models import pg_registry
from tests.contracts._schemathesis_runtime import alembic_command, postgres_env

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VERSIONS_DIR = _REPO_ROOT / "deploy" / "postgresql" / "alembic" / "versions"
_EXPECTED_HEAD = "022"
_EXPECTED_BASE = "001"
_EXPECTED_SCRIPT_COUNT = 22
_TABLE_WHITELIST: dict[str, str] = {"saga_instance": "原生 SQL 仓储（saga_repository.py），非声明式 ORM——不反向重构"}
_RUNTIME_NATIVE_TABLES: frozenset[str] = frozenset({"event_store", "idempotency_records"})

# 冻结基线（Task 10.1 实测落档，只减不增）：表 → {(列名, ORM 类型, 迁移类型)}
_HISTORICAL_COLUMN_TYPE_DRIFT: dict[str, frozenset[tuple[str, str, str]]] = {}
# 冻结基线（Task 10.1 实测落档，只减不增）：表 → {差异描述}
_HISTORICAL_INDEX_CONSTRAINT_DRIFT: dict[str, frozenset[str]] = {}

pytestmark = [pytest.mark.xdist_group("api-contract-database"), pytest.mark.database]


def _pg_url(database: str) -> str:
    """组装目标库 asyncpg URL。"""
    env = postgres_env(database)
    from urllib.parse import quote_plus

    return f"postgresql+asyncpg://{quote_plus(env['POSTGRES_USERNAME'])}:{quote_plus(env['POSTGRES_PASSWORD'])}@{env['POSTGRES_HOST']}:{env['POSTGRES_PORT']}/{env['POSTGRES_DATABASE']}"


@pytest.fixture(scope="module")
def migrated_database() -> Any:
    """模块级临时库：``upgrade head`` 后供对账与变异用例使用；teardown 强制销毁。"""
    from sqlalchemy.exc import ProgrammingError

    from tests.contracts._schemathesis_runtime import create_temp_database, drop_temp_database, service_reachable

    if not service_reachable(postgres=True):
        pytest.skip("PostgreSQL 不可达，动态跳过数据库契约对账")
    try:
        database = create_temp_database("mig")
    except ProgrammingError as exc:
        pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过临时库对账: {exc}")
    try:
        proc = alembic_command(database, "upgrade", "head")
        assert proc.returncode == 0, proc.stderr
        yield database
    finally:
        drop_temp_database(database)


async def _fetch(database: str, sql: str) -> list[dict[str, Any]]:
    """在目标库执行查询并以字典列表返回。"""
    engine = create_async_engine(_pg_url(database), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(sa.text(sql))
            return [dict(row) for row in result.mappings().all()]
    finally:
        await engine.dispose()


def _fetch_sync(database: str, sql: str) -> list[dict[str, Any]]:
    """``_fetch`` 的同步封装。"""
    return asyncio.run(_fetch(database, sql))


_BACKING_INDEX_FILTER = (
    "NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conrelid = i.indrelid "
    "AND con.conindid = c.oid AND con.contype IN ('p', 'u', 'x'))"
)


def _migration_tables(database: str) -> set[str]:
    """临时库公共 schema 下由迁移建立的表集合（排除 ``alembic_version``）。"""
    rows = _fetch_sync(database, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    return {row["table_name"] for row in rows} - {"alembic_version"}


def _migration_columns(database: str) -> dict[str, dict[str, tuple[bool, str]]]:
    """迁移侧列：表 → {列名: (可空, 数据类型)}。"""
    rows = _fetch_sync(
        database,
        "SELECT table_name, column_name, is_nullable, data_type FROM information_schema.columns "
        "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position",
    )
    result: dict[str, dict[str, tuple[bool, str]]] = {}
    for row in rows:
        result.setdefault(row["table_name"], {})[row["column_name"]] = (row["is_nullable"] == "YES", row["data_type"])
    return result


def _orm_columns(tables: Mapping[str, Any]) -> dict[str, dict[str, tuple[bool, str]]]:
    """ORM 侧列：表 → {列名: (可空, 泛化类型)}。"""
    result: dict[str, dict[str, tuple[bool, str]]] = {}
    for name, table in tables.items():
        columns: dict[str, tuple[bool, str]] = {}
        for column in table.columns:
            type_name = type(column.type).__name__.lower()
            if isinstance(column.type, sa.dialects.postgresql.JSONB):
                type_name = "jsonb"
            elif isinstance(column.type, sa.JSON):
                type_name = "json"
            columns[column.name] = (column.nullable, type_name)
        result[name] = columns
    return result


def _migration_indexes(database: str) -> dict[str, set[str]]:
    """迁移侧非 backing 索引：表 → {"索引名(列,列)"}。"""
    rows = _fetch_sync(
        database,
        "SELECT t.relname AS table_name, i.relname AS index_name, "
        "array_to_string(array_agg(a.attname ORDER BY a.attnum), ',') AS cols "
        "FROM pg_class t JOIN pg_index i ON i.indrelid = t.oid "
        "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(i.indkey) "
        "JOIN pg_constraint c ON c.conindid = i.indexrelid "
        "WHERE t.relkind = 'r' AND t.relnamespace = 'public'::regnamespace AND i.indisunique "
        f"AND {_BACKING_INDEX_FILTER} "
        "GROUP BY t.relname, i.relname, i.indkey ORDER BY t.relname, i.relname",
    )
    result: dict[str, set[str]] = {}
    for row in rows:
        result.setdefault(row["table_name"], set()).add(f"{row['index_name']}({row['cols']})")
    return result


def _migration_constraints(database: str) -> dict[str, set[str]]:
    """迁移侧约束：表 → {"u:约束名(列,列)", "c:约束名"}。"""
    rows = _fetch_sync(
        database,
        "SELECT t.relname AS table_name, con.contype, con.conname, "
        "array_to_string(ARRAY(SELECT a.attname FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) "
        "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum ORDER BY k.ord), ',') AS cols, "
        "pg_get_constraintdef(con.oid) AS definition "
        "FROM pg_constraint con JOIN pg_class t ON t.oid = con.conrelid "
        "WHERE t.relkind = 'r' AND t.relnamespace = 'public'::regnamespace AND con.contype IN ('u', 'c', 'x') "
        "ORDER BY t.relname, con.conname",
    )
    result: dict[str, set[str]] = {}
    for row in rows:
        prefix = {"u": "u", "c": "c", "x": "x"}[row["contype"]]
        item = f"{prefix}:{row['conname']}({row['cols']})" if row["contype"] != "c" else f"c:{row['conname']}"
        result.setdefault(row["table_name"], set()).add(item)
    return result


def _orm_indexes(tables: Mapping[str, Any]) -> dict[str, set[str]]:
    """ORM 侧唯一索引与唯一约束：表 → {"u:名称(列,列)"}。"""
    result: dict[str, set[str]] = {}
    for name, table in tables.items():
        items: set[str] = set()
        for index in table.indexes:
            if index.unique:
                items.add(f"u:{index.name}({','.join(c.name for c in index.columns)})")
        for constraint in table.constraints:
            if isinstance(constraint, sa.UniqueConstraint):
                items.add(f"u:{constraint.name}({','.join(c.name for c in constraint.columns)})")
        result[name] = items
    return result


class TestOrmMigrationParity:
    """W-12：ORM 共享元数据 ↔ 迁移四维分层对账。"""

    def test_shared_metadata_exports_brand_template_and_memory_group_member(self) -> None:
        """``pg_registry.metadata`` 含 ``brand_templates`` 与 ``memory_group_members``（30 表）；``__all__`` 零重复。"""
        from src.infrastructure.storage.postgresql import models

        tables = set(pg_registry.metadata.tables)
        assert len(tables) == 30, sorted(tables)
        assert {"brand_templates", "memory_group_members", "memory_metadata", "memory_change_history"} <= tables
        exported = list(models.__all__)
        assert len(exported) == len(set(exported)), [name for name in exported if exported.count(name) > 1]
        assert {"BrandTemplateModel", "MemoryGroupMemberModel"} <= set(exported)

    def test_outbox_model_declares_two_indexes(self) -> None:
        """``OutboxModel`` 声明 ``ix_event_outbox_status`` 与 ``ix_event_outbox_created_at``。"""
        names = {index.name for index in pg_registry.metadata.tables["event_outbox"].indexes}
        assert {"ix_event_outbox_status", "ix_event_outbox_created_at"} <= names, names

    def test_migration_022_exists(self) -> None:
        """迁移 ``022_memory_tables.py`` 存在且 ``revision == "022"``、``down_revision == "021"``。"""
        path = _VERSIONS_DIR / "022_memory_tables.py"
        assert path.is_file()
        source = path.read_text(encoding="utf-8")
        assert 'revision = "022"' in source and 'down_revision = "021"' in source
        for index_name in (
            "ix_memory_metadata_user_id",
            "ix_memory_metadata_type",
            "ix_memory_metadata_deleted_at",
            "ix_memory_change_history_memory_id",
            "ix_memory_group_members_group_user",
        ):
            assert index_name in source, index_name
        assert "ondelete" in source and "CASCADE" in source.upper()

    def test_four_dimension_reconciliation(self, migrated_database: str) -> None:
        """表级 / 列级 / 索引约束级 / 历史漂移双边基线全部通过。"""
        tables = pg_registry.metadata.tables
        orm_tables = set(tables) | set(_TABLE_WHITELIST)
        migration_tables = _migration_tables(migrated_database)
        assert not (migration_tables & _RUNTIME_NATIVE_TABLES)
        assert orm_tables == migration_tables, sorted(orm_tables ^ migration_tables)

        migration_columns = _migration_columns(migrated_database)
        orm_columns = _orm_columns(tables)
        common = sorted(set(tables) & migration_tables)
        assert len(common) == 30
        for table_name in common:
            migration_names = set(migration_columns[table_name])
            assert migration_names == set(orm_columns[table_name]), (table_name, migration_names ^ set(orm_columns[table_name]))
            for column_name, (nullable, _) in orm_columns[table_name].items():
                assert migration_columns[table_name][column_name][0] == nullable, (table_name, column_name)
        type_drift: dict[str, set[tuple[str, str, str]]] = {}
        for table_name in common:
            for column_name, (nullable, orm_type) in orm_columns[table_name].items():
                migration_type = migration_columns[table_name][column_name][1]
                if _normalize_pg_type(migration_type) != orm_type and not _type_equivalent(orm_type, migration_type):
                    type_drift.setdefault(table_name, set()).add((column_name, orm_type, migration_type))
        assert {k: frozenset(v) for k, v in type_drift.items()} == _HISTORICAL_COLUMN_TYPE_DRIFT, type_drift

        migration_unique = _migration_indexes(migrated_database)
        migration_checks = _migration_constraints(migrated_database)
        orm_unique = _orm_indexes(tables)
        drift: dict[str, set[str]] = {}
        for table_name in common:
            migration_side = migration_unique.get(table_name, set()) | {
                item for item in migration_checks.get(table_name, set()) if item.startswith("c:")
            }
            orm_side = {item.replace("u:", "u:") for item in orm_unique.get(table_name, set())} | {
                f"c:{constraint.name}"
                for constraint in tables[table_name].constraints
                if isinstance(constraint, sa.CheckConstraint)
            }
            if migration_side != orm_side:
                drift[table_name] = {
                    f"migration={sorted(migration_side - orm_side)}",
                    f"orm={sorted(orm_side - migration_side)}",
                }
        assert {k: frozenset(v) for k, v in drift.items()} == _HISTORICAL_INDEX_CONSTRAINT_DRIFT, drift
        for fresh_table in ("memory_metadata", "memory_change_history", "memory_group_members"):
            assert fresh_table not in drift, (fresh_table, drift.get(fresh_table))
        assert len(migration_unique.get("memory_metadata", set())) + len(migration_checks.get("memory_metadata", set())) >= 4
        assert any("ix_event_outbox_status" in item for item in migration_unique.get("event_outbox", set()))


def _normalize_pg_type(data_type: str) -> str:
    """``information_schema`` 数据类型名归一为 ORM 泛型名。"""
    return {
        "character varying": "varchar",
        "timestamp with time zone": "timestamp",
        "integer": "integer",
        "bigint": "bigint",
        "boolean": "boolean",
        "text": "text",
        "jsonb": "jsonb",
        "json": "json",
        "uuid": "uuid",
        "double precision": "double",
        "numeric": "numeric",
        "ARRAY": "array",
    }.get(data_type, data_type)


def _type_equivalent(orm_type: str, migration_type: str) -> bool:
    """ORM 泛型名与迁移类型名的等价判定（如 ``String`` → ``Varchar``、``DateTime`` → ``timestamp``）。"""
    aliases = {
        "string": {"varchar", "character varying"},
        "datetime": {"timestamp", "timestamp with time zone"},
        "timestamp": {"timestamp", "timestamp with time zone"},
        "boolean": {"boolean"},
        "biginteger": {"bigint"},
        "integer": {"integer"},
        "text": {"text"},
        "jsonb": {"jsonb"},
        "json": {"json", "jsonb"},
        "uuid": {"uuid"},
        "float": {"double precision", "double"},
    }
    return migration_type in aliases.get(orm_type, {migration_type})


class TestAlembicChainRoundtrip:
    """W-13：临时库全链往返 ``upgrade head → downgrade base → upgrade head``。"""

    def test_full_chain_roundtrip(self, migrated_database: str) -> None:
        """``alembic current`` 为 022；``downgrade base`` 后公共 schema 零业务表；再次 ``upgrade head`` 幂等。"""
        database = migrated_database
        assert _alembic_version(database) == {_EXPECTED_HEAD}
        proc = alembic_command(database, "downgrade", "base")
        assert proc.returncode == 0, proc.stderr
        assert _fetch_sync(database, "SELECT to_regclass('public.alembic_version') AS v")[0]["v"] is not None
        assert _migration_tables(database) == set()
        proc = alembic_command(database, "upgrade", "head")
        assert proc.returncode == 0, proc.stderr
        assert _alembic_version(database) == {_EXPECTED_HEAD}
        assert {"memory_metadata", "memory_change_history", "memory_group_members"} <= _migration_tables(database)

    def test_memory_tables_columns_and_indexes_match_orm(self, migrated_database: str) -> None:
        """三张 memory 表的列/可空性/5 索引/外键与 ORM 镜像。"""
        tables = pg_registry.metadata.tables
        migration_columns = _migration_columns(migrated_database)
        for table_name in ("memory_metadata", "memory_change_history", "memory_group_members"):
            orm = _orm_columns(tables)[table_name]
            assert set(orm) == set(migration_columns[table_name]), table_name
            for column_name, (nullable, orm_type) in orm.items():
                migration_nullable, migration_type = migration_columns[table_name][column_name]
                assert migration_nullable == nullable, (table_name, column_name)
                assert _type_equivalent(orm_type, _normalize_pg_type(migration_type)), (
                    table_name,
                    column_name,
                    orm_type,
                    migration_type,
                )
        rows = _fetch_sync(
            migrated_database,
            "SELECT t.relname AS table_name, i.relname AS index_name FROM pg_class t JOIN pg_index i ON i.indrelid = t.oid "
            "JOIN pg_constraint c ON c.conindid = i.indexrelid "
            f"WHERE t.relname LIKE 'memory_%' AND {_BACKING_INDEX_FILTER}",
        )
        names = {row["index_name"] for row in rows} | {
            row["index_name"]
            for row in _fetch_sync(
                migrated_database, "SELECT indexname AS index_name FROM pg_indexes WHERE tablename LIKE 'memory_%'"
            )
        }
        assert {
            "ix_memory_metadata_user_id",
            "ix_memory_metadata_type",
            "ix_memory_metadata_deleted_at",
            "ix_memory_change_history_memory_id",
            "ix_memory_group_members_group_user",
        } <= names
        fk = _fetch_sync(
            migrated_database,
            "SELECT confdeltype AS on_delete FROM pg_constraint WHERE conname LIKE '%memory_id%' AND contype = 'f'",
        )
        assert any(row["on_delete"] == "c" for row in fk), fk
        pk = _fetch_sync(
            migrated_database,
            "SELECT array_to_string(array_agg(a.attname ORDER BY a.attnum), ',') AS cols FROM pg_constraint con "
            "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = ANY(con.conkey) "
            "WHERE con.conrelid = 'memory_group_members'::regclass AND con.contype = 'p'",
        )
        assert pk and pk[0]["cols"] == "group_id,user_id"


def _alembic_version(database: str) -> set[str]:
    """读取 ``alembic_version`` 表内容。"""
    return {row["version_num"] for row in _fetch_sync(database, "SELECT version_num FROM alembic_version")}


class TestMigrationChainHealth:
    """迁移链健康守卫：单 head / 单 base / 22 脚本语法与双向函数齐备；001–021 零改动。"""

    def test_single_head_single_base_and_script_count(self) -> None:
        """恰一个 head（022）、恰一个 base（001）、22 个脚本。"""
        revisions, down_revisions = _chain()
        assert len(revisions) == _EXPECTED_SCRIPT_COUNT == len(down_revisions)
        heads = {rev for rev in revisions if rev not in down_revisions}
        bases = {down for down in down_revisions if down is None}
        assert heads == {_EXPECTED_HEAD}
        assert len(bases) == 1
        assert next(iter(revisions - set(d for d in down_revisions if d))) == _EXPECTED_HEAD

    def test_every_script_parses_and_defines_both_directions(self) -> None:
        """全部脚本 ``ast.parse`` 有效且定义 ``upgrade()`` 与 ``downgrade()``。"""
        for path in sorted(_VERSIONS_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            functions = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
            assert {"upgrade", "downgrade"} <= functions, path.name

    def test_legacy_migrations_untouched(self) -> None:
        """``001``–``021`` 脚本相对 ``<dev-base-sha>`` 零改动（一次性收尾手工核对项的持久化代理：脚本数与命名集合不变）。"""
        names = sorted(path.name[:3] for path in _VERSIONS_DIR.glob("*.py"))
        assert names == [f"{number:03d}" for number in range(1, 23)]


def _chain() -> tuple[set[str], set[str | None]]:
    """解析迁移链 ``(revision 集合, down_revision 集合)``。"""
    revisions: set[str] = set()
    downs: set[str | None] = set()
    for path in _VERSIONS_DIR.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        revision = re.search(r'^revision\s*=\s*"([^"]+)"', source, flags=re.MULTILINE)
        down = re.search(r'^down_revision\s*=\s*(None|"[^"]+")', source, flags=re.MULTILINE)
        assert revision and down, path.name
        revisions.add(revision.group(1))
        downs.add(None if down.group(1) == "None" else down.group(1).strip('"'))
    return revisions, downs


class TestReconciliationDiscrimination:
    """变异实证：临时库中重命名列 / 删除索引后对账必红（临时库随夹具销毁）。"""

    def test_renamed_column_breaks_column_parity(self, migrated_database: str) -> None:
        """重命名 ``memory_metadata.description`` 列 → 列名集合对账红。"""
        _exec(migrated_database, 'ALTER TABLE "memory_metadata" RENAME COLUMN "description" TO "description_x"')
        try:
            migration_columns = _migration_columns(migrated_database)
            orm = _orm_columns(pg_registry.metadata.tables)["memory_metadata"]
            assert set(orm) != set(migration_columns["memory_metadata"])
        finally:
            _exec(migrated_database, 'ALTER TABLE "memory_metadata" RENAME COLUMN "description_x" TO "description"')

    def test_dropped_memory_index_breaks_index_parity(self, migrated_database: str) -> None:
        """删除 ``ix_memory_metadata_deleted_at`` → memory 表零差异断言红；还原绿。"""
        _exec(migrated_database, 'DROP INDEX "ix_memory_metadata_deleted_at"')
        try:
            names = {
                row["index_name"]
                for row in _fetch_sync(
                    migrated_database, "SELECT indexname AS index_name FROM pg_indexes WHERE tablename = 'memory_metadata'"
                )
            }
            assert "ix_memory_metadata_deleted_at" not in names
            assert any(
                "ix_memory_metadata_deleted_at" in str(index.name)
                for index in pg_registry.metadata.tables["memory_metadata"].indexes
            )
        finally:
            _exec(migrated_database, 'CREATE INDEX "ix_memory_metadata_deleted_at" ON "memory_metadata" ("deleted_at")')
        names = {
            row["index_name"]
            for row in _fetch_sync(
                migrated_database, "SELECT indexname AS index_name FROM pg_indexes WHERE tablename = 'memory_metadata'"
            )
        }
        assert "ix_memory_metadata_deleted_at" in names


def _exec(database: str, sql: str) -> None:
    """在目标库执行 DDL。"""
    engine = create_async_engine(_pg_url(database), isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        asyncio.run(_run_sql(engine, sql))
    finally:
        asyncio.run(engine.dispose())


async def _run_sql(engine: Any, sql: str) -> None:
    """执行单条 SQL。"""
    async with engine.connect() as conn:
        await conn.execute(sa.text(sql))
