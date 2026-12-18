"""SDD 架构约束验证测试——API 契约治理（Story 7-6 — AC-8 / W-14）。

Task 11.4 落位 ``TestToolchainHooksReachable``：pre-commit 三 ``pre-push`` 钩子、Makefile 目标与
``scripts/tools/validate_schemas.py`` 全部指向真实路径且可执行（此前 ``validate-openapi`` 指向不存在的
``openapi/openapi.yaml``、``pytest-bdd`` 指向不存在的 ``tests/features/`` 并携带无效 ``--bdd-verbose``、
``validate-schemas`` 带 ``types: [python]`` 致纯规范改动永不触发）。Task 13 在本文件扩展分层白盒、判环、
验证器自检、CLI 轻量与 ``W-01``~``W-14`` 双向对账。

Author: SISYS Team
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PRE_COMMIT = _REPO_ROOT / ".pre-commit-config.yaml"
_MAKEFILE = _REPO_ROOT / "Makefile"
_VALIDATE_SCRIPT = _REPO_ROOT / "scripts" / "tools" / "validate_schemas.py"
_MAIN_SPEC = _REPO_ROOT / "docs" / "api" / "openapi.yaml"
_EMBEDDING_SPEC = _REPO_ROOT / "docs" / "api" / "openapi-embedding.yaml"
_BASELINE_SPEC = _REPO_ROOT / "docs" / "api" / "baselines" / "openapi-v0.1.0.yaml"
_SDD_HOOKS = ("validate-schemas", "validate-openapi", "pytest-bdd")


def _hooks() -> dict[str, dict[str, Any]]:
    """解析 pre-commit 配置为 ``id → hook`` 映射。"""
    config = yaml.safe_load(_PRE_COMMIT.read_text(encoding="utf-8"))
    return {hook["id"]: hook for repo in config["repos"] for hook in repo.get("hooks", [])}


def _makefile_targets() -> dict[str, list[str]]:
    """解析 Makefile 为 ``目标 → 行列表``（目标行余部 + 缩进命令体；含 ``.PHONY`` / ``help`` 等特殊目标）。"""
    targets: dict[str, list[str]] = {}
    current: str | None = None
    for line in _MAKEFILE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+):\s*(.*)$", line)
        if match:
            current = match.group(1)
            targets.setdefault(current, [])
            if match.group(2).strip():
                targets[current].append(match.group(2).strip())
            continue
        if current is not None and line.startswith("\t"):
            targets[current].append(line[1:])
    return targets


class TestToolchainHooksReachable:
    """W-14：pre-commit 三 ``pre-push`` 钩子与 Makefile 目标指向真实路径且可执行。"""

    @pytest.mark.parametrize("hook_id", _SDD_HOOKS)
    def test_sdd_hooks_run_at_pre_push_stage(self, hook_id: str) -> None:
        """三个 SDD 钩子统一 ``stages: [pre-push]``（``push`` 为旧别名，显式规范名防误读）。"""
        assert _hooks()[hook_id]["stages"] == ["pre-push"], hook_id

    def test_validate_schemas_hook_has_no_python_type_filter_and_script_exists(self) -> None:
        """``validate-schemas`` 不带 ``types: [python]``（纯规范/事件改动同样触发）且入口脚本真实存在。"""
        hook = _hooks()["validate-schemas"]
        assert "types" not in hook
        assert hook["entry"].endswith("scripts/tools/validate_schemas.py")
        assert _VALIDATE_SCRIPT.is_file()

    def test_validate_openapi_hook_points_to_real_spec_files(self) -> None:
        """``validate-openapi`` 经 ``poetry run openapi-spec-validator`` 校验主规范、嵌入规范与首版基线。"""
        entry = _hooks()["validate-openapi"]["entry"]
        assert entry.startswith("poetry run openapi-spec-validator")
        referenced = [part for part in entry.split() if part.endswith(".yaml")]
        assert {_MAIN_SPEC, _EMBEDDING_SPEC, _BASELINE_SPEC} <= {_REPO_ROOT / part for part in referenced}
        for path in referenced:
            assert (_REPO_ROOT / path).is_file(), path

    def test_pytest_bdd_hook_collects_acceptance_with_clean_addopts(self) -> None:
        """``pytest-bdd`` 对 ``tests/acceptance`` 收集，绕过全局 ``--cov``/``-n auto`` 且不含无效 ``--bdd-verbose``。"""
        entry = _hooks()["pytest-bdd"]["entry"]
        assert "-o addopts=" in entry and "--strict-markers" in entry
        assert "--bdd-verbose" not in entry
        assert "tests/acceptance" in entry
        assert (_REPO_ROOT / "tests" / "acceptance").is_dir()
        assert "tests/features/" not in entry


class TestMakefileTargetsReachable:
    """Makefile：``validate-*`` / ``test-contracts`` / ``test-bdd`` 经 ``$(POETRY) run``、路径真实、登记完备。"""

    def test_targets_are_registered_phony_and_in_help(self) -> None:
        """五个目标均登记于 ``.PHONY`` 且 ``help:`` 自描述可达。"""
        targets = _makefile_targets()
        phony = " ".join(targets.get(".PHONY", []))
        help_text = "\n".join(targets.get("help", []))
        for name in ("validate-schemas", "validate-openapi", "validate-contracts", "test-contracts", "test-bdd"):
            assert name in targets, name
            assert re.search(rf"\b{name}\b", phony), f"{name} 未登记 .PHONY"
            assert f"make {name}" in help_text, f"{name} 未登记 help:"

    def test_targets_use_poetry_run_and_real_paths(self) -> None:
        """命令体统一经 ``$(POETRY) run``，引用路径真实存在，不再依赖 ``localhost:8000`` 与无效选项。"""
        targets = _makefile_targets()
        bodies = {
            name: "\n".join(targets[name])
            for name in ("validate-schemas", "validate-openapi", "validate-contracts", "test-contracts", "test-bdd")
        }
        assert "$(POETRY) run python scripts/tools/validate_schemas.py" in bodies["validate-schemas"]
        assert (
            "$(POETRY) run openapi-spec-validator docs/api/openapi.yaml docs/api/openapi-embedding.yaml"
            in bodies["validate-openapi"]
        )
        assert "docs/api/baselines/openapi-v0.1.0.yaml" in bodies["validate-openapi"]
        assert "$(POETRY) run pytest tests/contracts/test_api_contract_*.py" in bodies["validate-contracts"]
        assert "$(POETRY) run pytest tests/contracts/" in bodies["test-contracts"]
        assert "$(POETRY) run pytest tests/acceptance/ -v" in bodies["test-bdd"]
        for name, body in bodies.items():
            assert "$(PYTHON)" not in body and "$(SCHEMATHESIS)" not in body and "$(OPENAPI_VALIDATOR)" not in body, name
            assert "localhost:8000" not in body and "--bdd-verbose" not in body and "openapi/openapi.yaml" not in body, name
        assert "schemathesis run" not in bodies["validate-contracts"]
        assert "--fixups" not in bodies["validate-contracts"]


def _load_tool() -> Any:
    """以文件路径加载 ``validate_schemas.py`` 为模块对象（非包内模块，经 ``spec_from_file_location``）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("validate_schemas_tool", _VALIDATE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestValidateSchemasScript:
    """``validate_schemas.py`` 薄入口：串联 R2 ``check_spec`` 与领域事件注册校验；破坏性样本非零退出。"""

    def test_main_specs_pass_with_zero_exit(self, capsys: pytest.CaptureFixture[str]) -> None:
        """缺省对主规范（严格）与嵌入规范（宽松）校验通过并核对事件注册 53，退出 0."""
        exit_code = _load_tool().main([])
        assert exit_code == 0
        output = capsys.readouterr().out
        assert "sisys API" in output and "sisys Embedding API" in output
        assert "53" in output

    def test_broken_spec_sample_exits_non_zero(self, tmp_path: Path) -> None:
        """以 ``tmp_path`` 破坏性样本（缺 ``info``、悬空 ``$ref``、遗留 ``nullable: true``）调用 ``main`` → 非零退出."""
        broken = tmp_path / "broken.yaml"
        broken.write_text(
            """openapi: 3.1.0
paths:
  /x:
    get:
      operationId: getX
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Missing'
        '400':
          description: bad
          content:
            application/json:
              schema:
                type: object
                nullable: true
                properties:
                  detail:
                    type: string
""",
            encoding="utf-8",
        )
        assert _load_tool().main(["--spec", str(broken)]) != 0

    def test_unknown_registered_event_count_is_reported(self) -> None:
        """``--expect-events`` 与包级注册数不符 → 非零退出（注册完整性绊线）。"""
        assert _load_tool().main(["--spec", str(_MAIN_SPEC), "--expect-events", "52"]) != 0


class TestCoverageGatesInterfacesTier:
    """7-4-OD-25 / 7-5-OD-6 清偿：``scripts/check_coverage_gates.py`` 增设接口层 ≥85% 档位（摸底实测 96%）。"""

    def test_interfaces_tier_registered_with_other_layers(self) -> None:
        """五档位：domain 90 / application 85 / infrastructure 75 / interfaces 85 / overall 80。"""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "check_coverage_gates_tool", _REPO_ROOT / "scripts" / "check_coverage_gates.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert {path: threshold for path, threshold, _description in module.COVERAGE_GATES} == {
            "src/domain": 90,
            "src/application": 85,
            "src/infrastructure": 75,
            "src/interfaces": 85,
            "src": 80,
        }
