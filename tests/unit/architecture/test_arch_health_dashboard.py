"""Story 7-4 — 健康度仪表盘架构约束验证测试（SDD 规范验证——Task 9）.

验证面（本 Story 交付的 23 个源码模块——AC-11）：
    1. 分层守护：interfaces 新增三模块零 composition_root / infrastructure / entrypoints import；
       application 新增三模块零 infrastructure / interfaces / entrypoints import（HTTP 映射表与码集派生
       住 interfaces 层，application 不得 import——DC-25）；domain 新增八模块第三方 import 零命中，
       且全文（含 docstring 与注释）不出现 sqlalchemy / from src.infrastructure / import src.infrastructure；
       新路由端点挂认证依赖（三写法检测器复用 7-2）；聚合服务与用例两模块零 AgentCheckpointPort 名字
       引用与零 "agent_checkpoint" 端口解析（按名字不按模块——同模块的 CheckpointWithEvaluation 允许且必需）。
    2. 查询面守护：服务、用例、路由、控制器四个模块零事件发布依赖；服务与用例零写方法调用
       （按属性名精确匹配——set_attribute 不在列）。
    3. 新增模块之间模块级 import 无环（AST 判环写在测试内，不引入新工具）。
    4. 链路接线断言清单逐项由归属测试承载（「清单行 → 承载对」显式映射：每个承载对在位、每行非空、
       行标识与故事接线清单表首列逐行一致——代码审查 Round 2 清偿 `7-4-DF2`）。

每个验证器配「内存样本自检」：违规写法必被识别、合法写法必放行。

Run with:
    poetry run pytest tests/unit/architecture/test_arch_health_dashboard.py -v
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

# 7-3 先例（test_arch_api_gateway.py:36）：复用 7-2 的全量 import 遍历与认证依赖三写法检测器
from tests.unit.architecture.test_arch_rest_api import (
    _decorated_route_functions,
    _endpoint_functions,
    _has_auth_dependency,
    _iter_imports,
)

ROOT = Path(__file__).resolve().parents[3]

# 本 Story 交付面的源码模块（相对路径 → 模块名）：File List 的 23 个待创建源码模块
_NEW_MODULES: dict[str, str] = {
    "src/domain/value_objects/latency.py": "src.domain.value_objects.latency",
    "src/domain/services/latency_percentiles.py": "src.domain.services.latency_percentiles",
    "src/domain/ports/latency_metrics.py": "src.domain.ports.latency_metrics",
    "src/infrastructure/monitoring/latency_metrics.py": "src.infrastructure.monitoring.latency_metrics",
    "src/infrastructure/config/latency_metrics.py": "src.infrastructure.config.latency_metrics",
    "src/domain/value_objects/health_status.py": "src.domain.value_objects.health_status",
    "src/domain/value_objects/component_health.py": "src.domain.value_objects.component_health",
    "src/domain/ports/component_probe.py": "src.domain.ports.component_probe",
    "src/domain/value_objects/token_usage.py": "src.domain.value_objects.token_usage",
    "src/domain/ports/token_usage_ledger.py": "src.domain.ports.token_usage_ledger",
    "src/application/ports/health_dashboard.py": "src.application.ports.health_dashboard",
    "src/application/services/health_dashboard_service.py": "src.application.services.health_dashboard_service",
    "src/application/use_cases/get_health_dashboard.py": "src.application.use_cases.get_health_dashboard",
    "src/infrastructure/config/token_usage.py": "src.infrastructure.config.token_usage",
    "src/infrastructure/config/health_dashboard.py": "src.infrastructure.config.health_dashboard",
    "src/infrastructure/monitoring/llm_usage_recorder.py": "src.infrastructure.monitoring.llm_usage_recorder",
    "src/infrastructure/monitoring/component_probes.py": "src.infrastructure.monitoring.component_probes",
    "src/infrastructure/storage/postgresql/models/token_usage.py": ("src.infrastructure.storage.postgresql.models.token_usage"),
    "src/infrastructure/storage/postgresql/models/dead_letter_queue.py": (
        "src.infrastructure.storage.postgresql.models.dead_letter_queue"
    ),
    "src/infrastructure/storage/postgresql/repository/token_usage_ledger_repository.py": (
        "src.infrastructure.storage.postgresql.repository.token_usage_ledger_repository"
    ),
    "src/interfaces/api/health_dashboard.py": "src.interfaces.api.health_dashboard",
    "src/interfaces/cli/commands/system_commands.py": "src.interfaces.cli.commands.system_commands",
    "src/interfaces/cli/controllers/system_controller.py": "src.interfaces.cli.controllers.system_controller",
}
assert len(_NEW_MODULES) == 23

_NEW_DOMAIN_MODULES = tuple(path for path in _NEW_MODULES if path.startswith("src/domain/"))
_NEW_APPLICATION_MODULES = tuple(path for path in _NEW_MODULES if path.startswith("src/application/"))
_NEW_INTERFACES_MODULES = tuple(path for path in _NEW_MODULES if path.startswith("src/interfaces/"))
assert len(_NEW_DOMAIN_MODULES) == 8 and len(_NEW_APPLICATION_MODULES) == 3 and len(_NEW_INTERFACES_MODULES) == 3

_SERVICE_MODULE = "src/application/services/health_dashboard_service.py"
_USE_CASE_MODULE = "src/application/use_cases/get_health_dashboard.py"
_ROUTE_MODULE = "src/interfaces/api/health_dashboard.py"
_CONTROLLER_MODULE = "src/interfaces/cli/controllers/system_controller.py"
#: 查询面四个模块（零事件发布依赖）
_QUERY_FACE_MODULES = (_SERVICE_MODULE, _USE_CASE_MODULE, _ROUTE_MODULE, _CONTROLLER_MODULE)
#: 零写方法调用的两个模块（路由与控制器只做格式适配——R4）
_READ_ONLY_MODULES = (_SERVICE_MODULE, _USE_CASE_MODULE)

#: interfaces 层不得 import 的模块前缀（importlinter 传导禁令 + CLI 架构测试的入口层禁令的白盒化）
_FORBIDDEN_IN_INTERFACES = ("src.composition_root", "src.infrastructure", "src.entrypoints")
#: application 层不得 import 的模块前缀（层序契约 + DC-25：HTTP 映射表与码集派生住 interfaces 层）
_FORBIDDEN_IN_APPLICATION = ("src.infrastructure", "src.interfaces", "src.composition_root", "src.entrypoints")
#: domain 新增文件全文不得出现的子串（不区分大小写）
_FORBIDDEN_DOMAIN_SUBSTRINGS = ("sqlalchemy", "from src.infrastructure", "import src.infrastructure")

_EVENT_PUBLISHER_NAMES = frozenset({"EventPublisher"})
_EVENT_CALL_NAMES = frozenset({"publish", "subscribe"})
_WRITE_METHOD_NAMES = frozenset({"record", "save", "publish", "enqueue", "delete", "set", "set_nx", "set_with_ttl", "hset"})
_RESTORE_PORT_NAMES = frozenset({"AgentCheckpointPort", "agent_checkpoint"})
#: 只读通道所需的同模块名字（允许且必需——服务按名导入）
_READ_ONLY_CHANNEL_NAMES = frozenset({"CheckpointWithEvaluation", "EVALUATION_SESSION_PREFIX"})

# 链路接线断言清单 → 承载测试（故事文件 Task 0 的「链路接线断言清单」表是清单行的单一事实源）
#: 故事文件（下方映射的行标识与之逐行对账——两向防漂移：故事加行须补映射、映射多行须回故事）
_STORY_FILE = ROOT / "_bmad-output" / "implementation-artifacts" / "stories" / "7-4-health-dashboard.md"

#: 故事接线清单表的表头（正则定位——表头文案变动时给出清晰失败，而不是解析出空表）
_WIRING_TABLE_HEADER = re.compile(r"^\|\s*组件\s*\|\s*接线断言\s*\|", flags=re.MULTILINE)

_CONTRACT = "tests/contracts/test_port_contract_health_dashboard.py"
_AGENT_CONTRACT = "tests/contracts/test_port_contract_agent_repository.py"
_API_CONTRACT = "tests/contracts/test_api_contract_health_dashboard.py"
_ACCEPTANCE = "tests/acceptance/test_acceptance_health_dashboard.py"
_DASHBOARD_INTEGRATION = "tests/integration/test_integration_health_dashboard.py"
_TOKEN_INTEGRATION = "tests/integration/test_integration_token_usage.py"
_SERVICE_UNIT = "tests/unit/application/services/test_health_dashboard_service.py"
_LLM_UNIT = "tests/unit/infrastructure/external_services/llm/test_litellm_llm_client.py"
_CLI_UNIT = "tests/unit/interfaces/cli/test_system_commands.py"
_ROUTE_POLICY_UNIT = "tests/unit/domain/services/test_gateway_route_policy.py"
_GATEWAY_ARCH = "tests/unit/architecture/test_arch_api_gateway.py"

#: 接线清单 → 承载对（文件, 关键标识）。行标识取故事接线清单表首列（去反引号）；标识尽量取定义形态
#: （``class X`` / ``def x``）——只有子串可用的两处（路径字面量与 Prometheus 指标名）保留子串并在此注明。
#: 每行至少一个承载对、每个承载对都归属某一行：删掉任一行的全部承载对，或故事表增删行，都会转红。
_WIRING_CHECKLIST: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "latency_metrics",
        (
            (_CONTRACT, "class TestRetrievalLatencyWiring"),
            (_ACCEPTANCE, "def verify_layered_sample_delta"),
        ),
    ),
    (
        "token_usage_ledger",
        (
            (_TOKEN_INTEGRATION, "class TestTokenUsageLedgerMigration"),
            (_CONTRACT, "class TestTokenUsageLedgerPort"),
        ),
    ),
    (
        "llm_usage_recorder",
        (
            (_LLM_UNIT, "class TestUsageRecording"),
            (_TOKEN_INTEGRATION, "class TestUsageRecorderChainIntegration"),
            (_CONTRACT, "class TestLlmUsageRecorderPort"),
        ),
    ),
    (
        "component_health_probes",
        (
            (_CONTRACT, "class TestComponentHealthProbesPort"),
            (_DASHBOARD_INTEGRATION, "class TestComponentProbesIntegration"),
        ),
    ),
    (
        "agent_repository.list_all",
        (
            (_AGENT_CONTRACT, "class TestAgentRepositoryPortContract"),
            (_DASHBOARD_INTEGRATION, "class TestAgentEnumerationIntegration"),
            (_ACCEPTANCE, "def verify_agent_items"),
        ),
    ),
    (
        "events 段三个读面",
        (
            (_CONTRACT, "class TestEventsSectionReadFaces"),
            (_DASHBOARD_INTEGRATION, "class TestEventsSectionReadFacesIntegration"),
            (_ACCEPTANCE, "def verify_outbox_pending_delta"),
            (_ACCEPTANCE, "def verify_dead_letter_delta"),
            (_ACCEPTANCE, "def verify_server_errors_unchanged"),
        ),
    ),
    (
        "评估快照只读通道",
        (
            (_CONTRACT, "def test_resolved_service_holds_the_registered_port"),
            (_SERVICE_UNIT, "def test_evaluation_scores_come_from_the_read_only_channel"),
            (_ACCEPTANCE, "def verify_evaluated_agent_scores"),
        ),
    ),
    (
        "health_dashboard_service / health_dashboard_use_case",
        ((_CONTRACT, "class TestHealthDashboardWiring"),),
    ),
    (
        "REST 端点",
        (
            ("tests/unit/interfaces/api/test_app.py", "/api/v1/system/dashboard"),
            (_ROUTE_POLICY_UNIT, "def test_dashboard_requires_admin_on_standard_tiers"),
            (_GATEWAY_ARCH, "def test_admin_gate_operations_equal_admin_rules"),
            (_API_CONTRACT, "class TestDashboardRuntimeReconciliation"),
        ),
    ),
    (
        "CLI 命令组",
        (
            (_CLI_UNIT, "class TestUnifiedAppMounting"),
            (_CONTRACT, "class TestSystemCliConsumption"),
        ),
    ),
    (
        "span 键注册",
        (
            ("tests/unit/application/test_tracing_decorator.py", "def test_health_dashboard_span_names_literal"),
            (_ACCEPTANCE, "def verify_child_span_attributes"),
        ),
    ),
    (
        "Prometheus 输出",
        (
            (_DASHBOARD_INTEGRATION, "def test_metrics_endpoint_exposes_duration_histogram"),
            (_TOKEN_INTEGRATION, "sisys_token_prompt_total"),
        ),
    ),
    (
        "事件零接线",
        ((_ACCEPTANCE, "def verify_zero_event_publishing"),),
    ),
)
assert len(_WIRING_CHECKLIST) == 13

_WIRING_CARRIERS: tuple[tuple[str, str, str], ...] = tuple(
    (row, relative, marker) for row, carriers in _WIRING_CHECKLIST for relative, marker in carriers
)


def _story_wiring_rows() -> list[str]:
    """故事 Task 0 接线清单表的首列（去反引号）——表头定位失败或解析为空时给出清晰断言."""
    text = _STORY_FILE.read_text(encoding="utf-8")
    header = _WIRING_TABLE_HEADER.search(text)
    assert header is not None, "故事文件里找不到接线清单表的表头「| 组件 | 接线断言 |」"
    rows: list[str] = []
    for line in text[header.start() :].splitlines()[2:]:  # 跳过表头与分隔行
        if not line.startswith("|"):
            break
        rows.append(line.split("|")[1].strip().replace("`", ""))
    return rows


# ===================================================================
# 验证器（纯函数——自检用内存样本，断言用源码文件的 AST）
# ===================================================================


def _parse(source: str) -> ast.Module:
    """解析源码文本（内存样本与文件共用）."""
    return ast.parse(source)


def _tree(relative: str) -> ast.Module:
    """解析源码文件的 AST."""
    return _parse((ROOT / relative).read_text(encoding="utf-8"))


def _forbidden_imports(tree: ast.AST, forbidden: tuple[str, ...]) -> list[str]:
    """全量 import（含函数体内延迟 import）中命中禁入前缀的模块名."""
    return [
        module
        for module in _iter_imports(tree)
        if any(module == prefix or module.startswith(f"{prefix}.") for prefix in forbidden)
    ]


def _third_party_imports(tree: ast.AST) -> list[str]:
    """domain 文件中越出标准库与 src.domain 的 import."""
    return [
        module
        for module in _iter_imports(tree)
        if module.split(".")[0] not in sys.stdlib_module_names and not module.startswith("src.domain")
    ]


def _forbidden_substrings(source: str) -> list[str]:
    """全文（含 docstring 与注释）命中的禁入子串（不区分大小写）."""
    lowered = source.lower()
    return [substring for substring in _FORBIDDEN_DOMAIN_SUBSTRINGS if substring in lowered]


def _referenced_names(tree: ast.AST) -> set[str]:
    """模块引用的全部名字：名字节点、属性访问的属性名、导入导出的名称、字符串字面量（去掉首尾空白）."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value.strip())
    return names


