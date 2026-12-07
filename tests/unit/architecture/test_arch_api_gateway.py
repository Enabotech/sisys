"""Story 7-3 — API 网关架构约束验证测试（SDD 规范验证——Task 11）.

验证面：
    1. 分层守护：接口层新增模块零 infrastructure / composition_root import（AST 白盒化——importlinter
       传导禁令的测试侧镜像）；domain 新增文件仅标准库与 domain 内部 import；注入检测只经
       ``InjectionDetectorPort``；``auth_enabled`` 的零消费现状不扩大。
    2. 认证入口单一：本 Story 新增模块零 ``JWTService`` 引用（与 Story 91-3 AC-7 同口径，作用域限定
       本 Story 新增模块）；``src/interfaces/api/`` 下零 websocket 路由（认证结果的请求级上下文以
       「每请求一个短生命周期任务」为前提）。
    3. 路由策略对账（对账域限定 ``/api/v1`` 下的操作）：透传面与 ``test_app.py`` 的豁免路径所辖操作相等；
       admin 门（端点函数体内的直接判定 + 模块级辅助函数 ``_require_admin`` 及其调用方）经运行时路由表
       换算成的操作集合与网关 ``admin`` 规则覆盖的操作集合双向相等。
    4. 请求体上限跨层对账（上传层 / 批量层缺省与 ``SINGLE_UPLOAD_THRESHOLD``、归档请求模型的
       ``evidence_blob`` 上限、512 MiB 防回潮上界）；幽灵端口清零守护；链路接线断言清单的承载文件复核。
    5. 新增模块间的循环依赖检测（模块级 import 的有向图深度优先判环——不引入新工具）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from src.domain.services.gateway_route_policy import (
    AccessLevel,
    BodyLimitTier,
    GatewayRouteTable,
    build_default_route_table,
)
from src.domain.value_objects.upload_limits import SINGLE_UPLOAD_THRESHOLD
from src.infrastructure.config.gateway import GatewayConfig
from tests.unit.architecture.test_arch_rest_api import _iter_imports

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
API_DIR = SRC / "interfaces" / "api"

_MIB = 1024 * 1024
# auth_enabled 的全部引用形态：属性名、名字、字符串字面量（getattr / 环境键）
_AUTH_ENABLED_SYMBOLS = frozenset({"auth_enabled", "METRICS_AUTH_ENABLED"})
_MATRIX_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})

# 本 Story 交付面的源码模块（相对路径 → 模块名）：新增 13 个 + 改动 3 个
# （`api_security_service.py` 改为 v2 单一入口、`api_security_result.py` 增 `rule` 字段并移除 `AuthValidationResult`、
#   `base_exceptions.py` 的共享脱敏正则补行首锚点与凭据类参数名集合）
_NEW_MODULES: dict[str, str] = {
    "src/domain/ports/rate_limiter.py": "src.domain.ports.rate_limiter",
    "src/domain/ports/injection_detector.py": "src.domain.ports.injection_detector",
    "src/domain/ports/api_security_service.py": "src.domain.ports.api_security_service",
    "src/domain/value_objects/api_security_result.py": "src.domain.value_objects.api_security_result",
    "src/domain/value_objects/gateway_request.py": "src.domain.value_objects.gateway_request",
    "src/domain/value_objects/gateway_decision.py": "src.domain.value_objects.gateway_decision",
    "src/domain/value_objects/rate_limit_policy.py": "src.domain.value_objects.rate_limit_policy",
    "src/domain/services/gateway_route_policy.py": "src.domain.services.gateway_route_policy",
    "src/domain/exceptions/gateway_exceptions.py": "src.domain.exceptions.gateway_exceptions",
    "src/domain/exceptions/base_exceptions.py": "src.domain.exceptions.base_exceptions",
    "src/infrastructure/config/gateway.py": "src.infrastructure.config.gateway",
    "src/infrastructure/security/api_security_service_impl.py": "src.infrastructure.security.api_security_service_impl",
    "src/infrastructure/security/token_bucket_rate_limiter.py": "src.infrastructure.security.token_bucket_rate_limiter",
    "src/infrastructure/security/injection_detector_impl.py": "src.infrastructure.security.injection_detector_impl",
    "src/interfaces/api/auth_context.py": "src.interfaces.api.auth_context",
    "src/interfaces/api/middleware/api_gateway.py": "src.interfaces.api.middleware.api_gateway",
}
_NEW_DOMAIN_MODULES = tuple(path for path in _NEW_MODULES if path.startswith("src/domain/"))
_GATEWAY_CHAIN_MODULES = (
    "src/interfaces/api/middleware/api_gateway.py",
    "src/interfaces/api/auth_context.py",
    "src/infrastructure/security/api_security_service_impl.py",
)
# 链路接线断言清单——归属各 Task 的承载文件与可断言标识（Task 11 复核其存在）
_WIRING_ASSERTION_FILES: tuple[tuple[str, str], ...] = (
    ("tests/unit/interfaces/api/middleware/test_api_gateway_middleware.py", "ApiGatewayMiddleware"),
    ("tests/unit/interfaces/api/test_auth_context.py", "publish_auth_result"),
    ("tests/unit/interfaces/api/test_auth_dependency.py", "reset_auth_context"),
    ("tests/unit/interfaces/api/test_exception_handlers.py", "build_domain_error_response"),
    ("tests/contracts/test_port_contract_api_gateway.py", "api_security_service"),
    ("tests/unit/infrastructure/config/test_gateway_config.py", "TestTestEnvironmentDefaults"),
    ("tests/unit/infrastructure/config/test_auth_config.py", "load_auth_config"),
    ("tests/unit/infrastructure/config/test_app_image_entrypoint.py", "SISYS_ENTRYPOINT_MODE"),
    ("tests/unit/infrastructure/config/test_k8s_config.py", "SISYS_ENTRYPOINT_MODE"),
    ("tests/unit/infrastructure/config/test_delivery_linux_installer.py", "rabbitmq:3.13-management"),
    ("tests/unit/infrastructure/config/test_delivery_linux_installer.py", "sisys-migrate"),
    ("tests/integration/test_integration_api_gateway.py", "publish_auth_result"),
)


def _tree(relative: str) -> ast.Module:
    """解析源码文件的 AST."""
    return ast.parse((ROOT / relative).read_text(encoding="utf-8"))


def _functions(tree: ast.AST) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """收集模块内全部函数定义（嵌套函数全收集）."""
    return {node.name: node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _calls_in(node: ast.AST) -> list[ast.Call]:
    """收集节点内的全部函数调用."""
    return [child for child in ast.walk(node) if isinstance(child, ast.Call)]


def _is_admin_role_check(call: ast.Call) -> bool:
    """判定调用是否为 has_any_role("admin") / has_role("admin") 形态."""
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr in ("has_any_role", "has_role")
        and bool(call.args)
        and isinstance(call.args[0], ast.Constant)
        and call.args[0].value == "admin"
    )


def _module_level_imports(tree: ast.Module) -> list[str]:
    """只收集模块级（顶层语句）的 import——函数体内的延迟 import 不构成模块加载期依赖."""
    modules: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def _api_operations(app: Any) -> set[tuple[str, str]]:
    """运行时路由表中 /api/v1 下的操作集合 (method, path)."""
    return {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and (route.path == "/api/v1" or route.path.startswith("/api/v1/"))
        for method in route.methods or ()
        if method in _MATRIX_METHODS
    }


class TestLayerConstraints:
    """分层守护：接口层新增模块零 infra 依赖、domain 新增文件仅标准库、注入检测只经新端口."""

    @pytest.mark.parametrize("relative", ["src/interfaces/api/middleware/api_gateway.py", "src/interfaces/api/auth_context.py"])
    def test_gateway_interface_modules_isolated_from_infrastructure(self, relative: str) -> None:
        """接口层新增模块零 src.infrastructure / composition_root import（importlinter 传导禁令白盒化）."""
        imports = _iter_imports(_tree(relative))
        offenders = [m for m in imports if m.startswith("src.infrastructure") or "composition_root" in m]
        assert not offenders, f"{relative} 违禁 import: {offenders}"

    @pytest.mark.parametrize("relative", _NEW_DOMAIN_MODULES)
    def test_new_domain_modules_import_stdlib_or_domain_only(self, relative: str) -> None:
        """domain 新增文件只 import 标准库与 domain 内部（零外部依赖）."""
        offenders = [
            module
            for module in _iter_imports(_tree(relative))
            if module.split(".")[0] not in sys.stdlib_module_names and not module.startswith("src.domain")
        ]
        assert not offenders, f"{relative} 的 import 越出标准库与 domain: {offenders}"

    @pytest.mark.parametrize("relative", _GATEWAY_CHAIN_MODULES)
    def test_gateway_chain_does_not_reference_legacy_intrusion_detection(self, relative: str) -> None:
        """网关链路新增模块零 intrusion_detection_service / IntrusionDetectionServicePort 引用."""
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "intrusion_detection_service" not in source, relative
        assert "IntrusionDetectionServicePort" not in source, relative

    def test_gateway_service_consumes_injection_detector_port(self) -> None:
        """注入检测只经 InjectionDetectorPort."""
        imports = _iter_imports(_tree("src/infrastructure/security/api_security_service_impl.py"))
        assert any(module.endswith("injection_detector") for module in imports)

    def test_auth_enabled_is_not_consumed_outside_metrics_config(self) -> None:
        """auth_enabled 属性在 src/ 内除 metrics 配置的定义与装配外零读取（METRICS_AUTH_ENABLED 零消费的现状不扩大）."""
        allowed = SRC / "infrastructure" / "config" / "metrics.py"
        readers: list[str] = []
        for path in sorted(SRC.rglob("*.py")):
            if path == allowed:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if any(
                (isinstance(node, ast.Attribute) and node.attr in _AUTH_ENABLED_SYMBOLS)
                or (isinstance(node, ast.Name) and node.id in _AUTH_ENABLED_SYMBOLS)
                or (isinstance(node, ast.Constant) and node.value in _AUTH_ENABLED_SYMBOLS)
                for node in ast.walk(tree)
            ):
                readers.append(str(path.relative_to(ROOT)))
        assert not readers, f"auth_enabled 出现在 metrics 配置之外: {readers}"


class TestAuthEntrySingleGuard:
    """认证入口单一：新增模块零 JWTService 引用；接口层零 websocket 路由."""

    @pytest.mark.parametrize("relative", tuple(_NEW_MODULES))
    def test_new_modules_do_not_reference_jwt_service(self, relative: str) -> None:
        """本 Story 新增模块零 JWTService / jwt_service 引用（与 Story 91-3 AC-7 同口径）."""
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "JWTService" not in source, relative
        assert "jwt_service" not in source, relative

    def test_no_websocket_routes_under_interfaces(self) -> None:
        """src/interfaces/api/ 下无 websocket 路由（@router.websocket / add_websocket_route / WebSocket 参数）."""
        offenders: list[str] = []
        for path in sorted(API_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("websocket", "add_websocket_route")
                ) or (isinstance(node, ast.Name) and node.id == "WebSocket"):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        assert not offenders, offenders


class TestRoutePolicyReconciliation:
    """路由策略对账：透传面与 admin 门在路由表、路由级实现与网关规则三处一致."""

    @pytest.fixture(scope="class")
    def operations(self) -> set[tuple[str, str]]:
        """运行时路由表中 /api/v1 下的操作集合."""
        from src.entrypoints.api_app import create_app

        return _api_operations(create_app())

    def test_pass_through_surface_equals_exempt_paths(self, operations: set[tuple[str, str]]) -> None:
        """网关判定为透传（PUBLIC——不要求认证，含豁免全部阶段的 health/metrics）的操作集合 == 豁免路径所辖操作."""
        from tests.unit.interfaces.api.test_app import _AUTH_EXEMPT_PATHS

        table = build_default_route_table()
        gateway_pass_through = {
            operation
            for operation in operations
            if (rule := table.resolve(*operation)).exempt or rule.access is AccessLevel.PUBLIC
        }
        route_level_exempt = {operation for operation in operations if operation[1] in _AUTH_EXEMPT_PATHS}
        assert gateway_pass_through == route_level_exempt, (
            f"透传面漂移——网关有而豁免清单缺: {sorted(gateway_pass_through - route_level_exempt)}；"
            f"豁免清单有而网关缺: {sorted(route_level_exempt - gateway_pass_through)}"
        )

    def test_admin_gate_operations_equal_admin_rules(self, operations: set[tuple[str, str]]) -> None:
        """admin 门（直接判定 + _require_admin 及其调用方）换算的操作集合与网关 admin 规则覆盖的操作集合双向相等."""
        from src.entrypoints.api_app import create_app

        gated_functions: set[str] = set()
        helper_names: set[str] = set()
        for path in sorted(API_DIR.glob("*.py")):
            functions = _functions(ast.parse(path.read_text(encoding="utf-8")))
            gated = {name for name, node in functions.items() if any(_is_admin_role_check(c) for c in _calls_in(node))}
            helpers = {name for name in gated if name.startswith("_")}
            callers = {
                name
                for name, node in functions.items()
                if any(isinstance(call.func, ast.Name) and call.func.id in helpers for call in _calls_in(node))
            }
            gated_functions |= (gated - helpers) | callers
            helper_names |= helpers
        assert helper_names, "应发现模块级 admin 辅助函数（如 _require_admin）"

        app = create_app()
        gated_operations = {
            (method, route.path)
            for route in app.routes
            if isinstance(route, APIRoute) and getattr(route.endpoint, "__name__", "") in gated_functions
            for method in route.methods or ()
            if method in _MATRIX_METHODS
        }
        table = build_default_route_table()
        rule_operations = {operation for operation in operations if table.resolve(*operation).required_role == "admin"}
        assert gated_operations == rule_operations, (
            f"admin 门漂移——路由级有而网关规则缺: {sorted(gated_operations - rule_operations)}；"
            f"网关规则有而路由级缺: {sorted(rule_operations - gated_operations)}"
        )

    def test_every_api_operation_has_a_rule(self, operations: set[tuple[str, str]]) -> None:
        """/api/v1 下每个操作都能被网关路由表判定（缺省规则兜底），且缺省规则恰一条."""
        table: GatewayRouteTable = build_default_route_table()
        assert all(table.resolve(*operation).rule_id for operation in operations)
        defaults = [rule for rule in table.rules if rule.paths == ("/",)]
        assert len(defaults) == 1


class TestBodyLimitCrossLayer:
    """请求体上限跨层对账：网关三层缺省与上传阈值、归档模型上限、容器内存上限一致."""

    def test_upload_layer_covers_single_upload_threshold_with_margin(self) -> None:
        """上传层缺省 ≥ SINGLE_UPLOAD_THRESHOLD + 1 MiB，且 ≥ 阈值 + metadata 上限的 UTF-8 最坏字节数 + 64 KiB 封装余量."""
        config = GatewayConfig()
        assert config.max_body_bytes_upload >= SINGLE_UPLOAD_THRESHOLD + 1 * _MIB
        metadata_worst_case = 4 * 65536
        assert config.max_body_bytes_upload >= SINGLE_UPLOAD_THRESHOLD + metadata_worst_case + 64 * 1024

    def test_batch_layer_is_ordered_and_capped(self) -> None:
        """批量层缺省不小于上传层，且不超过 512 MiB（与缺省值相等——防回潮守卫：批量端点把单个文件整体读入内存）."""
        config = GatewayConfig()
        assert config.max_body_bytes_batch >= config.max_body_bytes_upload
        assert config.max_body_bytes_batch <= 512 * _MIB
        assert config.max_body_bytes_batch == 512 * _MIB

    def test_archive_write_is_upload_layer_and_covers_evidence_blob(self) -> None:
        """归档写操作归入上传层，且该层缺省不小于 evidence_blob 的 max_length 加 1 MiB JSON 封装开销."""
        table = build_default_route_table()
        rule = table.resolve("POST", "/api/v1/archive/archive")
        assert rule.body_limit_tier is BodyLimitTier.UPLOAD
        archive_model = _tree("src/interfaces/api/strategic_archive.py")
        limits = [
            keyword.value.value
            for node in ast.walk(archive_model)
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "evidence_blob"
            for keyword in (node.value.keywords if isinstance(node.value, ast.Call) else [])
            if keyword.arg == "max_length" and isinstance(keyword.value, ast.Constant)
        ]
        assert limits, "归档请求模型应以 Field(max_length=…) 声明 evidence_blob 上限"
        max_length = limits[0]
        assert isinstance(max_length, int), "max_length 应为整数字面量"
        assert GatewayConfig().max_body_bytes_upload >= max_length + 1 * _MIB


class TestGhostPortsAndWiring:
    """幽灵端口清零守护与链路接线断言清单的承载文件复核."""

    def test_gateway_ports_resolve_to_implementations(self) -> None:
        """resolve() 三个端口成功：限流器与注入检测器为实现类实例，限流器持有 SINGLETON redis_adapter."""
        from src.domain.ports.resolver import get_resolver
        from src.infrastructure.security.injection_detector_impl import RegexInjectionDetector
        from src.infrastructure.security.token_bucket_rate_limiter import RedisTokenBucketRateLimiter

        resolver = get_resolver()
        service = resolver.resolve("api_security_service")
        limiter = resolver.resolve("rate_limiter")
        detector = resolver.resolve("injection_detector")
        assert callable(getattr(service, "evaluate", None))
        assert isinstance(limiter, RedisTokenBucketRateLimiter)
        assert isinstance(detector, RegexInjectionDetector)
        assert limiter._cache is resolver.resolve("redis_adapter")

    @pytest.mark.parametrize(("relative", "marker"), _WIRING_ASSERTION_FILES)
    def test_wiring_assertions_are_carried_by_owning_tests(self, relative: str, marker: str) -> None:
        """链路接线断言清单的每条断言由归属 Task 的测试文件承载（复核其存在与关键标识）."""
        path = ROOT / relative
        assert path.exists(), f"承载文件缺失: {relative}"
        assert marker in path.read_text(encoding="utf-8"), f"{relative} 缺关键标识 {marker!r}"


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


class TestNoCircularImports:
    """新增模块间的循环依赖检测：模块级 import 的有向图深度优先判环（不引入新工具）."""

    def test_new_modules_form_a_directed_acyclic_graph(self) -> None:
        """本 Story 交付面的 16 个模块之间无循环依赖（函数体内的延迟 import 不计入加载期依赖）."""
        modules = set(_NEW_MODULES.values())
        graph = {
            module: {m for m in _module_level_imports(_tree(relative)) if m in modules}
            for relative, module in _NEW_MODULES.items()
        }
        cycle = _find_cycle(graph)
        assert cycle is None, f"新增模块存在循环依赖: {' -> '.join(cycle or [])}"

    def test_cycle_detector_reports_a_cycle(self) -> None:
        """判环器判别力自检：含环的图必被报出，无环图与菱形结构不被误报."""
        assert _find_cycle({"a": {"b"}, "b": {"c"}, "c": {"a"}}) is not None
        assert _find_cycle({"a": {"b", "c"}, "b": {"d"}, "c": {"d"}, "d": set()}) is None
        assert _find_cycle({"a": {"a"}}) is not None
