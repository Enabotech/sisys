"""接口层 API 网关中间件（Story 7-3 — HTTP 适配与准入判定挂载）

R4：负责 HTTP 与领域值对象的转换、拒绝响应与响应头的格式化，不含策略与算法（策略在路由表与网关服务）。

请求适配段：
- 体量上限（请求行 ≤ 8 KiB、请求头 ≤ 100 个且合计 ≤ 16 KiB）在调用网关服务之前判定，对全部请求生效——
  保护的是限流之前的正则检测与下游，不保护 ASGI 服务器的解析内存
- Bearer 提取复用路由级的同一实现（Headers.get + get_authorization_scheme_param），网关与路由级看到的令牌串逐字节相同
- 可信代理解析：转发链取全部头值、逗号拼接切分、每项剥离首尾空白再解析，先对全部项解析再自右向左选取；
  信任判定基于跳地址本身（只做 IPv4 映射归一，不折叠 /64——折叠只在拼限流键时做），返回的客户端地址同样未折叠；
  整链不可信按 0.0.0.0 处理并按对端限频告警，不取直连对端（对端是代理地址，会让指标端点被此类请求读取）
- 检视目标：原始与解码形态（查询串按表单规则解码、至多两层），除 Authorization 与 Cookie 外全部请求头的值
- 请求体形态：只依据 Content-Length 与 Transfer-Encoding 头，不读取请求体
"""

from __future__ import annotations

import ipaddress
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, MutableMapping
from urllib.parse import unquote_plus

from fastapi.security.utils import get_authorization_scheme_param
from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from src.application.ports.exception_metrics_port import ExceptionMetricsPort
from src.domain.exceptions import (
    AuthenticationError,
    DomainError,
    EntityValidationError,
    GatewayMalformedRequestError,
    GatewayRateLimitedError,
    NotFoundError,
    ServiceUnavailableError,
)
from src.domain.ports.api_security_service import APISecurityServicePort, TokenAuthenticator
from src.domain.value_objects.gateway_decision import GatewayDecision
from src.domain.value_objects.gateway_request import GatewayRequest, normalize_client_address
from src.interfaces.api.auth_context import publish_auth_result, reset_auth_context
from src.interfaces.api.request_id import sanitize_request_id

logger = logging.getLogger(__name__)

Network = ipaddress.IPv4Network | ipaddress.IPv6Network

MAX_REQUEST_LINE_BYTES = 8 * 1024
MAX_HEADER_COUNT = 100
MAX_HEADERS_TOTAL_BYTES = 16 * 1024
_LOG_PATH_LIMIT = 512
_LOG_EVIDENCE_LIMIT = 200
_LOG_REQUEST_ID_LIMIT = 128
# X-Forwarded-For 的链长上限：正常部署只有几跳；超长链只会来自构造请求——体量上限（16 KiB）内仍可塞进约 4000 项，
# 解析它同步占用事件循环且发生在限流之前
MAX_FORWARDED_FOR_ENTRIES = 32
_INSPECTION_EXEMPT_HEADERS = frozenset({"authorization", "cookie"})
_FALLBACK_WARNING_INTERVAL_SECONDS = 60.0
_fallback_warning_at: dict[str, float] = {}
_DOCS_PATHS = frozenset({"/docs", "/redoc", "/openapi.json"})
_CSP = "default-src 'none'; frame-ancestors 'none'"
_HSTS = "max-age=31536000; includeSubDomains"
# 客户端地址无法解析（非 IP 对端、转发链整链不可信）时的回退取值：IPv4 未指定地址（0.0.0.0）。
# 只作客户端地址与限流键，不作监听地址。
_UNSPECIFIED_CLIENT_ADDRESS = ipaddress.IPv4Address(0)


