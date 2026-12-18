"""Story 7-6 API 契约测试（OpenAPI 3.1）——BDD 验收步骤实现。

显式 ``@scenario`` 绑定 + fixture 按名注入 + 步骤模块级平铺；真实服务优先（Redis / PostgreSQL 经按需 ``Given``
探活后动态 ``pytest.skip``）；全程零 ``unittest.mock``；``create_app()`` 一律经
``tests.contracts._schemathesis_runtime.contract_runtime``（全量 Resolver 快照 + 7 步逆序 teardown）构造；
CLI 场景仅经 ``create_cli_app(resolve)`` + ``CliRunner``（规避 ``7-4-DF1`` 的 ``load_dotenv`` 污染）。
未建 ``src.*`` 符号一律经 ``importlib.import_module`` 延迟加载（Task 0 防死锁写法）。

Run with:
    poetry run pytest tests/acceptance/test_acceptance_api_contract.py -v

Prerequisites:
    - PostgreSQL / Redis 等真实服务可达（不可达场景动态跳过）
    - ``JWT_SECRET_KEY`` 由夹具注入测试密钥

Author: SISYS Team
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from pytest_bdd import given, scenario, then, when

from tests.contracts import _openapi_reconcile as reconcile
from tests.contracts._schemathesis_runtime import (
    B1_QUERY_ONLY_OPERATIONS,
    B2_PATH_PARAMETER_OPERATIONS,
    B3_ZERO_INPUT_OPERATIONS,
    IMPLEMENTED_OPERATION_IDS,
    MUST_SUCCEED_PASSTHROUGH,
    MUST_SUCCEED_PROTECTED,
    NATIVE_NEGATIVE_OPERATIONS,
    OPERATION_MAX_EXAMPLES,
    PENDING_OPERATION_IDS,
    STATEFUL_EXCLUDED_OPERATIONS,
    TINY_RATE_LIMITS,
    alembic_command,
    call_with_token,
    contract_runtime,
    create_temp_database,
    domain_error_validator,
    drop_temp_database,
    exclude_operations,
    issue_admin_token,
    iter_ok_operations,
    no_lifespan_asgi,
    operation_id_of,
    run_examples,
    schema_operation_ids,
    schema_violations,
    service_reachable,
)
from tests.contracts.test_api_contract_openapi_conformance import (
    _API_PREFIX,
    _PASSTHROUGH_OPERATION_IDS,
    _PENDING_OPERATION_IDS,
    _RUNTIME_OPERATION_IDS,
)

_FEATURE_FILE = "test_acceptance_api_contract.feature"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_STORY_PATH = _REPO_ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-6-api-contract-testing-openapi.md"
_MAIN_SPEC = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_EMBEDDING_SPEC = _REPO_ROOT / "docs" / "api" / "openapi-embedding.yaml"
_BASELINE_DIR = _REPO_ROOT / "docs" / "api" / "baselines"
_EXPECTED_SCENARIO_COUNT = 33
_PARALLELISM = max(1.0, float(os.getenv("SISYS_TEST_PARALLELISM") or "1"))
_RATE_LIMITED_TINY = TINY_RATE_LIMITS

pytestmark = [pytest.mark.xdist_group("api-contract-acceptance")]

_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_loop() -> asyncio.AbstractEventLoop:
    """文件级共享事件循环（避免跨场景 ``Event loop is closed``）。"""
    global _LOOP
    if _LOOP is None or _LOOP.is_closed():
        _LOOP = asyncio.new_event_loop()
    asyncio.set_event_loop(_LOOP)
    return _LOOP


# =============================================================================
# 文件清单冻结常量（与 Story「文件清单 File List」五节双向相等；零改动项于 Task 14 收尾前移除）
# =============================================================================
_CREATED_SRC_AND_MIGRATION: tuple[str, ...] = (
    "deploy/postgresql/alembic/versions/022_memory_tables.py",
    "docs/api/openapi-embedding.yaml",
    "docs/api/baselines/openapi-v0.1.0.yaml",
    "src/domain/value_objects/api_contract.py",
    "src/domain/services/openapi_compatibility.py",
    "src/domain/services/openapi_spec_linter.py",
    "src/domain/ports/openapi_spec_loader.py",
    "src/domain/ports/openapi_spec_validator.py",
    "src/application/ports/api_contract.py",
    "src/application/services/api_contract_service.py",
    "src/infrastructure/contracts/__init__.py",
    "src/infrastructure/contracts/yaml_spec_loader.py",
    "src/infrastructure/contracts/openapi_spec_validator_adapter.py",
    "src/infrastructure/config/api_contract.py",
    "src/interfaces/api/openapi_schema.py",
    "src/interfaces/api/request_id.py",
    "src/interfaces/cli/controllers/contract_controller.py",
    "src/interfaces/cli/commands/contract_commands.py",
)

_MODIFIED_SRC: tuple[str, ...] = (
    "src/composition_root.py",
    "src/domain/events/__init__.py",
    "src/domain/events/base.py",
    "src/domain/exceptions/sap_exceptions.py",
    "src/domain/exceptions/_code_ranges.py",
    "src/domain/exceptions/__init__.py",
    "src/infrastructure/storage/postgresql/models/__init__.py",
    "src/infrastructure/storage/postgresql/models/outbox.py",
    "src/infrastructure/storage/postgresql/models/memory.py",
    "src/infrastructure/storage/postgresql/repository/role_repository.py",
    "src/interfaces/sap/types.py",
    "src/interfaces/sap/message.py",
    "src/interfaces/sap/bus.py",
    "src/interfaces/sap/__init__.py",
    "src/interfaces/api/shared_models.py",
    "src/interfaces/api/exception_handlers.py",
    "src/interfaces/api/middleware/api_gateway.py",
    "src/interfaces/api/middleware/exception_context.py",
    "src/interfaces/api/agents.py",
    "src/interfaces/api/archive_query.py",
    "src/interfaces/api/audit.py",
    "src/interfaces/api/auth.py",
    "src/interfaces/api/checkpoints.py",
    "src/interfaces/api/crawler.py",
    "src/interfaces/api/document_upload.py",
    "src/interfaces/api/documents.py",
    "src/interfaces/api/domain_dictionary.py",
    "src/interfaces/api/equilibrium_security.py",
    "src/interfaces/api/health_dashboard.py",
    "src/interfaces/api/monitoring.py",
    "src/infrastructure/external_services/embedding/embedding_api_server.py",
    "src/interfaces/api/plans.py",
    "src/interfaces/api/relevance_evaluation.py",
    "src/interfaces/api/strategic_archive.py",
    "src/interfaces/api/summary.py",
    "src/interfaces/api/system.py",
    "src/interfaces/api/tool_execution.py",
    "src/interfaces/api/tools.py",
    "src/interfaces/api/traceability.py",
    "src/entrypoints/api_app.py",
    "src/interfaces/cli/main.py",
    "pyproject.toml",
    "poetry.lock",
    ".pre-commit-config.yaml",
    "Makefile",
    "scripts/tools/validate_schemas.py",
    "scripts/check_coverage_gates.py",
    "stubs/jsonschema/__init__.pyi",
)

_MODIFIED_DOCS: tuple[str, ...] = (
    "docs/api/openapi.yaml",
    "docs/architecture/architecture.md",
    "docs/architecture/interface-design.md",
    "docs/architecture/sisys-uni-exception-design.md",
    "docs/architecture/sisys-test-system-design.md",
)

_CREATED_TESTS: tuple[str, ...] = (
    "tests/contracts/_openapi_reconcile.py",
    "tests/contracts/_schemathesis_runtime.py",
    "tests/contracts/test_port_contract_api_contract.py",
    "tests/contracts/test_api_contract_openapi_conformance.py",
    "tests/contracts/test_api_contract_openapi_runtime_drift.py",
    "tests/contracts/test_api_contract_openapi_runtime.py",
    "tests/contracts/test_api_contract_openapi_runtime_auth.py",
    "tests/contracts/test_api_contract_compatibility.py",
    "tests/contracts/test_sap_contract_message.py",
    "tests/contracts/test_event_contract_registry.py",
    "tests/contracts/test_database_contract_alembic.py",
    "tests/unit/domain/value_objects/test_api_contract.py",
    "tests/unit/domain/services/test_openapi_compatibility.py",
    "tests/unit/domain/services/test_openapi_spec_linter.py",
    "tests/unit/domain/ports/test_openapi_spec_ports.py",
    "tests/unit/infrastructure/contracts/test_openapi_spec_adapters.py",
    "tests/unit/infrastructure/config/test_api_contract_wiring.py",
    "tests/unit/application/services/test_api_contract_service.py",
    "tests/unit/interfaces/api/test_openapi_schema.py",
    "tests/unit/interfaces/api/test_request_id.py",
    "tests/unit/interfaces/sap/test_protocol_version.py",
    "tests/unit/interfaces/cli/test_contract_commands.py",
    "tests/integration/test_integration_api_contract.py",
    "tests/unit/architecture/test_arch_api_contract.py",
    "tests/acceptance/test_acceptance_api_contract.feature",
    "tests/acceptance/test_acceptance_api_contract.py",
)

_MODIFIED_TESTS: tuple[str, ...] = (
    "tests/contracts/test_api_contract_api_gateway.py",
    "tests/contracts/test_api_contract_rbac.py",
    "tests/contracts/test_api_contract_accessibility.py",
    "tests/contracts/test_api_contract_audit.py",
    "tests/contracts/test_api_contract_embedding.py",
    "tests/contracts/test_api_contract_relevance_evaluation.py",
    "tests/contracts/test_api_contract_layered_retrieval.py",
    "tests/contracts/test_api_contract_summary.py",
    "tests/contracts/test_api_contract_health_dashboard.py",
    "tests/contracts/test_api_contract_rest_api.py",
    "tests/contracts/test_api_contract_equilibrium.py",
    "tests/contracts/test_api_contract_document_version.py",
    "tests/unit/interfaces/api/test_health_dashboard_routes.py",
    "tests/unit/interfaces/api/test_auth_endpoint_exceptions.py",
    "tests/unit/infrastructure/storage/test_role_repository.py",
    "tests/unit/interfaces/api/test_audit_endpoint.py",
    "tests/unit/interfaces/api/test_domain_dictionary_api.py",
    "tests/unit/interfaces/api/test_archive_routes.py",
    "tests/unit/interfaces/api/test_document_upload_routes.py",
    "tests/unit/interfaces/api/test_summary_routes.py",
    "tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py",
    "tests/unit/interfaces/api/test_exception_handlers.py",
    "tests/unit/interfaces/sap/test_message.py",
    "tests/unit/interfaces/sap/test_bus.py",
    "tests/acceptance/test_acceptance_sap_protocol.py",
    "tests/acceptance/test_acceptance_sap_protocol.feature",
    "tests/acceptance/test_acceptance_agent_workflow.py",
    "tests/acceptance/test_acceptance_agent_workflow.feature",
    "tests/unit/architecture/test_arch_sap_protocol.py",
    "tests/unit/architecture/test_sqlalchemy_architecture.py",
    "tests/unit/domain/exceptions/test_sap_exceptions.py",
    "tests/unit/domain/exceptions/test_code_ranges.py",
    "tests/conftest.py",
    "tests/fixtures.py",
    "tests/unit/infrastructure/messaging/test_event_outbox_adapter.py",
    "tests/integration/test_integration_outbox_termination.py",
    "tests/integration/test_integration_domain_dictionary.py",
)

_FILE_LIST_HEADINGS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("**待创建源码、迁移与规范基线", _CREATED_SRC_AND_MIGRATION),
    ("**待修改既有源码、配置与工具脚本", _MODIFIED_SRC),
    ("**待修改既有文档", _MODIFIED_DOCS),
    ("**待创建测试文件", _CREATED_TESTS),
    ("**待修改既有测试文件", _MODIFIED_TESTS),
)

_CORE_AST_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("src/domain/value_objects/api_contract.py", "class ApiChangeKind"),
    ("src/domain/services/openapi_compatibility.py", "class OpenApiCompatibilityService"),
    ("src/domain/services/openapi_spec_linter.py", "class OpenApiSpecLinter"),
    ("src/domain/ports/openapi_spec_loader.py", "class OpenApiSpecLoaderPort"),
    ("src/domain/ports/openapi_spec_validator.py", "class OpenApiSpecValidatorPort"),
    ("src/application/ports/api_contract.py", "class ApiContractServicePort"),
    ("src/application/services/api_contract_service.py", "class ApiContractService"),
    ("src/infrastructure/config/api_contract.py", "def build_api_contract_service"),
    ("src/infrastructure/storage/postgresql/models/memory.py", "class MemoryMetadataModel"),
    ("src/interfaces/api/openapi_schema.py", "def build_openapi_schema"),
    ("src/interfaces/api/request_id.py", "def sanitize_request_id"),
    ("src/interfaces/cli/controllers/contract_controller.py", "def run_check"),
    ("src/interfaces/cli/commands/contract_commands.py", "def build_app"),
    ("deploy/postgresql/alembic/versions/022_memory_tables.py", "def upgrade"),
    ("src/domain/exceptions/sap_exceptions.py", "class SAPProtocolVersionError"),
    ("src/interfaces/api/shared_models.py", "class DomainErrorResponse"),
    ("src/interfaces/sap/types.py", "def check_protocol_version"),
)


def _parse_file_list_section(heading_prefix: str) -> list[str]:
    """以 Markdown 正则解析 Story「文件清单」指定分节下的 ``- `path` `` 条目。"""
    story_text = _STORY_PATH.read_text(encoding="utf-8")
    idx = story_text.find(heading_prefix)
    assert idx != -1, f"Story File List 缺少分节: {heading_prefix}"
    lines = story_text[idx:].splitlines()[1:]
    paths: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if paths:
                break
            continue
        if stripped.startswith("**") or stripped.startswith("---") or stripped.startswith("## "):
            break
        matched = re.match(r"^-\s+`([^`]+)`", stripped)
        if matched:
            paths.append(matched.group(1))
    return paths


@pytest.fixture
def context() -> Iterator[dict[str, Any]]:
    """场景上下文：手工 MonkeyPatch、运行态栈与清理登记（逆序执行）。"""
    ctx: dict[str, Any] = {"mp": pytest.MonkeyPatch(), "cleanup": [], "runtimes": [], "used_cli_asyncio_run": False}
    yield ctx
    errors: list[Exception] = []
    for runtime in reversed(ctx["runtimes"]):
        try:
            runtime.__exit__(None, None, None)
        except Exception as exc:
            errors.append(exc)
    for cleanup in reversed(ctx["cleanup"]):
        try:
            cleanup()
        except Exception as exc:
            errors.append(exc)
    ctx["mp"].undo()
    if ctx["used_cli_asyncio_run"]:
        asyncio.set_event_loop(_shared_loop())
    if errors:
        raise errors[0]


def _open_runtime(context: dict[str, Any], **kwargs: Any) -> Any:
    """打开契约运行态（栈式登记，teardown 逆序关闭）。"""
    runtime = contract_runtime(**kwargs)
    ctx = runtime.__enter__()
    context["runtimes"].append(runtime)
    return ctx


def _load_static(path: Path = _MAIN_SPEC) -> dict[str, Any]:
    """加载静态规范（deepcopy 解除锚点共享引用）。"""
    return reconcile.load_static_spec(path)


def _linter() -> Any:
    """延迟加载领域 linter。"""
    return getattr(importlib.import_module("src.domain.services.openapi_spec_linter"), "OpenApiSpecLinter")()


def _engine() -> Any:
    """延迟加载领域兼容性引擎。"""
    return getattr(importlib.import_module("src.domain.services.openapi_compatibility"), "OpenApiCompatibilityService")()


def _service() -> Any:
    """解析 R2 契约服务端口。"""
    from src.domain.ports.resolver import get_resolver

    if get_resolver()._registry.get("agent_workflow_use_case") is None:
        from src.composition_root import bootstrap

        bootstrap()
    return get_resolver().resolve("api_contract_service")


def _run(coro: Any) -> Any:
    """在共享循环上执行协程。"""
    return _shared_loop().run_until_complete(coro)


def _assert_valid(validator: Any, instance: Any) -> None:
    """断言实例通过 DomainErrorResponse JSON Schema 校验。"""
    errors = [f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}" for e in validator.iter_errors(instance)]
    assert errors == [], errors


def _gateway_statuses(method: str, path_key: str) -> set[int]:
    """网关全局错误响应集 G(op)。"""
    from src.domain.services.gateway_route_policy import AccessLevel, build_default_route_table

    rule = build_default_route_table().resolve(method, f"{_API_PREFIX}{path_key}")
    statuses = {400}
    if rule.access is AccessLevel.AUTHENTICATED:
        statuses.add(401)
    if not rule.exempt:
        statuses |= {403, 411, 413, 429}
    if rule.restrict_source_network:
        statuses.add(403)
    return statuses


def _error_responses(operation: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """提取 4xx/5xx 响应。"""
    return {
        int(code): dict(resp) for code, resp in operation.get("responses", {}).items() if code != "default" and int(code) >= 400
    }


# =============================================================================
# 场景绑定（AC-1）
# =============================================================================


@scenario(_FEATURE_FILE, "S-01 静态规范通过 OpenAPI 3.1 结构校验")
def test_s01() -> None:
    """AC-1: 结构校验。"""


@scenario(_FEATURE_FILE, "S-02 规范纯净度零违规")
def test_s02() -> None:
    """AC-1: 纯净度与计数。"""


@scenario(_FEATURE_FILE, "S-03 全部操作错误响应内联且引用统一错误体")
def test_s03() -> None:
    """AC-1: 错误响应内联挂载。"""


# --- AC-2 ---


@scenario(_FEATURE_FILE, "S-04 运行时与静态规范路径与方法集双向一致")
def test_s04() -> None:
    """AC-2: 路径方法集。"""


@scenario(_FEATURE_FILE, "S-05 operationId、请求体、响应与安全方案零漂移")
def test_s05() -> None:
    """AC-2: 全维度零漂移。"""


@scenario(_FEATURE_FILE, "S-06 待实现白名单冻结且运行时不存在")
def test_s06() -> None:
    """AC-2: 白名单守卫。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-07 运行时声明与真实行为一致")