def _called_names(tree: ast.AST) -> set[str]:
    """全部调用中被调用的名字（``obj.method()`` 取 method、``func()`` 取 func）."""
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                called.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                called.add(node.func.id)
    return called


def _event_dependencies(tree: ast.AST) -> set[str]:
    """事件发布依赖：引用了 EventPublisher（按名导入、模块路径末段、名字或属性访问），或调用了 publish / subscribe."""
    imported = _referenced_names(tree) | {module.rsplit(".", 1)[-1] for module in _iter_imports(tree)}
    return (imported & _EVENT_PUBLISHER_NAMES) | (_called_names(tree) & _EVENT_CALL_NAMES)


def _module_level_imports(tree: ast.Module) -> set[str]:
    """只收模块级（顶层语句）的 import——函数体内的延迟 import 不构成加载期依赖."""
    modules: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    """在有向图上做深度优先判环——返回构成环的节点序列（无环为 None）."""
    visiting: set[str] = set()

    def visit(node: str, trail: list[str]) -> list[str] | None:
        if node in visiting:
            return [*trail, node]
        visiting.add(node)
        for target in sorted(graph.get(node, ())):
            cycle = visit(target, [*trail, target])
            if cycle:
                return cycle
        visiting.discard(node)
        return None

    for module in sorted(graph):
        cycle = visit(module, [module])
        if cycle:
            return cycle
    return None