def _stage_of(exc: Exception) -> str:
    """拒绝日志的阶段字段：取异常 context.stage，不带 stage 的出口按类型取固定值."""
    context = getattr(exc, "context", None) or {}
    stage = context.get("stage")
    if stage:
        return str(stage)
    if isinstance(exc, AuthenticationError):
        return "authentication"
    if isinstance(exc, GatewayRateLimitedError):
        return "rate_limit"
    if isinstance(exc, NotFoundError):
        return "docs_disabled"
    if isinstance(exc, ServiceUnavailableError) and context.get("component") == "rate_limiter_store":
        return "rate_limit_store"
    return "unexpected"


def _client_for_log(request: Request, gateway_request: GatewayRequest | None) -> str:
    """拒绝日志的客户端地址：网关请求已构建则取解析出的客户端地址（未折叠的规范地址——限流键的 /64 折叠
    由网关服务在拼键时另做），构建前即被拒则取直连对端."""
    if gateway_request is not None:
        return gateway_request.client_ip
    peer = request.scope.get("client")
    return str(peer[0]) if peer else str(_UNSPECIFIED_CLIENT_ADDRESS)


def _epoch_seconds(iso_timestamp: str) -> int:
    """ISO 8601 UTC 时间串 → UTC 纪元秒（X-RateLimit-Reset 的口径）."""
    if not iso_timestamp:
        return 0
    return int(datetime.fromisoformat(iso_timestamp).timestamp())


def _write_rate_headers(response: Response, *, limit: int, remaining: int, reset_at: str) -> None:
    """写入 X-RateLimit-* 三头（放行响应与 429 拒绝响应的唯一出口）."""
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Reset"] = str(_epoch_seconds(reset_at))


def format_rejection_log(
    *,
    request_id: str,
    code: str,
    method: str,
    path: str,
    client_ip: str,
    stage: str,
    rule: str = "",
    evidence: str = "",
) -> str:
    """格式化拒绝日志：六个基础字段 + 注入出口的命中特征与证据，不含令牌与 Cookie.

    取自请求的三个字段（请求 ID、路径、证据）截断后加引号输出——请求 ID 最长 128、路径 512、证据 200，
    引号内转义反斜杠、双引号与控制字符；客户端地址是规范 IP，只转义控制字符、不加引号。

    Args:
        request_id: 请求追踪标识
        code: 异常码
        method: HTTP 方法
        path: 请求路径
        client_ip: 解析后的客户端地址（网关请求尚未构建即被拒时为直连对端）
        stage: 拒绝阶段
        rule: 命中的注入特征级标识（仅注入出口携带）
        evidence: 命中的证据片段（仅注入出口携带；调用方已脱敏）

    Returns:
        单行日志文本
    """
    detail = f" rule={rule}" if rule else ""
    if evidence:
        detail += f" evidence={_quoted(evidence, _LOG_EVIDENCE_LIMIT)}"
    return (
        f"Gateway rejected request request_id={_quoted(request_id, _LOG_REQUEST_ID_LIMIT)} code={code} method={method} "
        f"path={_quoted(path, _LOG_PATH_LIMIT)} client={_escape(client_ip)} stage={stage}{detail}"
    )


_CONTROL_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _escape(value: str) -> str:
    """转义控制字符（防日志注入）；可打印字符（含中文）原样保留."""
    return "".join(ch if ch.isprintable() else _CONTROL_ESCAPES.get(ch, f"\\x{ord(ch):02x}") for ch in value)


def _quoted(value: str, limit: int) -> str:
    """外部取值的日志字段：截断 → 转义反斜杠、双引号与控制字符 → 加双引号.

    只转义控制字符不够——空格会被保留，含空格的请求 ID 或解码后含空格的路径能在单行里伪造出
    别的字段；加引号后字段边界不再有歧义。
    """
    escaped = value[:limit].replace("\\", "\\\\").replace('"', '\\"')
    return f'"{_escape(escaped)}"'


def _to_address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """地址字符串 → 地址对象：IPv4 映射地址归一为 IPv4，IPv6 保留完整地址（/64 折叠只在拼限流键时做）."""
    return ipaddress.ip_address(normalize_client_address(host))