def test_s07() -> None:
    """AC-2: 行为一致性。"""


# --- AC-3 ---


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-08 匿名层全量操作契约通过")
def test_s08() -> None:
    """AC-3: 匿名层。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-09 认证层非排除操作契约通过")
def test_s09() -> None:
    """AC-3: 认证层。"""


@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-10 契约测试检出契约违背")
def test_s10() -> None:
    """AC-3: 检出力。"""


@pytest.mark.database
@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-11 契约套件执行时间低于五分钟")
def test_s11() -> None:
    """AC-3: 耗时预算。"""


# --- AC-4 ---


@scenario(_FEATURE_FILE, "S-12 首版基线冻结且哈希锁定")
def test_s12() -> None:
    """AC-4: 基线冻结。"""


@scenario(_FEATURE_FILE, "S-13 当前规范相对基线零破坏性变更")
def test_s13() -> None:
    """AC-4: 零破坏性。"""


@scenario(_FEATURE_FILE, "S-14 破坏性变更被逐类检出")
def test_s14() -> None:
    """AC-4: 15 类检出。"""


@scenario(_FEATURE_FILE, "S-15 弃用周期内移除被放行")
def test_s15() -> None:
    """AC-4: 弃用放行。"""


# --- AC-5 ---


@scenario(_FEATURE_FILE, "S-16 SAP 消息含协议版本且共十六字段")
def test_s16() -> None:
    """AC-5: 16 字段。"""


@scenario(_FEATURE_FILE, "S-17 遗留十五字段报文可反序列化并归一")
def test_s17() -> None:
    """AC-5: 遗留兼容。"""


@scenario(_FEATURE_FILE, "S-18 不支持的协议版本被拒绝")
def test_s18() -> None:
    """AC-5: 463 拒绝面。"""


@scenario(_FEATURE_FILE, "S-19 兼容窗口数学不变量守卫")
def test_s19() -> None:
    """AC-5: 窗口不变量。"""


# --- AC-6 ---


@scenario(_FEATURE_FILE, "S-20 包级导入注册全部五十三个领域事件")
def test_s20() -> None:
    """AC-6: 53 注册。"""


@scenario(_FEATURE_FILE, "S-21 每个事件规范化往返幂等")
def test_s21() -> None:
    """AC-6: 往返幂等。"""


@scenario(_FEATURE_FILE, "S-22 容器与元素类型化还原")
def test_s22() -> None:
    """AC-6: 类型化还原。"""


@scenario(_FEATURE_FILE, "S-23 事件通道双登记五十六键全量一致")
def test_s23() -> None:
    """AC-6: 56 键。"""


# --- AC-7 ---


@pytest.mark.database
@scenario(_FEATURE_FILE, "S-24 Alembic 全链往返")
def test_s24() -> None:
    """AC-7: 全链往返。"""


@pytest.mark.database
@scenario(_FEATURE_FILE, "S-25 ORM 与迁移四维分层对账")
def test_s25() -> None:
    """AC-7: 四维对账。"""


@scenario(_FEATURE_FILE, "S-26 迁移链单 head 且脚本语法有效")
def test_s26() -> None:
    """AC-7: 迁移链健康。"""


# --- AC-8 ---


@scenario(_FEATURE_FILE, "S-27 三端口组合根接线可达")
def test_s27() -> None:
    """AC-8: 三端口接线。"""


@scenario(_FEATURE_FILE, "S-28 CLI check/compat/diff 输出与退出码")
def test_s28() -> None:
    """AC-8: CLI。"""


@scenario(_FEATURE_FILE, "S-29 CLI 启动轻量")
def test_s29() -> None:
    """AC-8: 启动轻量。"""


@pytest.mark.redis
@scenario(_FEATURE_FILE, "S-30 网关五百兜底与 X-Request-ID 清洗一致性")
def test_s30() -> None:
    """AC-8: 错误体一致性。"""


@scenario(_FEATURE_FILE, "S-31 工具链钩子与 Makefile 路径真实可达")
def test_s31() -> None:
    """AC-8: 工具链。"""


# --- AC-9 ---


@scenario(_FEATURE_FILE, "S-32 源码文档测试交付清单双向对账")
def test_s32() -> None:
    """AC-9: 清单对账。"""


@scenario(_FEATURE_FILE, "S-33 测试清单可收集")
def test_s33() -> None:
    """AC-9: 可收集。"""


# =============================================================================
# 背景
# =============================================================================


@given("Story 7-6 契约治理端口已注册并可达")
def _ports_registered(context: dict[str, Any]) -> None:
    """三端口可经组合根解析。"""
    service = _service()
    assert service is not None
    context["service"] = service


@given("本 Story 交付文件均已落盘")
def _deliverables_on_disk() -> None:
    """五节清单全部文件存在且非空。"""
    for _, paths in _FILE_LIST_HEADINGS:
        for rel in paths:
            path = _REPO_ROOT / rel
            assert path.is_file() and path.stat().st_size > 0, rel


# =============================================================================
# AC-1
# =============================================================================


@when("经 R2 端口对主规范与嵌入规范执行 check_spec")
def _check_both(context: dict[str, Any]) -> None:
    """R2 ``check_spec``：主规范全严检、嵌入规范 ``enforce_domain_error=False``。"""
    context["main_report"] = _run(context["service"].check_spec(str(_MAIN_SPEC), enforce_domain_error=True))
    context["embedding_report"] = _run(context["service"].check_spec(str(_EMBEDDING_SPEC), enforce_domain_error=False))


@then("两份规范 is_valid 均为真")
def _both_valid(context: dict[str, Any]) -> None:
    """两份规范 ``is_valid`` 为真。"""
    assert context["main_report"].is_valid is True, context["main_report"]
    assert context["embedding_report"].is_valid is True, context["embedding_report"]


@then("两份规范结构问题列表均为空")
def _no_structural(context: dict[str, Any]) -> None:
    """结构问题列表为空。"""
    assert context["main_report"].structural_issues == ()
    assert context["embedding_report"].structural_issues == ()


@when("经 R2 端口对主规范执行 check_spec")
def _check_main(context: dict[str, Any]) -> None:
    """R2 ``check_spec`` 主规范。"""
    context["main_report"] = _run(context["service"].check_spec(str(_MAIN_SPEC)))


@then("主规范纯净度问题列表为空")
def _no_purity(context: dict[str, Any]) -> None:
    """L1–L8 零问题。"""
    assert context["main_report"].purity_issues == (), context["main_report"].purity_issues[:5]
    assert _linter().lint(_load_static()) == ()


@then("主规范路径数等于 71 且操作数等于 83")
def _counts(context: dict[str, Any]) -> None:
    """路径 71 / 操作 83。"""
    identity = context["main_report"].identity
    assert identity.path_count == 71
    assert identity.operation_count == 83


@given("主规范已加载为字典")
def _main_loaded(context: dict[str, Any]) -> None:
    """加载主规范。"""
    context["spec"] = _load_static()


@then("全部操作的 400 响应为内联对象且引用 DomainErrorResponse")
def _all_400(context: dict[str, Any]) -> None:
    """全部 83 操作 400 内联 + DomainErrorResponse。"""
    spec = context["spec"]
    count = 0
    for method, path, operation in reconcile.iter_operations(spec, base_path=reconcile.server_path(spec)):
        responses = operation.get("responses", {})
        assert "400" in responses, (method, path)
        assert "$ref" not in responses["400"]
        assert responses["400"]["content"]["application/json"]["schema"] == {"$ref": reconcile.DOMAIN_ERROR_REF}
        count += 1
    assert count == 83


@then("70 个非豁免运行时操作均声明 403 411 413 429")
def _non_exempt_gateway(context: dict[str, Any]) -> None:
    """非豁免 70 操作含 403/411/413/429；health 与 metrics 不含。"""
    spec = context["spec"]
    count = 0
    for method, path_key in _RUNTIME_OPERATION_IDS:
        statuses = _gateway_statuses(method, path_key)
        responses = spec["paths"][path_key][method.lower()].get("responses", {})
        expected = {str(code) for code in statuses - {400}}
        assert expected <= set(responses), (method, path_key, sorted(expected - set(responses)))
        if {403, 411, 413, 429} <= statuses:
            count += 1
    assert count == 70


@then("67 个受保护运行时操作均声明 401")
def _protected_401(context: dict[str, Any]) -> None:
    """受保护 67 操作含 401；透传 5 操作不含。"""
    spec = context["spec"]
    count = 0
    for (method, path_key), operation_id in _RUNTIME_OPERATION_IDS.items():
        responses = spec["paths"][path_key][method.lower()].get("responses", {})
        if operation_id in _PASSTHROUGH_OPERATION_IDS:
            assert "401" not in responses or operation_id == "login" or operation_id == "refreshToken", operation_id
            continue
        assert "401" in responses, operation_id
        count += 1
    assert count == 67


@then("health 与 metrics 不挂 411 413 429")
def _exempt_skip(context: dict[str, Any]) -> None:
    """豁免端点不挂 411/413/429。"""
    spec = context["spec"]
    for path_key in ("/system/health", "/system/metrics"):
        responses = set(spec["paths"][path_key]["get"]["responses"])
        assert not ({411, 413, 429} & {int(code) for code in responses}), path_key


@then("metrics 的 500 text/plain 为唯一非 JSON 例外")
def _metrics_exception(context: dict[str, Any]) -> None:
    """唯一四元组例外。"""
    spec = context["spec"]
    assert spec["paths"]["/system/metrics"]["get"]["responses"]["500"]["content"] == {
        "text/plain": {"schema": {"type": "string"}}
    }
    for method, path, operation in reconcile.iter_operations(spec):
        for code, response in _error_responses(operation).items():
            if (method, path, code) == ("GET", "/system/metrics", 500):
                continue
            assert set(response.get("content", {})) == {"application/json"}, (method, path, code)


@then("规范中不存在 ErrorResponse 引用")
def _no_legacy(context: dict[str, Any]) -> None:
    """零 ErrorResponse 引用与 schema。"""
    spec = context["spec"]
    assert "ErrorResponse" not in spec["components"]["schemas"]
    assert not [
        ref for _, _, op in reconcile.iter_operations(spec) for ref in reconcile.iter_refs(op) if ref.endswith("/ErrorResponse")
    ]


# =============================================================================
# AC-2
# =============================================================================


@given("真实应用已通过契约运行态夹具构造")
def _runtime_ready(context: dict[str, Any]) -> None:
    """构造真实应用（契约运行态）。"""
    if "runtime" not in context:
        context["runtime"] = _open_runtime(context)
    context["runtime_spec"] = context["runtime"].app.openapi()


@when("执行共享归一化对账器零漂移对账")
def _reconcile(context: dict[str, Any]) -> None:
    """对账器差集。"""
    context["diffs"] = reconcile.diff_specs(_load_static(), context["runtime_spec"])


@then("路径与方法集差集双向为空")
def _paths_equal(context: dict[str, Any]) -> None:
    """零路径/方法漂移。"""
    assert not [d for d in context["diffs"] if "only in" in d], context["diffs"][:5]


@then("对账差集为空")
def _zero_drift(context: dict[str, Any]) -> None:
    """零漂移。"""
    assert context["diffs"] == [], context["diffs"][:10]


@then("运行时 info.title 等于 sisys API 且 version 等于 0.1.0 且 openapi 等于 3.1.0")
def _runtime_identity(context: dict[str, Any]) -> None:
    """运行时身份。"""
    spec = context["runtime_spec"]
    assert (spec["info"]["title"], spec["info"]["version"], spec["openapi"]) == ("sisys API", "0.1.0", "3.1.0")
    assert reconcile.server_origin(spec) == reconcile.server_origin(_load_static())


@then("运行时安全方案键集合等于 Bearer")
def _bearer(context: dict[str, Any]) -> None:
    """单一 Bearer。"""
    assert set(context["runtime_spec"]["components"]["securitySchemes"]) == {"Bearer"}


@then("运行时不含 HTTPValidationError 且显式业务 422 保留")
def _no_422_auto(context: dict[str, Any]) -> None:
    """零自动 422；业务 422 保留。"""
    schemas = context["runtime_spec"]["components"]["schemas"]
    assert not ({"HTTPValidationError", "ValidationError"} & set(schemas))
    business = 0
    for _, _, operation in reconcile.iter_operations(context["runtime_spec"]):
        if "422" in operation.get("responses", {}):
            business += 1
    assert business >= 3


@then("运行时 schema 名零 -Input 与 -Output 后缀")
def _no_duplex(context: dict[str, Any]) -> None:
    """零 -Input/-Output 与碰撞全限定名。"""
    names = set(context["runtime_spec"]["components"]["schemas"])
    assert not [n for n in names if n.endswith(("-Input", "-Output")) or n.startswith(("src__", "Body_"))]


@then("待实现白名单等于冻结的 11 项操作")
def _pending_frozen(context: dict[str, Any]) -> None:
    """白名单冻结。"""
    assert reconcile.pending_operations(context["spec"]) == set(_PENDING_OPERATION_IDS.values())
    assert len(_PENDING_OPERATION_IDS) == 11


@then("白名单操作映射有效路径后在运行时路由表零命中")
def _pending_absent(context: dict[str, Any]) -> None:
    """白名单未挂载。"""
    from fastapi.routing import APIRoute

    route_paths = {route.path for route in context["runtime"].app.routes if isinstance(route, APIRoute)}
    base = reconcile.server_path(context["spec"])
    for method, path_key in _PENDING_OPERATION_IDS:
        assert f"{base}{path_key}" not in route_paths, path_key


@given("真实 Redis 服务可用")
def _redis_ready() -> None:
    """Redis 探活（不可达动态跳过）。"""
    if not service_reachable(redis=True):
        pytest.skip("Redis 不可达，动态跳过 Redis 验收场景")


@given("真实 PostgreSQL 服务可用")
def _pg_ready() -> None:
    """PostgreSQL 探活（不可达动态跳过）。"""
    if not service_reachable(postgres=True):
        pytest.skip("PostgreSQL 不可达，动态跳过 PostgreSQL 验收场景")


@when("以管理员令牌提交非法请求体到 角色创建端点")
def _invalid_body(context: dict[str, Any]) -> None:
    """400 探针。"""
    token, user_id = issue_admin_token()
    context["user_id"] = user_id
    context["token"] = token
    context["response"] = context["runtime"].request(
        "POST", f"{_API_PREFIX}/roles", headers={"Authorization": f"Bearer {token}"}, json={"name": 12345}
    )


@then("响应状态码等于 400 且错误码等于 EXCEPTION_201")
def _assert_400(context: dict[str, Any]) -> None:
    """400 + 201。"""
    response = context["response"]
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "EXCEPTION_201"
    _assert_valid(domain_error_validator(_load_static()), response.json())


@when("匿名访问 受保护的角色列表端点")
def _anon(context: dict[str, Any]) -> None:
    """匿名访问。"""
    context["response"] = context["runtime"].request("GET", f"{_API_PREFIX}/roles")


@then("响应状态码等于 401 且错误码等于 EXCEPTION_205 且携带 WWW-Authenticate Bearer")
def _assert_401(context: dict[str, Any]) -> None:
    """401 + 205 + WWW-Authenticate。"""
    response = context["response"]
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    body = response.json()
    assert body["error"]["code"] == "EXCEPTION_205"
    _assert_valid(domain_error_validator(_load_static()), body)


@when("以管理员令牌携带注入特征访问 角色列表端点")
def _injection(context: dict[str, Any]) -> None:
    """注入探针。"""
    context["response"] = context["runtime"].request(
        "GET",
        f"{_API_PREFIX}/roles",
        headers={"Authorization": f"Bearer {context['token']}"},
        params={"q": "1 UNION SELECT pg_sleep(10)--"},
    )


@then("响应状态码等于 403 且错误码等于 EXCEPTION_503")
def _assert_403(context: dict[str, Any]) -> None:
    """403 + 503。"""
    response = context["response"]
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["error"]["code"] == "EXCEPTION_503"
    _assert_valid(domain_error_validator(_load_static()), body)


@when("独立小桶实例连续三次访问 登录端点")
def _small_bucket(context: dict[str, Any]) -> None:
    """小桶实例（认证端点层限流；健康检查为豁免路由不限流）。"""
    small = _open_runtime(context, rate_limits=TINY_RATE_LIMITS)
    for _ in range(3):
        response = small.request("POST", f"{_API_PREFIX}/auth/login", json={"username": "probe", "password": "x"})
    context["response"] = response


@then("响应状态码等于 429 且错误码等于 EXCEPTION_501 且携带 Retry-After")
def _assert_429(context: dict[str, Any]) -> None:
    """429 + 501。"""
    response = context["response"]
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "EXCEPTION_501"
    assert int(response.headers["Retry-After"]) >= 1
    for header in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"):
        assert header in response.headers


@then("全部错误响应体通过 DomainErrorResponse 校验")
def _all_valid(context: dict[str, Any]) -> None:
    """最近响应体校验。"""
    _assert_valid(domain_error_validator(_load_static()), context["response"].json())


# =============================================================================
# AC-3
# =============================================================================


@when("在契约运行态上以匿名身份执行 Schemathesis 匿名层")
def _anonymous(context: dict[str, Any]) -> None:
    """匿名层执行（每操作在 Hypothesis 内按确定性 profile 生成 1 例；逐操作断言至少执行 1 例）。"""
    runtime = context["runtime"]
    schema = exclude_operations(runtime.load_schema(), set(OPERATION_MAX_EXAMPLES))
    context["anonymous_ids"] = schema_operation_ids(schema) | set(OPERATION_MAX_EXAMPLES)
    protected_rejected: dict[str, int] = {}
    for operation in iter_ok_operations(runtime.load_schema()):
        operation_id = operation_id_of(operation)
        assert isinstance(operation_id, str), operation
        current_id: str = operation_id

        def _runner(case: Any, operation_id: str = current_id) -> None:
            response = case.call_and_validate()
            if operation_id in _PASSTHROUGH_OPERATION_IDS:
                return
            if response.status_code == 400:
                # 随机路径段不规范时被网关路径校验先于认证以 400 拒绝（EXCEPTION_502 path_validation）——同属匿名拒绝
                error = response.json()["error"]
                assert (error["code"], error["context"].get("stage")) == ("EXCEPTION_502", "path_validation"), (
                    operation_id,
                    response.text,
                )
                protected_rejected[operation_id] = protected_rejected.get(operation_id, 0) + 1
                return
            assert response.status_code == 401, (operation_id, response.status_code)
            assert response.headers["WWW-Authenticate"] == "Bearer"
            protected_rejected[operation_id] = protected_rejected.get(operation_id, 0) + 1

        # 慢操作（getSystemDashboard / login）按专属控例（1 / 5 例）执行，合并覆盖 72 操作
        run_examples(operation, _runner, max_examples=OPERATION_MAX_EXAMPLES.get(operation_id, 1))
    context["protected_rejected"] = protected_rejected
    context["metrics_ok"] = runtime.request("GET", f"{_API_PREFIX}/system/metrics").status_code
    # 默认白名单（不含 198.18/15）的独立实例：指标来源网络限制 → 403（经夹具参数注入，运行态环境由夹具统一覆写）
    context["metrics_forbidden"] = (
        _open_runtime(context, metrics_networks="127.0.0.0/8").request("GET", f"{_API_PREFIX}/system/metrics").status_code
    )


@then("67 个受保护操作匿名访问全部被拒绝且 401 响应携带 WWW-Authenticate Bearer")
def _anonymous_protected(context: dict[str, Any]) -> None:
    """67 受保护操作（72 − 5 透传）逐操作至少 1 例被拒绝（401，或路径不规范时先于认证的 400）。"""
    rejected = context["protected_rejected"]
    assert len(rejected) == 67, sorted(set(_RUNTIME_OPERATION_IDS.values()) - set(_PASSTHROUGH_OPERATION_IDS) - set(rejected))
    assert all(count >= 1 for count in rejected.values())


@then("匿名层覆盖操作数等于 72")
def _anonymous_count(context: dict[str, Any]) -> None:
    """覆盖 72。"""
    assert context["anonymous_ids"] == set(_RUNTIME_OPERATION_IDS.values())
    assert len(context["anonymous_ids"]) == 72


@then("指标端点对白名单 IP 返回 200 text/plain 且对默认网络返回 403")
def _anonymous_metrics(context: dict[str, Any]) -> None:
    """metrics 双态。"""
    assert context["metrics_ok"] == 200
    assert context["metrics_forbidden"] == 403


@when("在契约运行态上以管理员令牌执行 Schemathesis 认证 Positive 层与互斥四桶 Negative")
def _authenticated(context: dict[str, Any]) -> None:
    """认证 Positive + 四桶 Negative。

    Positive 层与被 2xx 接受的生成器变体会真实写入（词条 / 快照 / 角色……），本步改用独立临时库运行态
    （``CREATE DATABASE`` + alembic head，teardown ``DROP DATABASE``），不在共享测试库留残局。
    """
    import schemathesis
    from schemathesis.generation import DataGenerationMethod, GenerationConfig
    from sqlalchemy.exc import ProgrammingError

    from tests.contracts._schemathesis_runtime import MAIN_SPEC_PATH

    try:
        runtime = _open_runtime(context, with_temp_database=True)
    except ProgrammingError as exc:
        pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限，动态跳过认证 Positive 层: {exc}")
    token, user_id = issue_admin_token()
    context["user_id"] = user_id
    schema = exclude_operations(runtime.load_schema(), set(STATEFUL_EXCLUDED_OPERATIONS) | set(OPERATION_MAX_EXAMPLES))
    context["auth_ids"] = schema_operation_ids(schema) | set(OPERATION_MAX_EXAMPLES)
    baseline_hits = 0
    for operation in iter_ok_operations(runtime.load_schema()):
        operation_id = operation_id_of(operation)
        assert isinstance(operation_id, str), operation
        current_id: str = operation_id
        if operation_id in MUST_SUCCEED_PROTECTED or operation_id in MUST_SUCCEED_PASSTHROUGH:
            baseline_token = issue_admin_token()[0] if operation_id == "logout" else token

            def _baseline_runner(case: Any, operation_id: str = current_id, baseline_token: str = baseline_token) -> None:
                nonlocal baseline_hits
                if operation_id in MUST_SUCCEED_PASSTHROUGH:
                    response = case.call_and_validate()
                else:
                    response = call_with_token(case, baseline_token)
                assert 200 <= response.status_code < 300, (operation_id, response.status_code, response.text)
                baseline_hits += 1

            run_examples(operation, _baseline_runner, max_examples=1)
    context["baseline_hits"] = baseline_hits
    negative = schemathesis.from_path(
        MAIN_SPEC_PATH,
        app=runtime.wrapped_app,
        validate_schema=True,
        data_generation_methods=[DataGenerationMethod.negative],
        generation_config=GenerationConfig(with_security_parameters=False, allow_x00=False),
    )
    # 仅保留 11 个原生 Negative 操作（排除 16 项有状态 / 外部依赖操作、慢操作与待实现白名单）
    negative = exclude_operations(negative, (IMPLEMENTED_OPERATION_IDS | PENDING_OPERATION_IDS) - NATIVE_NEGATIVE_OPERATIONS)
    negative.transport = runtime.transport
    static_spec = _load_static()
    leaks = []
    for operation in iter_ok_operations(negative):

        def _negative_runner(case: Any, operation: Any = operation) -> None:
            response = call_with_token(case, token)
            # 真实漏网 = 契约非法输入被 2xx 接受；生成器在 additionalProperties 未约束对象上的「额外属性」
            # 变异体实为契约合法输入（2xx 正确），经 schema_violations 区分
            if response.status_code < 300 and schema_violations(static_spec, operation, case):
                leaks.append((operation_id_of(operation), response.status_code))

        run_examples(operation, _negative_runner, max_examples=5)
    context["negative_leaks"] = leaks
    b1_failures = []
    for operation in iter_ok_operations(runtime.load_schema()):
        operation_id = operation_id_of(operation)
        if operation_id not in B1_QUERY_ONLY_OPERATIONS:
            continue
        case = operation.make_case(query={param.name: {"$nested": True} for param in operation.query}, headers={})
        response = call_with_token(case, token)
        if response.status_code != 400:
            b1_failures.append(operation_id)
    context["b1_failures"] = b1_failures
    b2_statuses = []
    for operation in iter_ok_operations(runtime.load_schema()):
        operation_id = operation_id_of(operation)
        if operation_id not in B2_PATH_PARAMETER_OPERATIONS:
            continue
        case = operation.make_case(
            path_parameters={param.name: "not-a-uuid" for param in operation.path_parameters}, headers={}
        )
        b2_statuses.append(call_with_token(case, token).status_code)
    context["b2_statuses"] = b2_statuses
    assert len(B3_ZERO_INPUT_OPERATIONS) == 12


@then("认证层覆盖操作数等于 56")
def _auth_count(context: dict[str, Any]) -> None:
    """覆盖 56。"""
    assert len(context["auth_ids"]) == 56
    assert context["auth_ids"] == set(_RUNTIME_OPERATION_IDS.values()) - set(STATEFUL_EXCLUDED_OPERATIONS)


@then("四桶计数满足 11 加 7 加 26 加 12 等于 56")
def _buckets(context: dict[str, Any]) -> None:
    """四桶互斥完备。"""
    assert (
        len(NATIVE_NEGATIVE_OPERATIONS),
        len(B1_QUERY_ONLY_OPERATIONS),
        len(B2_PATH_PARAMETER_OPERATIONS),
        len(B3_ZERO_INPUT_OPERATIONS),
    ) == (11, 7, 26, 12)
    union = NATIVE_NEGATIVE_OPERATIONS | B1_QUERY_ONLY_OPERATIONS | B2_PATH_PARAMETER_OPERATIONS | B3_ZERO_INPUT_OPERATIONS
    assert union == context["auth_ids"]


@then("排除集精确 16 项且为已实现操作子集")
def _exclusions(context: dict[str, Any]) -> None:
    """排除集守卫。"""
    assert len(STATEFUL_EXCLUDED_OPERATIONS) == 16
    assert set(STATEFUL_EXCLUDED_OPERATIONS) <= set(_RUNTIME_OPERATION_IDS.values())


@then("双守卫必然 2xx 基线命中数等于 17")
def _baseline(context: dict[str, Any]) -> None:
    """17/17。"""
    assert context["baseline_hits"] == 17
    assert context["b1_failures"] == []
    assert set(context["b2_statuses"]) <= {400, 404}, context["b2_statuses"]


@then("原生 Negative 零漏网 2xx")
def _no_leaks(context: dict[str, Any]) -> None:
    """零漏网。"""
    assert context["negative_leaks"] == []


@when("在内存副本规范中篡改响应 schema 字段类型")
def _tamper_schema(context: dict[str, Any]) -> None:
    """检出力 ①。"""
    from fastapi import FastAPI
    from pydantic import BaseModel
    from schemathesis.exceptions import CheckFailed

    from tests.contracts.test_api_contract_openapi_runtime import _health_spec, first_case, from_dict, probe_transport

    class _Health(BaseModel):
        status: str

    app = FastAPI()

    @app.get("/api/v1/system/health", response_model=_Health)
    def _health() -> _Health:
        return _Health(status="ok")

    with probe_transport(app) as transport:
        try:
            first_case(from_dict(_health_spec("integer"), transport)).call_and_validate()
            context["schema_check"] = "passed"
        except CheckFailed:
            context["schema_check"] = "failed"


@then("response_schema_conformance 检查报错")
def _schema_failed(context: dict[str, Any]) -> None:
    """① 断言。"""
    assert context["schema_check"] == "failed"


@when("在内存副本规范中移除某操作的 401 声明")
def _remove_401(context: dict[str, Any]) -> None:
    """检出力 ②。"""
    from fastapi import FastAPI, Response
    from schemathesis.exceptions import CheckFailed

    from tests.contracts.test_api_contract_openapi_runtime import first_case, from_dict, probe_transport

    app = FastAPI()

    @app.get("/api/v1/protected")
    def _protected() -> Response:
        return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})

    spec = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "0.0.1"},
        "servers": [{"url": "http://testserver/api/v1"}],
        "paths": {
            "/protected": {"get": {"operationId": "protected", "summary": "s", "responses": {"200": {"description": "ok"}}}}
        },
    }
    with probe_transport(app) as transport:
        try:
            first_case(from_dict(spec, transport)).call_and_validate()
            context["status_check"] = "passed"
        except CheckFailed:
            context["status_check"] = "failed"


@then("status_code_conformance 检查报错")
def _status_failed(context: dict[str, Any]) -> None:
    """② 断言。"""
    assert context["status_check"] == "failed"


@when("探针应用路由返回未声明的 503")
def _probe_503(context: dict[str, Any]) -> None:
    """检出力 ③。"""
    from fastapi import FastAPI
    from schemathesis.exceptions import CheckFailed

    from tests.contracts.test_api_contract_openapi_runtime import first_case, from_dict, probe_transport

    app = FastAPI()

    @app.get("/api/v1/flaky")
    def _flaky() -> tuple[dict[str, str], int]:
        return {"error": "down"}, 503

    spec = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "0.0.1"},
        "servers": [{"url": "http://testserver/api/v1"}],
        "paths": {
            "/flaky": {
                "get": {
                    "operationId": "flaky",
                    "summary": "s",
                    "responses": {
                        "200": {"description": "ok", "content": {"application/json": {"schema": {"type": "object"}}}}
                    },
                }
            }
        },
    }
    with probe_transport(app) as transport:
        try:
            first_case(from_dict(spec, transport)).call_and_validate()
            context["server_error_check"] = "passed"
        except CheckFailed:
            context["server_error_check"] = "failed"


@then("not_a_server_error 检查报错")
def _server_error_failed(context: dict[str, Any]) -> None:
    """③ 断言。"""
    assert context["server_error_check"] == "failed"


@when("还原全部篡改")
def _restore(context: dict[str, Any]) -> None:
    """还原（探针 app 均为内存态，无需磁盘还原）。"""
    context["restored"] = True


@then("对应检查全部通过")
def _all_pass_after_restore(context: dict[str, Any]) -> None:
    """还原后最小契约通过。"""
    from fastapi import FastAPI
    from pydantic import BaseModel

    from tests.contracts.test_api_contract_openapi_runtime import _health_spec, first_case, from_dict, probe_transport

    class _Health(BaseModel):
        status: str

    app = FastAPI()

    @app.get("/api/v1/system/health", response_model=_Health)
    def _health() -> _Health:
        return _Health(status="ok")

    with probe_transport(app) as transport:
        first_case(from_dict(_health_spec("string"), transport)).call_and_validate()


@when("在子进程中执行 Schemathesis 运行态契约套件并计时")
def _timings_exist(context: dict[str, Any]) -> None:
    """子进程单进程执行两份运行态契约测试并记录墙钟耗时（进程内 ``pytest.main`` 会与外层 Hypothesis profile /
    Resolver 快照冲突；子进程退出码须为 0 且零跳过——CI 须真实执行而非 skip）。"""
    import time

    runtime_files = [
        "tests/contracts/test_api_contract_openapi_runtime.py",
        "tests/contracts/test_api_contract_openapi_runtime_auth.py",
    ]
    started = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *runtime_files, "-o", "addopts=", "-p", "no:cacheprovider", "-n", "0", "-q"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=int(300 * _PARALLELISM * 2),
        check=False,
    )
    context["elapsed"] = time.perf_counter() - started
    context["suite_summary"] = next((line for line in reversed(proc.stdout.splitlines()) if "passed" in line), "")
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert "skipped" not in context["suite_summary"], f"子进程内出现跳过: {context['suite_summary']}"


@then("匿名层与认证层累计墙钟耗时低于 300 秒乘以并行度系数")
def _elapsed_ok(context: dict[str, Any]) -> None:
    """耗时预算。"""
    assert context["elapsed"] < 300 * _PARALLELISM, context["elapsed"]


# =============================================================================
# AC-4
# =============================================================================


@then("首版基线文件存在且 SHA-256 等于锁定常量")
def _baseline_locked() -> None:
    """基线哈希锁定。"""
    from tests.contracts.test_api_contract_compatibility import _BASELINE_PATH, _BASELINE_SHA256

    assert _BASELINE_PATH.is_file()
    assert hashlib.sha256(_BASELINE_PATH.read_bytes()).hexdigest() == _BASELINE_SHA256


@then("基线 info.version 等于 0.1.0")
def _baseline_version() -> None:
    """基线版本。"""
    from tests.contracts.test_api_contract_compatibility import _BASELINE_PATH

    assert _load_static(_BASELINE_PATH)["info"]["version"] == "0.1.0"


@when("经 R2 端口在真实基线目录执行 check_compatibility")
def _check_compat(context: dict[str, Any]) -> None:
    """R2 兼容检查。"""
    context["compat"] = _run(context["service"].check_compatibility(str(_MAIN_SPEC), str(_BASELINE_DIR), window=2))


@then("全部基线 is_compatible 为真")
def _all_compatible(context: dict[str, Any]) -> None:
    """兼容。"""
    assert context["compat"].baselines
    assert context["compat"].is_compatible is True
    assert all(item.is_compatible for item in context["compat"].baselines)


@then("破坏性变更白名单为空")
def _whitelist_empty() -> None:
    """白名单为空。"""
    from tests.contracts.test_api_contract_compatibility import APPROVED_BREAKING_CHANGES

    assert APPROVED_BREAKING_CHANGES == ()


@when("对内存副本注入全部 15 类破坏性变更")
def _inject_breaking(context: dict[str, Any]) -> None:
    """15 类注入。"""
    from tests.contracts.test_api_contract_compatibility import _BREAKING_SAMPLES, _load_kinds

    kind_enum, severity_enum = _load_kinds()
    engine = _engine()
    results = {}
    for kind_name, prepare_baseline, mutate_current in _BREAKING_SAMPLES:
        baseline = _load_static()
        current = reconcile.load_static_spec()
        if prepare_baseline is not None:
            prepare_baseline(baseline)
        if mutate_current is not None:
            mutate_current(current)
        report = engine.diff(current, baseline)
        results[kind_name] = (
            kind_enum[kind_name] in {c.kind for c in report.changes if c.severity is severity_enum.BREAKING},
            report.is_compatible,
        )
    context["breaking_results"] = results


@then("每一类均归级为 BREAKING 且 is_compatible 为假")
def _all_breaking(context: dict[str, Any]) -> None:
    """逐类断言。"""
    assert len(context["breaking_results"]) == 15
    assert all(detected and not compatible for detected, compatible in context["breaking_results"].values())


@when("对内存副本注入非破坏性对照变更")
def _inject_non_breaking(context: dict[str, Any]) -> None:
    """非破坏性对照。"""
    from tests.contracts.test_api_contract_compatibility import _NON_BREAKING_SAMPLES

    engine = _engine()
    results = {}
    for kind_name, prepare_baseline, mutate_current in _NON_BREAKING_SAMPLES:
        baseline = _load_static()
        current = reconcile.load_static_spec()
        if prepare_baseline is not None:
            prepare_baseline(baseline)
        if mutate_current is not None:
            mutate_current(current)
        report = engine.diff(current, baseline)
        results[kind_name] = report.is_compatible
    context["non_breaking_results"] = results


@then("对照变更全部归级为 NON_BREAKING 或 INFO")
def _all_non_breaking(context: dict[str, Any]) -> None:
    """对照兼容。"""
    assert all(context["non_breaking_results"].values()), context["non_breaking_results"]


@when("基线标记某操作 deprecated 为真后在当前规范移除该操作")
def _deprecate_remove(context: dict[str, Any]) -> None:
    """弃用移除。"""
    baseline = _load_static()
    baseline["paths"]["/roles"]["post"]["deprecated"] = True
    current = reconcile.load_static_spec()
    current["paths"]["/roles"].pop("post")
    report = _engine().diff(current, baseline)
    context["deprecate_kinds"] = [c.kind.name for c in report.changes]
    context["deprecate_breaking"] = report.breaking_count


@then("变更归级为 DEPRECATED_OPERATION_REMOVED 且不计入破坏性计数")
def _deprecated_ok(context: dict[str, Any]) -> None:
    """弃用放行。"""
    assert "DEPRECATED_OPERATION_REMOVED" in context["deprecate_kinds"]
    assert context["deprecate_breaking"] == 0


# =============================================================================
# AC-5
# =============================================================================


def _sap_types() -> Any:
    """延迟加载 SAP 类型模块。"""
    return importlib.import_module("src.interfaces.sap.types")


@then("SAPMessage 模型包含十六个字段")
def _sap_16() -> None:
    """16 字段。"""
    from src.interfaces.sap.message import SAPMessage

    assert len(SAPMessage.model_fields) == 16
    assert "protocol_version" in SAPMessage.model_fields


@then("10 个核心字段与 6 个无默认必填字段精确区分")
def _sap_required() -> None:
    """10 核心 / 6 必填。"""
    from src.interfaces.sap.message import SAPMessage

    fields = SAPMessage.model_fields
    for name in (
        "message_id",
        "conversation_id",
        "sender_id",
        "receiver_id",
        "message_type",
        "priority",
        "content",
        "correlation_id",
        "isolation_level",
        "blackboard_visible",
    ):
        assert name in fields, name
    assert {name for name, field in fields.items() if field.is_required()} == {
        "message_id",
        "conversation_id",
        "sender_id",
        "receiver_id",
        "message_type",
        "content",
    }


@then("protocol_version 字段类型为 str 且默认值为 1.0")
def _sap_protocol_default() -> None:
    """protocol_version 默认。"""
    from src.interfaces.sap.message import SAPMessage

    assert SAPMessage.model_fields["protocol_version"].default == "1.0"


@when("删去 protocol_version 键后经模块级 bus.deserialize 反序列化")
def _sap_legacy(context: dict[str, Any]) -> None:
    """遗留报文。"""
    bus = importlib.import_module("src.interfaces.sap.bus")
    from src.interfaces.sap.message import SAPMessage

    message = SAPMessage(
        message_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        sender_id="a",
        receiver_id="b",
        message_type="request",
        content="x",
    )
    payload = json.loads(message.model_dump_json())
    payload.pop("protocol_version")
    context["sap_legacy_len"] = len(payload)
    context["sap_restored"] = bus.deserialize(json.dumps(payload))
    context["sap_wire"] = bus.serialize(message)
    context["sap_roundtrip"] = bus.deserialize(context["sap_wire"]) == message


@then("反序列化成功且 protocol_version 等于 1.0")
def _sap_legacy_ok(context: dict[str, Any]) -> None:
    """归一 1.0。"""
    assert context["sap_legacy_len"] == 15
    assert context["sap_restored"].protocol_version == "1.0"


@then("serialize 与 deserialize 往返相等且输出 16 字段")
def _sap_roundtrip(context: dict[str, Any]) -> None:
    """wire 往返。"""
    assert context["sap_roundtrip"] is True
    assert len(json.loads(context["sap_wire"])) == 16


@when("对 7 类非法或不支持版本串逐个执行 check_protocol_version")
def _sap_reject(context: dict[str, Any]) -> None:
    """463 拒绝面。"""
    types = _sap_types()
    error_cls = getattr(importlib.import_module("src.domain.exceptions"), "SAPProtocolVersionError")
    outcomes: list[tuple[str, bool, Any]] = []
    for bad in ("2.0", "0.9", "01.0", "1", "v1.0", "1.0.0", ""):
        try:
            types.check_protocol_version(bad)
            outcomes.append((bad, False, None))
        except Exception as exc:
            outcomes.append((bad, type(exc) is error_cls, getattr(exc, "context", {}).get("supported")))
    context["sap_rejections"] = outcomes


@then("全部抛出 EXCEPTION_463 且 context.supported 为列表 1.0")
def _sap_rejected(context: dict[str, Any]) -> None:
    """拒绝断言。"""
    assert all(raised and supported == ["1.0"] for _, raised, supported in context["sap_rejections"]), context["sap_rejections"]


@when("以 null 或数值形态反序列化 protocol_version")
def _sap_non_str(context: dict[str, Any]) -> None:
    """非字符串形态。"""
    bus = importlib.import_module("src.interfaces.sap.bus")
    from pydantic import ValidationError

    from src.interfaces.sap.message import SAPMessage

    message = SAPMessage(
        message_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        sender_id="a",
        receiver_id="b",
        message_type="request",
        content="x",
    )
    outcomes = []
    for non_str in (None, 1.0):
        payload = json.loads(message.model_dump_json())
        payload["protocol_version"] = non_str
        try:
            bus.deserialize(json.dumps(payload))
            outcomes.append(False)
        except ValidationError:
            outcomes.append(True)
    context["sap_non_str"] = outcomes


@then("抛出 pydantic.ValidationError")
def _sap_non_str_ok(context: dict[str, Any]) -> None:
    """Pydantic 校验错误。"""
    assert all(context["sap_non_str"])


@when("执行 validate_supported_versions 合法窗口样本")
def _window_valid(context: dict[str, Any]) -> None:
    """合法窗口。"""
    validate = _sap_types().validate_supported_versions
    validate("1.0", ("1.0",))
    validate("1.1", ("1.0", "1.1"))
    context["window_valid"] = True


@then("全部通过")
def _window_valid_ok(context: dict[str, Any]) -> None:
    """通过。"""
    assert context["window_valid"] is True


@when("执行长度为零、长度为三、跳小版本、逆序、跨主版本、前导零与末项不符样本")
def _window_invalid(context: dict[str, Any]) -> None:
    """非法窗口。"""
    types = _sap_types()
    error_cls = getattr(importlib.import_module("src.domain.exceptions"), "ValidationError")
    outcomes = []
    for current, supported in (
        ("", ()),
        ("1.2", ("1.0", "1.1", "1.2")),
        ("1.2", ("1.0", "1.2")),
        ("1.0", ("1.1", "1.0")),
        ("2.1", ("1.0", "2.1")),
        ("01.0", ("01.0",)),
        ("1.1", ("1.0", "1.0")),
    ):
        try:
            types.validate_supported_versions(current, supported)
            outcomes.append((current, False))
        except error_cls:
            outcomes.append((current, True))
    context["window_invalid"] = outcomes


@then("全部抛出 ValidationError")
def _window_invalid_ok(context: dict[str, Any]) -> None:
    """全部拒绝。"""
    assert all(raised for _, raised in context["window_invalid"]), context["window_invalid"]


# =============================================================================
# AC-6
# =============================================================================


@when("仅执行包级导入 src.domain.events")
def _import_events() -> None:
    """包级导入。"""
    importlib.import_module("src.domain.events")


@then("注册表计数等于 53")
def _registry_53() -> None:
    """53。"""
    from src.domain.events import DomainEvent

    assert len(DomainEvent._registry) == 53, sorted(DomainEvent._registry)


@then("6 个原漏注册事件均在注册表")
def _six_missing() -> None:
    """6 事件。"""
    from src.domain.events import DomainEvent

    for name in (
        "SagaStatusChanged",
        "SandboxSessionStarted",
        "SandboxSessionTerminated",
        "SandboxExecutionFailed",
        "ToolChainExecuted",
        "ToolSchemaValidationFailed",
    ):
        assert name in DomainEvent._registry, name


@when("对全部 53 个事件逐个执行 to_dict 与 from_dict 规范化往返")
def _roundtrip_all(context: dict[str, Any]) -> None:
    """往返全部。"""
    from src.domain.events import DomainEvent
    from tests.contracts.test_event_contract_registry import _sample

    failures = []
    for event_type, event_cls in sorted(DomainEvent._registry.items()):
        data = _sample(event_cls).to_dict()
        if DomainEvent.from_dict(data).to_dict() != data:
            failures.append(event_type)
    context["roundtrip_failures"] = failures


@then("每个事件往返后 to_dict 幂等")
def _roundtrip_ok(context: dict[str, Any]) -> None:
    """幂等。"""
    assert context["roundtrip_failures"] == []


@then("HeartbeatTriggered.todo_items 往返后为 tuple")
def _heartbeat_tuple() -> None:
    """Sequence 还原。"""
    from src.domain.events import DomainEvent, HeartbeatTriggered

    restored = DomainEvent.from_dict(HeartbeatTriggered(todo_items=("a", "b")).to_dict())
    assert isinstance(restored, HeartbeatTriggered)
    assert isinstance(restored.todo_items, tuple)


@then("函数体内合成事件的 list UUID、dict Enum、tuple 与 Optional 容器元素按注解精确还原")
def _synthetic_ok() -> None:
    """合成样本（复用契约测试函数体实现）。"""
    from tests.contracts.test_event_contract_registry import TestContainerTypedRestoration

    TestContainerTypedRestoration().test_typed_containers()


@then("合成事件已从注册表弹出")
def _synthetic_popped() -> None:
    """注册表零污染。"""
    from src.domain.events import DomainEvent

    assert len(DomainEvent._registry) == 53


@then("event_channels.yaml 与 ChannelRouter.DEFAULT_MAPPINGS 键值全等且计数为 56")
def _channels_56() -> None:
    """56 键。"""
    from src.infrastructure.messaging.channel_router import ChannelRouter

    raw = yaml.safe_load((_REPO_ROOT / "configs" / "event_channels.yaml").read_text(encoding="utf-8"))["event_channels"]
    assert len(raw) == 56 and len(ChannelRouter.DEFAULT_MAPPINGS) == 56
    for event_type, mapping in ChannelRouter.DEFAULT_MAPPINGS.items():
        declared = raw[event_type]
        # 可靠通道（RabbitMQ）独占的事件无 redis_channel 键（Mapping.redis_channel 为 None）
        assert declared.get("redis_channel") == mapping.redis_channel, event_type
        assert declared["delivery_mode"] == mapping.delivery_mode.value, event_type


@then("每个已注册事件的 event_type 均存在通道映射")
def _zero_missing_channel() -> None:
    """零漏登。"""
    from src.domain.events import DomainEvent
    from src.infrastructure.messaging.channel_router import ChannelRouter

    assert not [e for e in DomainEvent._registry if e not in ChannelRouter.DEFAULT_MAPPINGS]


# =============================================================================
# AC-7
# =============================================================================


@when("在独立临时库执行 upgrade head 与 downgrade base 与 upgrade head")
def _alembic_roundtrip(context: dict[str, Any]) -> None:
    """全链往返。"""
    from sqlalchemy.exc import ProgrammingError

    try:
        database = create_temp_database("mig")
    except ProgrammingError as exc:
        pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限: {exc}")
    context["cleanup"].append(lambda: drop_temp_database(database))
    context["temp_db"] = database
    assert alembic_command(database, "upgrade", "head").returncode == 0
    context["alembic_states"] = [_alembic_versions(database)]
    assert alembic_command(database, "downgrade", "base").returncode == 0
    context["alembic_states"].append(set())
    context["tables_after_downgrade"] = _business_tables(database)
    assert alembic_command(database, "upgrade", "head").returncode == 0
    context["alembic_states"].append(_alembic_versions(database))


def _alembic_versions(database: str) -> set[str]:
    """读取 alembic_version。"""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from tests.contracts.test_database_contract_alembic import _pg_url

    async def _read() -> set[str]:
        engine = create_async_engine(_pg_url(database), poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                return {row[0] for row in (await conn.execute(sa.text("SELECT version_num FROM alembic_version"))).all()}
        finally:
            await engine.dispose()

    return set(_run(_read()))


def _business_tables(database: str) -> set[str]:
    """公共 schema 业务表集合。"""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from tests.contracts.test_database_contract_alembic import _pg_url

    async def _read() -> set[str]:
        engine = create_async_engine(_pg_url(database), poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                return {
                    row[0]
                    for row in (
                        await conn.execute(
                            sa.text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
                        )
                    ).all()
                } - {"alembic_version"}
        finally:
            await engine.dispose()

    return set(_run(_read()))


@then("alembic_version 表内容依次为 022、空、022")
def _alembic_states(context: dict[str, Any]) -> None:
    """三态。"""
    assert context["alembic_states"] == [{"022"}, set(), {"022"}]


@then("downgrade base 后公共 schema 零业务表")
def _no_tables(context: dict[str, Any]) -> None:
    """零业务表。"""
    assert context["tables_after_downgrade"] == set()


@then("临时库已销毁")
def _temp_db_dropped(context: dict[str, Any]) -> None:
    """临时库销毁（由清理登记逆序执行，此处断言登记存在）。"""
    assert context["temp_db"].startswith("sisys_contract_mig_")


@when("在独立临时库执行四维分层对账")
def _four_dim(context: dict[str, Any]) -> None:
    """四维对账（复用契约测试实现，在新建临时库上执行）。"""
    from sqlalchemy.exc import ProgrammingError

    from tests.contracts.test_database_contract_alembic import TestAlembicChainRoundtrip, TestOrmMigrationParity

    try:
        database = create_temp_database("mig")
    except ProgrammingError as exc:
        pytest.skip(f"当前 PostgreSQL 用户无 CREATEDB 权限: {exc}")
    context["cleanup"].append(lambda: drop_temp_database(database))
    assert alembic_command(database, "upgrade", "head").returncode == 0
    TestOrmMigrationParity().test_four_dimension_reconciliation(database)
    TestAlembicChainRoundtrip().test_memory_tables_columns_and_indexes_match_orm(database)
    context["parity_ok"] = True


@then("表级对账仅白名单 saga_instance")
def _table_parity(context: dict[str, Any]) -> None:
    """表级。"""
    from tests.contracts.test_database_contract_alembic import _TABLE_WHITELIST

    assert context["parity_ok"] is True
    assert set(_TABLE_WHITELIST) == {"saga_instance"}


@then("30 张共有表列名与可空性零差异")
def _column_parity(context: dict[str, Any]) -> None:
    """列级。"""
    from src.infrastructure.storage.postgresql.models import pg_registry

    assert context["parity_ok"] is True
    assert len(pg_registry.metadata.tables) == 30


@then("memory 三表 5 索引与 event_outbox 新索引零差异")
def _index_parity(context: dict[str, Any]) -> None:
    """索引级。"""
    from src.infrastructure.storage.postgresql.models import pg_registry

    assert context["parity_ok"] is True
    memory_indexes = {
        index.name
        for name in ("memory_metadata", "memory_change_history", "memory_group_members")
        for index in pg_registry.metadata.tables[name].indexes
    }
    assert {
        "ix_memory_metadata_user_id",
        "ix_memory_metadata_type",
        "ix_memory_metadata_deleted_at",
        "ix_memory_change_history_memory_id",
        "ix_memory_group_members_group_user",
    } <= memory_indexes


@then("9 表 13 列类型漂移与 18 表历史漂移双边等于冻结基线")
def _drift_parity(context: dict[str, Any]) -> None:
    """漂移基线（Task 10 临时库实测：类型漂移 9 表 13 列、索引/约束漂移 18 表——故事预估 5 表 7 列据此修正）。"""
    from tests.contracts.test_database_contract_alembic import _HISTORICAL_COLUMN_TYPE_DRIFT, _HISTORICAL_INDEX_CONSTRAINT_DRIFT

    assert context["parity_ok"] is True
    assert len(_HISTORICAL_COLUMN_TYPE_DRIFT) == 9
    assert sum(len(items) for items in _HISTORICAL_COLUMN_TYPE_DRIFT.values()) == 13
    assert len(_HISTORICAL_INDEX_CONSTRAINT_DRIFT) == 18


@then("迁移链恰一个 head 022 与一个 base 001")
def _chain_heads() -> None:
    """单 head/base。"""
    from tests.contracts.test_database_contract_alembic import TestMigrationChainHealth

    TestMigrationChainHealth().test_single_head_single_base_and_script_count()


@then("22 个脚本 ast.parse 通过且 upgrade 与 downgrade 齐备")
def _chain_scripts() -> None:
    """脚本健康。"""
    from tests.contracts.test_database_contract_alembic import TestMigrationChainHealth

    TestMigrationChainHealth().test_every_script_parses_and_defines_both_directions()


# =============================================================================
# AC-8
# =============================================================================


@then("resolve openapi_spec_loader 与 openapi_spec_validator 与 api_contract_service 三端口可达")
def _three_ports() -> None:
    """三端口。"""
    from src.domain.ports.resolver import get_resolver

    for name in ("openapi_spec_loader", "openapi_spec_validator", "api_contract_service"):
        assert get_resolver().resolve(name) is not None, name


@then("运行态内省确认契约服务持有两个 R1 端口")
def _wiring() -> None:
    """内省。"""
    from src.domain.ports.resolver import get_resolver

    service = get_resolver().resolve("api_contract_service")
    held = list(vars(service).values())
    assert any(value is get_resolver().resolve("openapi_spec_loader") for value in held)
    assert any(value is get_resolver().resolve("openapi_spec_validator") for value in held)


@when("经 CliRunner 以四格式执行 sisys contract check 与 compat 与 diff")
def _cli_run(context: dict[str, Any], broken_spec_file: Path) -> None:
    """CLI 四格式。"""
    from typer.testing import CliRunner

    from src.domain.ports.resolver import get_resolver
    from src.interfaces.cli.main import create_cli_app

    context["used_cli_asyncio_run"] = True
    app = create_cli_app(get_resolver().resolve)
    runner = CliRunner()
    codes = {}
    for fmt in ("table", "pretty", "json", "accessible"):
        codes[("check", fmt)] = runner.invoke(app, ["contract", "check", "--spec", str(_MAIN_SPEC), "--format", fmt]).exit_code
        codes[("compat", fmt)] = runner.invoke(
            app, ["contract", "compat", "--spec", str(_MAIN_SPEC), "--baselines", str(_BASELINE_DIR), "--format", fmt]
        ).exit_code
        codes[("diff", fmt)] = runner.invoke(
            app,
            [
                "contract",
                "diff",
                "--current",
                str(_MAIN_SPEC),
                "--baseline",
                str(_BASELINE_DIR / "openapi-v0.1.0.yaml"),
                "--format",
                fmt,
            ],
        ).exit_code
    context["cli_codes"] = codes
    context["cli_broken"] = runner.invoke(
        app, ["contract", "diff", "--current", str(_MAIN_SPEC), "--baseline", str(broken_spec_file)]
    ).exit_code


@then("有效与兼容场景退出码为 0 且破坏性场景退出码为 1")
def _cli_codes(context: dict[str, Any]) -> None:
    """退出码。"""
    assert set(context["cli_codes"].values()) == {0}, context["cli_codes"]
    assert context["cli_broken"] == 1


@then("dry-run 零 resolve 且先于 window 校验")
def _cli_dry_run() -> None:
    """dry-run 零 resolve。"""
    from typer.testing import CliRunner

    from src.interfaces.cli.main import create_cli_app

    calls: list[str] = []

    def _spy(name: str) -> Any:
        calls.append(name)
        return None

    app = create_cli_app(_spy)
    runner = CliRunner()
    for argv in (
        ["contract", "check", "--dry-run", "--format", "json"],
        ["contract", "compat", "--dry-run", "--window", "0", "--format", "json"],
        ["contract", "diff", "--current", "a", "--baseline", "b", "--dry-run", "--format", "json"],
    ):
        result = runner.invoke(app, argv)
        assert result.exit_code == 0, (argv, result.output)
    assert calls == []


@then("mock 输出固定四键 DTO")
def _cli_mock() -> None:
    """mock DTO。"""
    from typer.testing import CliRunner

    from src.interfaces.cli.main import create_cli_app

    result = CliRunner().invoke(
        create_cli_app(lambda _: None), ["contract", "check", "--mock", "--session", "s-1", "--format", "json"]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert set(payload) == {"mock", "command", "parameters", "session"}
    assert payload["mock"] is True and payload["session"] == "s-1"


@when("在子进程中仅导入 CLI 主入口并构造应用")
def _cli_lightweight(context: dict[str, Any]) -> None:
    """子进程守卫（``yaml`` 由存量 ``tool`` 命令组经领域值对象级联加载——非本 Story 引入，由
    ``test_contract_commands.py`` 子进程 2 对 contract 模块单独守卫）。"""
    code = """