# ===================================================================
# 1. 分层守护
# ===================================================================


class TestLayerConstraints:
    """四层落点成立（六边形层序契约的 AST 白盒化）."""

    @pytest.mark.parametrize("relative", _NEW_INTERFACES_MODULES)
    def test_new_interfaces_modules_stay_within_the_layer(self, relative: str) -> None:
        """interfaces 新增三模块零 composition_root / infrastructure / entrypoints import（含延迟 import）."""
        offenders = _forbidden_imports(_tree(relative), _FORBIDDEN_IN_INTERFACES)
        assert not offenders, f"{relative} 越出接口层: {offenders}"

    @pytest.mark.parametrize("relative", _NEW_APPLICATION_MODULES)
    def test_new_application_modules_stay_within_the_layer(self, relative: str) -> None:
        """application 新增三模块零 infrastructure / interfaces / entrypoints import（DC-25：码集由组合根派生注入）."""
        offenders = _forbidden_imports(_tree(relative), _FORBIDDEN_IN_APPLICATION)
        assert not offenders, f"{relative} 越出应用层: {offenders}"

    @pytest.mark.parametrize("relative", _NEW_DOMAIN_MODULES)
    def test_new_domain_modules_have_zero_third_party_imports(self, relative: str) -> None:
        """domain 新增八模块的 import 只落标准库与 src.domain."""
        offenders = _third_party_imports(_tree(relative))
        assert not offenders, f"{relative} 的 import 越出标准库与 domain: {offenders}"

    @pytest.mark.parametrize("relative", _NEW_DOMAIN_MODULES)
    def test_new_domain_modules_have_no_forbidden_substrings(self, relative: str) -> None:
        """domain 新增八模块全文（含 docstring 与注释）零 sqlalchemy / from src.infrastructure / import src.infrastructure."""
        offenders = _forbidden_substrings((ROOT / relative).read_text(encoding="utf-8"))
        assert not offenders, f"{relative} 全文出现禁入子串: {offenders}"

    def test_route_endpoint_declares_the_auth_dependency(self) -> None:
        """新路由端点挂认证依赖（三写法检测器——位置默认值 / 仅关键字默认值 / Annotated 注解）."""
        tree = _tree(_ROUTE_MODULE)
        endpoints = _decorated_route_functions(tree)
        assert endpoints == {"get_system_dashboard"}, f"路由函数集合漂移: {sorted(endpoints)}"
        functions = _endpoint_functions(tree)
        missing = sorted(name for name in endpoints if not _has_auth_dependency(functions[name]))
        assert not missing, f"端点未挂认证依赖: {missing}"

    def test_route_calls_the_local_admin_gate(self) -> None:
        """路由函数体内按名直接调用本模块的 _require_admin（7-3 admin 门对账检测器识别的写法）."""
        tree = _tree(_ROUTE_MODULE)
        route = _endpoint_functions(tree)["get_system_dashboard"]
        called = {node.func.id for node in ast.walk(route) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        assert "_require_admin" in called, "路由函数体应直接调用 _require_admin(current_user)"
        assert "Depends" in called, "路由函数签名应经 Depends 挂认证依赖"

    @pytest.mark.parametrize("relative", _READ_ONLY_MODULES)
    def test_service_and_use_case_never_reference_the_restore_port(self, relative: str) -> None:
        """聚合服务与用例零 AgentCheckpointPort 名字引用与零 "agent_checkpoint" 端口解析（按名字不按模块）."""
        referenced = _referenced_names(_tree(relative))
        offenders = sorted(referenced & _RESTORE_PORT_NAMES)
        assert not offenders, f"{relative} 引用了恢复式端口: {offenders}"

    def test_service_uses_the_read_only_evaluation_channel(self) -> None:
        """评估分数经只读通道：服务按名导入 CheckpointWithEvaluation 与 EVALUATION_SESSION_PREFIX，并调用 load."""
        names = _referenced_names(_tree(_SERVICE_MODULE)) | _called_names(_tree(_SERVICE_MODULE))
        assert _READ_ONLY_CHANNEL_NAMES <= names, f"服务缺少只读通道名字: {sorted(_READ_ONLY_CHANNEL_NAMES - names)}"
        assert "load" in _called_names(_tree(_SERVICE_MODULE)), "评估读取应经 snapshot_repository.load"

    def test_every_new_module_exists_at_its_declared_path(self) -> None:
        """交付面的 23 个源码模块全部落位（判环集合与分层守护的对象存在）."""
        missing = [relative for relative in _NEW_MODULES if not (ROOT / relative).is_file()]
        assert not missing, f"交付面模块缺失: {missing}"


# ===================================================================
# 2. 查询面守护（零事件、零副作用）
# ===================================================================


class TestQueryFaceGuards:
    """查询面零事件、零副作用."""

    @pytest.mark.parametrize("relative", _QUERY_FACE_MODULES)
    def test_query_face_modules_have_zero_event_dependencies(self, relative: str) -> None:
        """四个模块零 EventPublisher import、零 publish / subscribe 调用."""
        offenders = _event_dependencies(_tree(relative))
        assert not offenders, f"{relative} 依赖事件发布: {sorted(offenders)}"

    @pytest.mark.parametrize("relative", _READ_ONLY_MODULES)
    def test_service_and_use_case_make_zero_write_calls(self, relative: str) -> None:
        """服务与用例零写方法调用（按属性名精确匹配——set_attribute 不在列）."""
        writes = _called_names(_tree(relative)) & _WRITE_METHOD_NAMES
        assert not writes, f"{relative} 调用了写方法: {sorted(writes)}"

    def test_service_does_not_inject_an_event_publisher(self) -> None:
        """聚合服务的构造参数里没有事件发布相关依赖（查询面不持有发布通道）."""
        service = next(
            node
            for node in ast.walk(_tree(_SERVICE_MODULE))
            if isinstance(node, ast.ClassDef) and node.name == "HealthDashboardService"
        )
        initializer = next(node for node in service.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
        parameters = {argument.arg for argument in initializer.args.args + initializer.args.kwonlyargs}
        offenders = sorted(name for name in parameters if "publish" in name.lower() or "event_bus" in name.lower())
        assert not offenders, f"聚合服务不应注入事件发布依赖: {offenders}"
        assert "outbox_repository" in parameters and "dead_letter_queue" in parameters, "只消费两者的读面"


# ===================================================================
# 3. 循环依赖检测
# ===================================================================


class TestNoCircularImports:
    """新增模块间的循环依赖检测：模块级 import 的有向图深度优先判环（不引入新工具）."""

    def test_new_modules_form_a_directed_acyclic_graph(self) -> None:
        """本 Story 交付面的 23 个模块之间无循环依赖（函数体内的延迟 import 不计入加载期依赖）."""
        modules = set(_NEW_MODULES.values())
        graph = {
            module: {imported for imported in _module_level_imports(_tree(relative)) if imported in modules}
            for relative, module in _NEW_MODULES.items()
        }
        assert any(graph.values()), "判环图为空——模块名派生或 import 收集失效（守护恒绿的假象）"
        cycle = _find_cycle(graph)
        assert cycle is None, f"新增模块存在循环依赖: {' -> '.join(cycle or [])}"

    def test_cycle_detector_reports_a_cycle(self) -> None:
        """判环器判别力自检：含环的图必被报出，无环图与菱形结构不被误报."""
        assert _find_cycle({"a": {"b"}, "b": {"c"}, "c": {"a"}}) is not None
        assert _find_cycle({"a": {"b", "c"}, "b": {"d"}, "c": {"d"}, "d": set()}) is None
        assert _find_cycle({"a": {"a"}}) is not None
        assert _find_cycle({"a": set(), "b": set()}) is None

    def test_module_level_import_collector_ignores_deferred_imports(self) -> None:
        """模块级 import 收集器自检：函数体内的延迟 import 不计入加载期依赖，相对导入不计入."""
        tree = _parse(
            "from src.application.ports.health_dashboard import HealthDashboard\n"
            "import json\n"
            "def build():\n"
            "    from src.infrastructure.config.health_dashboard import build_component_probes\n"
            "    from .sibling import helper\n"
            "    return helper\n"
        )
        assert _module_level_imports(tree) == {"src.application.ports.health_dashboard", "json"}


# ===================================================================
# 4. 验证器自检（内存样本——违规写法必被识别、合法写法必放行）
# ===================================================================


class TestVerifierSelfChecks:
    """每个验证器的判别力自检（旧写法必被识别、合法写法必放行）."""

    def test_import_detector_catches_deferred_and_prefixed_offenders(self) -> None:
        """禁入 import 检测器：函数体内的延迟 import 与子模块前缀命中；同层合法 import 放行."""
        offending = _parse(
            "from src.application.ports.health_dashboard import HealthDashboardPort\n"
            "def build():\n"
            "    from src.infrastructure.monitoring.component_probes import ConnectionManagerComponentProbe\n"
            "    import src.composition_root\n"
            "    return build\n"
        )
        assert _forbidden_imports(offending, _FORBIDDEN_IN_INTERFACES) == [
            "src.infrastructure.monitoring.component_probes",
            "src.composition_root",
        ]
        legal = _parse(
            "from fastapi import APIRouter\n"
            "from src.application.use_cases.get_health_dashboard import GetHealthDashboardUseCase\n"
        )
        assert _forbidden_imports(legal, _FORBIDDEN_IN_INTERFACES) == []
        # 前缀须按段匹配：src.interfaces_api 不是 src.interfaces 的子模块
        assert _forbidden_imports(_parse("import src.interfaces_api_x\n"), ("src.interfaces",)) == []

    def test_third_party_detector_catches_non_stdlib_imports(self) -> None:
        """第三方 import 检测器：sqlalchemy / pydantic / redis 命中；标准库与 src.domain 放行."""
        tree = _parse(
            "import uuid\n"
            "from dataclasses import dataclass\n"
            "from src.domain.value_objects.latency import LatencyWindow\n"
            "import sqlalchemy\n"
            "from pydantic import BaseModel\n"
        )
        assert sorted(_third_party_imports(tree)) == ["pydantic", "sqlalchemy"]
        assert _third_party_imports(_parse("from __future__ import annotations\nfrom datetime import UTC\n")) == []

    def test_substring_detector_scans_docstrings_and_comments(self) -> None:
        """全文子串检测器：docstring 与注释里的字样同样命中；大小写不敏感；合法文本放行."""
        offending = '"""仓储实现（SQLAlchemy）."""\n# from src.infrastructure 导入被禁止\nVALUE = 1\n'
        assert sorted(_forbidden_substrings(offending)) == sorted({"sqlalchemy", "from src.infrastructure"})
        assert _forbidden_substrings('"""纯标准库值对象。"""\nfrom dataclasses import dataclass\n') == []

    def test_auth_dependency_detector_accepts_three_spellings(self) -> None:
        """认证依赖检测器（7-2 复用）：位置默认值、仅关键字默认值、Annotated 注解三种写法放行；无依赖拒绝."""
        positional = _endpoint_functions(_parse("def handler(current_user=Depends(get_current_user)):\n    pass\n"))["handler"]
        keyword_only = _endpoint_functions(_parse("def handler(*, current_user=Depends(get_current_user)):\n    pass\n"))[
            "handler"
        ]
        annotated = _endpoint_functions(
            _parse("def handler(current_user: Annotated[TokenPayload, Depends(get_current_user)]):\n    pass\n")
        )["handler"]
        bare = _endpoint_functions(_parse("def handler(current_user=None):\n    pass\n"))["handler"]
        assert _has_auth_dependency(positional)
        assert _has_auth_dependency(keyword_only)
        assert _has_auth_dependency(annotated)
        assert not _has_auth_dependency(bare)

    def test_name_detector_catches_restore_port_in_every_spelling(self) -> None:
        """名字引用检测器：导入、属性访问、名字与端口名字符串都算引用；同模块的只读通道名字不被误判."""
        offending = _parse(
            "from src.application.ports.agent_checkpoint import AgentCheckpointPort, CheckpointWithEvaluation\n"
            'PORT = "agent_checkpoint"\n'
            "def f(checkpoint):\n"
            "    checkpoint.AgentCheckpointPort.restore(1)\n"
        )
        referenced = _referenced_names(offending)
        assert _RESTORE_PORT_NAMES <= referenced, sorted(_RESTORE_PORT_NAMES - referenced)
        assert {"CheckpointWithEvaluation"} <= referenced
        legal = _parse(
            "from src.application.ports.agent_checkpoint import CheckpointWithEvaluation, EVALUATION_SESSION_PREFIX\n"
            'SESSION = f"{EVALUATION_SESSION_PREFIX}{agent_id}"\n'
        )
        assert not (_referenced_names(legal) & _RESTORE_PORT_NAMES)

    def test_write_call_detector_matches_attribute_names_exactly(self) -> None:
        """写方法调用检测器：属性名精确匹配——set_attribute / build_dashboard / setdefault 等不命中."""
        offending = _parse(
            "async def run(repo, ledger, queue, bus):\n"
            "    repo.save(item)\n"
            "    await ledger.record(entry)\n"
            "    await queue.enqueue(event)\n"
            "    await bus.publish(event)\n"
            "    client.delete(key)\n"
            "    client.set(key, value)\n"
        )
        assert _called_names(offending) & _WRITE_METHOD_NAMES == {"save", "record", "enqueue", "publish", "delete", "set"}
        legal = _parse(
            "async def run(span, service, snapshot, merged, repo):\n"
            "    span.set_attribute(key, value)\n"
            "    await repo.list_all(limit=10)\n"
            "    snapshot = await service.build_dashboard()\n"
            "    merged.setdefault(hour, [0, 0])\n"
            "    counts = await repo.count_by_status()\n"
        )
        assert not (_called_names(legal) & _WRITE_METHOD_NAMES), sorted(_called_names(legal) & _WRITE_METHOD_NAMES)

    def test_event_detector_catches_publisher_imports_and_calls(self) -> None:
        """事件依赖检测器：EventPublisher 导入与 publish / subscribe 调用命中；定义同名函数与普通调用不命中."""
        by_name = _parse("from src.domain.ports.event_publisher import EventPublisher\n")
        by_module = _parse("import src.domain.ports.event_publisher as publisher\n")
        by_alias = _parse("from src.domain.ports import event_publisher as EventPublisher\n")
        assert _event_dependencies(by_name) == {"EventPublisher"}
        assert _event_dependencies(by_module) == set(), "模块别名不是对发布器类型的引用"
        assert _event_dependencies(by_alias) == {"EventPublisher"}
        assert _event_dependencies(_parse("async def go(bus):\n    await bus.subscribe(topic)\n")) == {"subscribe"}
        legal = _parse(
            "def publish(self, event):\n    return event\nasync def go(publisher):\n    await publisher.list_all()\n"
        )
        assert _event_dependencies(legal) == set()


# ===================================================================
# 5. 链路接线断言承载文件复核
# ===================================================================


class TestWiringAssertionsCarried:
    """链路接线断言清单逐项由归属测试承载（存在性与关键标识——防「已实现未接线」）.

    三层：①每个承载对的文件存在且含关键标识；②清单恰 13 行、行标识唯一、每行承载对非空；
    ③映射的行标识与故事接线清单表首列逐行一致（两向防漂移）。
    """

    @pytest.mark.parametrize(
        ("row", "relative", "marker"),
        _WIRING_CARRIERS,
        ids=[f"{row}::{Path(relative).name}::{marker}" for row, relative, marker in _WIRING_CARRIERS],
    )
    def test_wiring_assertion_is_carried_by_owning_test(self, row: str, relative: str, marker: str) -> None:
        """每条接线断言的承载文件存在且含关键标识."""
        path = ROOT / relative
        assert path.exists(), f"[{row}] 承载文件缺失: {relative}"
        assert marker in path.read_text(encoding="utf-8"), f"[{row}] {relative} 缺关键标识 {marker!r}"

    def test_wiring_checklist_shape(self) -> None:
        """清单恰 13 行、行标识唯一、每行至少一个承载对（删掉某行的全部承载对即红）."""
        rows = [row for row, _ in _WIRING_CHECKLIST]
        assert len(rows) == 13
        assert len(set(rows)) == 13, "清单行标识重复"
        empty = [row for row, carriers in _WIRING_CHECKLIST if not carriers]
        assert not empty, f"这些接线行没有任何承载对: {empty}"

    def test_wiring_checklist_matches_the_story_table(self) -> None:
        """映射的行标识与故事接线清单表首列逐行一致——故事加行须补映射、映射多行须回故事."""
        story_rows = _story_wiring_rows()
        assert story_rows, "故事接线清单表解析为空——表头之后的行形态可能变了"
        mapped_rows = [row for row, _ in _WIRING_CHECKLIST]
        assert mapped_rows == story_rows, (
            f"接线清单映射与故事表不一致: 仅映射={sorted(set(mapped_rows) - set(story_rows))} "
            f"仅故事表={sorted(set(story_rows) - set(mapped_rows))}"
        )