def _is_trusted(address: ipaddress.IPv4Address | ipaddress.IPv6Address, trusted: tuple[Network, ...]) -> bool:
    """按可信代理列表逐项包含判断."""
    return any(address in network for network in trusted)


def _warn_fallback(peer: str) -> None:
    """整链不可信的回退告警，按直连对端限频（每对端每分钟至多一条）."""
    now = time.monotonic()
    last = _fallback_warning_at.get(peer)
    if last is not None and now - last < _FALLBACK_WARNING_INTERVAL_SECONDS:
        return
    _fallback_warning_at[peer] = now
    logger.warning("Gateway client address fell back to 0.0.0.0: forwarded chain untrusted (peer=%s)", peer)


def resolve_client_ip(peer_host: str | None, forwarded_for: list[str], trusted_proxies: tuple[Network, ...]) -> str:
    """解析客户端地址（AC-6）

    信任判定与返回的地址都基于跳地址本身：IPv4 映射地址归一为 IPv4，IPv6 不折叠 /64
    （折叠是限流键的口径，由网关服务在拼键时做）。转发链的非空项超过 MAX_FORWARDED_FOR_ENTRIES 时
    按整链不可信处理。

    Args:
        peer_host: 直连对端地址（scope["client"] 的首项；None 表示非 IP 对端）
        forwarded_for: X-Forwarded-For 的全部头值（Headers.getlist）
        trusted_proxies: 可信代理网段

    Returns:
        规范 IP 字符串（IPv6 为小写压缩形态）；整链不可信或非 IP 对端时为 0.0.0.0
    """
    fallback = str(_UNSPECIFIED_CLIENT_ADDRESS)
    if peer_host is None:
        return fallback
    try:
        peer = _to_address(peer_host)
    except EntityValidationError:
        return fallback
    if not _is_trusted(peer, trusted_proxies):
        return str(peer)

    joined = ",".join(forwarded_for)
    if joined.strip(" \t") == "":
        return str(peer)
    items = joined.split(",")
    # 链长上限：超长链只会来自构造请求——按整链不可信处理，不为它逐项解析
    if sum(1 for item in items if item.strip(" \t")) > MAX_FORWARDED_FOR_ENTRIES:
        _warn_fallback(str(peer))
        return fallback
    parsed: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for item in items:
        item = item.strip(" \t")
        if not item:
            _warn_fallback(str(peer))
            return fallback
        try:
            parsed.append(_to_address(item))
        except EntityValidationError:
            _warn_fallback(str(peer))
            return fallback
    for candidate in reversed(parsed):
        if not _is_trusted(candidate, trusted_proxies):
            return str(candidate)
    _warn_fallback(str(peer))
    return fallback


def extract_bearer_token(headers: Headers) -> str | None:
    """按路由级的同一实现提取 Bearer 令牌（无 Authorization 头为 None）."""
    authorization = headers.get("Authorization")
    if authorization is None:
        return None
    scheme, token = get_authorization_scheme_param(authorization)
    if scheme.lower() == "bearer":
        return token
    return ""


def check_request_size(scope: MutableMapping[str, Any]) -> None:
    """请求行与请求头的体量上限（模块常量，不设环境变量）."""
    raw_target = scope.get("raw_path") or b""
    query = scope.get("query_string") or b""
    request_line = (
        len(scope.get("method", "").encode())
        + len(raw_target)
        + len(query)
        + (1 if query else 0)
        + len(scope.get("http_version", "1.1"))
        + 4
    )
    headers = scope.get("headers") or []
    if request_line > MAX_REQUEST_LINE_BYTES:
        raise GatewayMalformedRequestError(stage="request_size")
    if len(headers) > MAX_HEADER_COUNT or sum(len(name) + len(value) for name, value in headers) > MAX_HEADERS_TOTAL_BYTES:
        raise GatewayMalformedRequestError(stage="request_size")