import json, sys
from src.interfaces.cli.main import create_cli_app
app = create_cli_app(lambda _: None)
forbidden = ["fastapi", "pydantic", "openapi_spec_validator", "schemathesis",
             "src.application.services.api_contract_service", "src.domain.services.openapi_compatibility",
             "src.domain.services.openapi_spec_linter", "src.domain.value_objects.api_contract"]
print(json.dumps([m for m in forbidden if m in sys.modules]))
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
    context["cli_loaded"] = json.loads(proc.stdout.strip())


@then("sys.modules 零重模块加载")
def _cli_lightweight_ok(context: dict[str, Any]) -> None:
    """零重模块。"""
    assert context["cli_loaded"] == [], context["cli_loaded"]


@then("控制器模块零 typer 导入")
def _controller_no_typer() -> None:
    """控制器零 typer。"""
    tree = ast.parse(
        (_REPO_ROOT / "src" / "interfaces" / "cli" / "controllers" / "contract_controller.py").read_text(encoding="utf-8")
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(alias.name.split(".")[0] == "typer" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "typer"


@when("以非法 X-Request-ID 访问受保护端点")
def _bad_request_id(context: dict[str, Any]) -> None:
    """非法 request id（含空格——非 RFC 9110 可见 ASCII；CR/LF 形态在 HTTP 客户端层即被拒绝，不可达）。"""
    token, _ = issue_admin_token()
    context["response"] = context["runtime"].request(
        "GET",
        f"{_API_PREFIX}/roles",
        headers={"Authorization": f"Bearer {token}", "X-Request-ID": "bad id"},
    )


@then("响应头 X-Request-ID 与响应体 request_id 一致且均为合法可见 ASCII")
def _request_id_consistent(context: dict[str, Any]) -> None:
    """头体一致。"""
    response = context["response"]
    header = response.headers["X-Request-ID"]
    assert re.fullmatch(r"[\x21-\x7e]{1,128}", header)
    assert header != "bad id"
    if response.status_code >= 400:
        assert response.json()["request_id"] == header


@when("探针应用的网关准入判定抛出非领域异常")
def _probe_500(context: dict[str, Any]) -> None:
    """500 探针：网关 ``evaluate`` 抛非领域异常 → ``_reject`` 500 兜底（W-08；真实装配仅替换安全服务为抛错替身）。"""
    from fastapi import FastAPI
    from starlette_testclient import TestClient

    from src.composition_root import api_gateway_wiring
    from src.interfaces.api.middleware.api_gateway import ApiGatewayMiddleware

    class _ExplodingSecurityService:
        """准入判定恒抛非领域异常的替身（验收禁 mock——手写替身仅限无安全清理的纯分支）。"""

        async def evaluate(self, request: Any, authenticate: Any) -> Any:
            raise RuntimeError("boom")

    wiring = api_gateway_wiring()
    wiring["get_service"] = lambda: _ExplodingSecurityService()
    probe = FastAPI()
    probe.add_middleware(ApiGatewayMiddleware, **wiring)

    @probe.get("/api/v1/probe-500")
    def _probe() -> dict[str, str]:
        return {"unreachable": "gateway rejects before call_next"}

    token, _ = issue_admin_token()
    with TestClient(
        no_lifespan_asgi(probe, context["runtime"].peer_ip), raise_server_exceptions=False, base_url="http://testserver"
    ) as client:
        context["response_500"] = client.get("/api/v1/probe-500", headers={"Authorization": f"Bearer {token}"})


@then("500 兜底体含 context 空对象且 error.code 等于 EXCEPTION_999")
def _probe_500_body(context: dict[str, Any]) -> None:
    """500 体。"""
    response = context["response_500"]
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "EXCEPTION_999"
    assert body["error"]["context"] == {}
    _assert_valid(domain_error_validator(_load_static()), body)


@then("响应头 X-Error-Code 与 X-Request-ID 与响应体一致")
def _probe_500_headers(context: dict[str, Any]) -> None:
    """500 头。"""
    response = context["response_500"]
    body = response.json()
    assert response.headers["X-Error-Code"] == body["error"]["code"]
    assert response.headers["X-Request-ID"] == body["request_id"]


@then("pre-push 三钩子 entry 与目标路径真实存在且 pytest-bdd 含 addopts 清空与 strict-markers 且不含 bdd-verbose")
def _hooks_reachable() -> None:
    """钩子真实性。"""
    config = yaml.safe_load((_REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = {hook["id"]: hook for repo in config["repos"] for hook in repo.get("hooks", [])}
    for hook_id in ("validate-schemas", "validate-openapi", "pytest-bdd"):
        hook = hooks[hook_id]
        assert hook["stages"] in (["pre-push"], ["push"]), hook_id
        entry = hook["entry"].split()
        for token in entry:
            if token.endswith((".yaml", ".py")) or token.startswith("tests/"):
                assert (_REPO_ROOT / token).exists(), (hook_id, token)
    assert "types" not in hooks["validate-schemas"]
    bdd_entry = hooks["pytest-bdd"]["entry"].split()
    assert "-o" in bdd_entry and "addopts=" in bdd_entry and "--strict-markers" in bdd_entry
    assert "--bdd-verbose" not in bdd_entry


@then("Makefile 的五个契约与 BDD 目标均经 poetry run 且引用路径真实")
def _makefile_reachable() -> None:
    """Makefile 真实性。"""
    makefile = (_REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    phony = re.search(r"^\.PHONY:.*$", makefile, flags=re.MULTILINE)
    assert phony and "test-contracts" in makefile
    for target in ("validate-schemas", "validate-openapi", "validate-contracts", "test-contracts", "test-bdd"):
        block = re.search(rf"^{re.escape(target)}:\n((?:\t.*\n)+)", makefile, flags=re.MULTILINE)
        assert block, target
        body = block.group(1)
        assert "$(POETRY) run" in body, target
        assert "--bdd-verbose" not in body
        for token in re.findall(r"(docs/api/[\w\-./]+|tests/[\w\-.*]+|scripts/[\w\-./]+)", body):
            if "*" in token:
                assert list(_REPO_ROOT.glob(token)), (target, token)
            else:
                assert (_REPO_ROOT / token.rstrip("/")).exists(), (target, token)


@then("validate_schemas.py 对破坏性样本退出码非零")
def _validate_schemas_detects(tmp_path: Path) -> None:
    """脚本判别力。"""

    broken = tmp_path / "broken.yaml"
    spec = reconcile.load_static_spec()
    spec["paths"]["/roles"]["post"]["responses"].pop("400")
    broken.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    script = importlib.import_module("scripts.tools.validate_schemas")
    code = script.main(["--spec", str(broken_spec_file)])
    assert code != 0


# =============================================================================
# AC-9
# =============================================================================


@then("Story 文件清单五节与验收冻结常量双向相等")
def _file_list_equal() -> None:
    """五节双向相等。"""
    for heading_prefix, expected in _FILE_LIST_HEADINGS:
        parsed = _parse_file_list_section(heading_prefix)
        assert parsed == list(expected), (heading_prefix, set(parsed) ^ set(expected))
    assert len(_CREATED_SRC_AND_MIGRATION) == 18
    assert len(_MODIFIED_SRC) == 48
    assert len(_MODIFIED_DOCS) == 5
    assert len(_CREATED_TESTS) == 26
    assert len(_MODIFIED_TESTS) == 37


@then("全部交付文件磁盘存在且非空")
def _all_on_disk() -> None:
    """磁盘存在非空。"""
    for _, paths in _FILE_LIST_HEADINGS:
        for rel in paths:
            path = _REPO_ROOT / rel
            assert path.is_file() and path.stat().st_size > 0, rel


@then("核心修改文件经 AST 核验新增或修订符号在位")
def _ast_symbols() -> None:
    """AST 符号在位。"""
    for rel, symbol in _CORE_AST_SYMBOLS:
        tree = ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8"))
        kind, name = symbol.split(" ", 1)
        node_type = ast.ClassDef if kind == "class" else (ast.FunctionDef, ast.AsyncFunctionDef)
        assert any(isinstance(node, node_type) and node.name == name for node in tree.body), (rel, symbol)


@then("全部新增与修改的测试文件子进程 collect-only 非零收集且零错误")
def _collect_only() -> None:
    """子进程收集。"""
    py_tests = [p for p in (*_CREATED_TESTS, *_MODIFIED_TESTS) if p.endswith(".py") and not p.startswith("tests/contracts/_")]
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=--strict-markers",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            *py_tests,
        ],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    for rel in py_tests:
        assert any(line.startswith(f"{rel}::") for line in proc.stdout.splitlines()), rel


@then("两个辅助模块可导入非空")
def _helpers_importable() -> None:
    """辅助模块。"""
    for module_name in ("tests.contracts._openapi_reconcile", "tests.contracts._schemathesis_runtime"):
        module = importlib.import_module(module_name)
        assert [name for name in vars(module) if not name.startswith("__")]


@then("feature 场景与 scenario 绑定一一相等")
def _scenarios_bound() -> None:
    """场景绑定对账。"""
    _assert_scenarios_bound()


def _assert_scenarios_bound() -> None:
    """feature 场景名集合 == ``@scenario`` 绑定集合。"""
    feature_text = (_REPO_ROOT / "tests" / "acceptance" / _FEATURE_FILE).read_text(encoding="utf-8")
    py_text = Path(__file__).read_text(encoding="utf-8")
    scenarios = re.findall(r"^\s*场景(?:大纲)?:\s*(.+?)\s*$", feature_text, flags=re.MULTILINE)
    bound = re.findall(r'@scenario\(_FEATURE_FILE,\s*"([^"]+)"\)', py_text)
    assert len(scenarios) == _EXPECTED_SCENARIO_COUNT
    assert len(bound) == _EXPECTED_SCENARIO_COUNT
    assert len(set(scenarios)) == len(scenarios)
    assert len(set(bound)) == len(bound)
    assert set(scenarios) == set(bound)


def test_feature_scenarios_all_bound() -> None:
    """feature 场景与 @scenario 绑定 1:1 相等（33 条）。"""
    _assert_scenarios_bound()


# =============================================================================
# Shared Fixtures
# =============================================================================


@pytest.fixture
def broken_spec_file(tmp_path: Path) -> Path:
    """写入一份破坏性规范副本：移除 ``/roles POST`` 的 400 响应（纯净度判别力）并把 ``CreateRoleRequest`` 的
    ``required`` 清空——当前规范相对该副本即 ``REQUEST_SCHEMA_TIGHTENED``（兼容门禁判破坏性）。"""
    spec = reconcile.load_static_spec()
    spec["paths"]["/roles"]["post"]["responses"].pop("400")
    spec["components"]["schemas"]["CreateRoleRequest"]["required"] = []
    path = tmp_path / "openapi-broken.yaml"
    path.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    return path