def parse_content_length(headers: Headers) -> tuple[int | None, bool]:
    """解析请求体声明形态：(声明长度, 是否按分块处理).

    带 Transfer-Encoding 头、或声明长度无法解析为非负整数时按分块处理（411 的判定依据）。
    """
    chunked = "transfer-encoding" in headers
    raw = headers.get("content-length")
    if raw is None:
        return None, chunked
    try:
        parsed = int(raw.strip())
    except ValueError:
        return None, True
    if parsed < 0:
        return None, True
    return parsed, chunked


def build_inspection_targets(scope: MutableMapping[str, Any]) -> tuple[str, ...]:
    """构造注入检视目标：原始与解码路径、查询串的三种形态、除 Authorization 与 Cookie 外全部请求头的值."""
    targets: list[str] = []
    raw_path = (scope.get("raw_path") or b"").decode("latin-1").split("?", 1)[0] or scope.get("path", "")
    targets.append(raw_path)
    targets.append(scope.get("path", ""))
    query = (scope.get("query_string") or b"").decode("latin-1")
    if query:
        targets.append(query)
        first = unquote_plus(query)
        targets.append(first)
        second = unquote_plus(first)
        if second != first:
            targets.append(second)
    for name, value in scope.get("headers") or []:
        if name.decode("latin-1").lower() in _INSPECTION_EXEMPT_HEADERS:
            continue
        targets.append(value.decode("latin-1"))
    return tuple(dict.fromkeys(targets))


def build_gateway_request(request: Request, trusted_proxies: tuple[Network, ...]) -> GatewayRequest:
    """把一次 HTTP 请求适配为网关准入判定的输入（体量上限在此判定）."""
    scope = request.scope
    check_request_size(scope)
    peer = scope.get("client")
    forwarded_for = request.headers.getlist("x-forwarded-for")
    raw_path = (scope.get("raw_path") or b"").decode("latin-1").split("?", 1)[0] or scope.get("path", "")
    content_length, chunked = parse_content_length(request.headers)
    return GatewayRequest(
        method=scope.get("method", ""),
        raw_path=raw_path,
        path=scope.get("path", ""),
        client_ip=resolve_client_ip(peer[0] if peer else None, forwarded_for, trusted_proxies),
        content_length=content_length,
        chunked=chunked,
        token=extract_bearer_token(request.headers),
        inspection_targets=build_inspection_targets(scope),
    )


class ApiGatewayMiddleware(BaseHTTPMiddleware):
    """API 网关中间件：请求适配 → 准入判定 → 认证结果发布 → 下游.

    Attributes:
        _get_service: 零参 getter——请求到来才解析网关服务
        _authenticate: 认证回调（共享认证依赖的闭包，函数体内惰性解析）
        _config: 网关配置（不透明对象——中间件只以属性访问 trusted_proxies 与 hsts_enabled）
        _render_error: 共享错误响应构造函数
        _get_metrics: 零参 getter——请求到来才解析指标端口；None 时不计数
    """

    def __init__(
        self,
        app: Any,
        *,
        get_service: Callable[[], APISecurityServicePort],
        authenticate: TokenAuthenticator,
        config: Any,
        render_error: Callable[..., JSONResponse],
        get_metrics: Callable[[], ExceptionMetricsPort] | None = None,
    ) -> None:
        """初始化网关中间件（依赖全部注入）."""
        super().__init__(app)
        self._get_service = get_service
        self._authenticate = authenticate
        self._config = config
        self._render_error = render_error
        self._get_metrics = get_metrics

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """适配请求、执行准入判定、发布认证结果后交给下游；拒绝经共享构造函数渲染

        try/except 只包裹请求适配与 evaluate()；call_next() 独立置于外侧的 try/finally——下游未捕获的
        异常由最外层 ServerErrorMiddleware 渲染，网关不捕获、只负责还原认证上下文。

        Args:
            request: 当前 HTTP 请求
            call_next: 下一个中间件或路由处理器

        Returns:
            下游响应（补响应头）或拒绝响应
        """
        request_id = sanitize_request_id(getattr(request.state, "request_id", None)) or "unknown"
        decision: GatewayDecision | None = None
        gateway_request: GatewayRequest | None = None
        try:
            try:
                gateway_request = build_gateway_request(request, tuple(self._config.trusted_proxies))
                decision = await self._get_service().evaluate(gateway_request, self._authenticate)
                if decision.principal is not None and gateway_request.token:
                    publish_auth_result(gateway_request.token, decision.principal)
            except Exception as exc:
                return self._reject(request, request_id, exc, gateway_request)
            response = await call_next(request)
        finally:
            reset_auth_context()
        self._decorate(request, response, decision)
        return response

    def _metrics(self) -> ExceptionMetricsPort | None:
        """解析指标端口（每请求至多一次；未提供时为 None）."""
        return self._get_metrics() if self._get_metrics is not None else None

    def _reject(self, request: Request, request_id: str, exc: Exception, gateway_request: GatewayRequest | None) -> Response:
        """渲染拒绝响应：领域异常经共享构造函数（计数一次），非领域异常为 500 兜底形态（自构并直接计数）.

        500 兜底体与路由级 ``DomainErrorResponse`` 同形（``code`` / ``message`` / ``context`` + ``request_id``），
        响应头补 ``X-Request-ID``（与响应体一致）；``request_id`` 已在 ``dispatch`` 经共享清洗。
        """
        stage = _stage_of(exc)
        if isinstance(exc, DomainError):
            response = self._render_error(exc, request_id, metrics=self._metrics())
        else:
            metrics = self._metrics()
            response = JSONResponse(
                status_code=500,
                content={
                    "error": {"code": "EXCEPTION_999", "message": "Internal server error", "context": {}},
                    "request_id": request_id,
                },
                headers={"X-Error-Code": "EXCEPTION_999", "X-Request-ID": request_id},
            )
            logger.exception("Gateway unexpected error (request_id=%s)", _quoted(request_id, _LOG_REQUEST_ID_LIMIT))
            if metrics is not None:
                metrics.record_exception(type(exc).__name__, None)
        logger.warning(
            format_rejection_log(
                request_id=request_id,
                code=str(getattr(exc, "code", "EXCEPTION_999") or "EXCEPTION_999"),
                method=request.method,
                path=request.scope.get("path", ""),
                client_ip=_client_for_log(request, gateway_request),
                stage=stage,
                rule=str(getattr(exc, "rule", "") or ""),
                evidence=str(getattr(exc, "evidence", "") or ""),
            )
        )
        if isinstance(exc, GatewayRateLimitedError):
            _write_rate_headers(response, limit=int(exc.context["limit"]), remaining=0, reset_at=str(exc.context["reset_at"]))
        self._decorate(request, response, None)
        return response

    def _decorate(self, request: Request, response: Response, decision: GatewayDecision | None) -> None:
        """追加安全响应头与 X-RateLimit-*（放行响应取 decision.rate；豁免路由不带）.

        三个安全头、CSP 与开启时的 HSTS 由网关强制下发（下游自设的较弱取值被覆写）；
        只有 Cache-Control 是「未自带时补」——文档三路径不叠加 CSP（不盖掉文档页面自带的策略）。
        """
        path = request.scope.get("path", "")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if path == "/api/v1" or path.startswith("/api/v1/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if path not in _DOCS_PATHS:
            response.headers["Content-Security-Policy"] = _CSP
        if self._config.hsts_enabled:
            response.headers["Strict-Transport-Security"] = _HSTS
        if decision is not None and decision.rate is not None:
            _write_rate_headers(
                response, limit=decision.rate.limit, remaining=decision.rate.remaining, reset_at=decision.rate.reset_at
            )
