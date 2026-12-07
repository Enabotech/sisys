"""gateway 子域异常（Story 7-3 开段——API 网关统一入口）。

开段依据：业务最大段 report (490, 499) 之后 5xx 段全空——网关拒绝是入口层的独立语义
（调用方的请求不被接受），与报告/规划等业务域分立，按「前段满/语义独立 → 开独立段」
十代开段先例开 gateway 段 (500, 509)。

六类异常（基类 ``BusinessException``——网关拒绝是「调用方的请求不被接受」，不是基础设施故障）：
- ``GatewayError``（EXCEPTION_500，400 语义）：网关拒绝的兜底父类（不直接抛出）
- ``GatewayRateLimitedError``（EXCEPTION_501，429 语义）：超出令牌桶配额——
  context 四键 {tier, limit, retry_after, reset_at}：``tier`` 取 ip / ip_upload / auth /
  user / user_upload；``reset_at`` 是桶回满时刻（ISO 8601 UTC，中间件换算
  ``X-RateLimit-Reset`` 的唯一来源——``retry_after`` 是到下一个令牌的秒数，不能代替）
- ``GatewayMalformedRequestError``（EXCEPTION_502，400 语义）：请求行或请求头体量超限
  （stage="request_size"）或路径不规范/超长（stage="path_validation"）
- ``GatewayInjectionDetectedError``（EXCEPTION_503，403 语义）：路径、查询串或请求头
  命中高置信注入特征——命中规则与证据片段只进结构化日志，不进响应
- ``GatewayPayloadTooLargeError``（EXCEPTION_504，413 语义）：声明的请求体长度超过路由
  层级上限——context {stage="body_size_limit", limit}
- ``GatewayLengthRequiredError``（EXCEPTION_505，411 语义，RFC 9110 §15.5.12）：分块传输
  的请求体（带 Transfer-Encoding）或声明长度无法解析为非负整数——长度只能在读取中得知，
  网关不读取请求体

网关异常不携带令牌、凭证或完整请求头；默认消息面向调用方。
"""

from src.domain.exceptions.business_exceptions import BusinessException

__all__ = [
    "GatewayError",
    "GatewayInjectionDetectedError",
    "GatewayLengthRequiredError",
    "GatewayMalformedRequestError",
    "GatewayPayloadTooLargeError",
    "GatewayRateLimitedError",
]


class GatewayError(BusinessException):
    """网关拒绝的兜底父类（EXCEPTION_500——400 语义；不直接抛出）."""

    code = "EXCEPTION_500"
    message = "Request rejected by gateway"


class GatewayRateLimitedError(GatewayError):
    """超出令牌桶配额（EXCEPTION_501——429 语义）.

    context 四键是 ``Retry-After`` 与 ``X-RateLimit-*`` 响应头的唯一来源。
    """

    code = "EXCEPTION_501"
    message = "Too many requests"

    def __init__(
        self,
        *,
        tier: str,
        limit: int,
        retry_after: int,
        reset_at: str,
        message: str | None = None,
        cause: Exception | None = None,
    ) -> None:
        """构造限流拒绝异常.

        Args:
            tier: 被拒的那一层或档（ip / ip_upload / auth / user / user_upload）.
            limit: 该层桶容量.
            retry_after: 到下一个令牌可用所需的秒数（下限 1）.
            reset_at: 桶回满时刻（ISO 8601 UTC）.
            message: 覆写消息（缺省回落类静态文案）.
            cause: 底层异常（可选）.
        """
        context = {"tier": tier, "limit": limit, "retry_after": retry_after, "reset_at": reset_at}
        super().__init__(message=message, cause=cause, context=context)


class GatewayMalformedRequestError(GatewayError):
    """请求不规范（EXCEPTION_502——400 语义）：请求行/请求头体量超限或路径不规范/超长."""

    code = "EXCEPTION_502"
    message = "Malformed request"

    def __init__(self, *, stage: str, message: str | None = None, cause: Exception | None = None) -> None:
        """构造请求不规范异常.

        Args:
            stage: 命中阶段——``request_size``（适配器层体量判定）或 ``path_validation``.
            message: 覆写消息（缺省回落类静态文案）.
            cause: 底层异常（可选）.
        """
        super().__init__(message=message, cause=cause, context={"stage": stage})


class GatewayInjectionDetectedError(GatewayError):
    """注入特征命中（EXCEPTION_503——403 语义）：命中特征与证据片段只进日志.

    Attributes:
        rule: 命中的特征级标识（如 sql/time_based）——只进结构化日志，不进 ``context``（响应体不含）
        evidence: 命中的证据片段（至多 200 字符，调用方已脱敏）——只进结构化日志，不进 ``context``
    """

    code = "EXCEPTION_503"
    message = "Request blocked by security policy"

    def __init__(
        self,
        *,
        message: str | None = None,
        cause: Exception | None = None,
        rule: str = "",
        evidence: str = "",
    ) -> None:
        """构造注入拦截异常（context 固定 stage=injection_detection）.

        Args:
            message: 覆写消息（缺省回落类静态文案）.
            cause: 底层异常（可选）.
            rule: 命中的特征级标识.
            evidence: 命中的证据片段（至多 200 字符）.
        """
        super().__init__(message=message, cause=cause, context={"stage": "injection_detection"})
        self.rule = rule
        self.evidence = evidence


class GatewayPayloadTooLargeError(GatewayError):
    """声明的请求体长度超过路由层级上限（EXCEPTION_504——413 语义）."""

    code = "EXCEPTION_504"
    message = "Request body too large"

    def __init__(self, *, limit: int, message: str | None = None, cause: Exception | None = None) -> None:
        """构造请求体过大异常.

        Args:
            limit: 路由层级的请求体上限（字节）.
            message: 覆写消息（缺省回落类静态文案）.
            cause: 底层异常（可选）.
        """
        super().__init__(message=message, cause=cause, context={"stage": "body_size_limit", "limit": limit})


class GatewayLengthRequiredError(GatewayError):
    """需要声明长度（EXCEPTION_505——411 语义）：分块传输或声明长度无法解析的请求体."""

    code = "EXCEPTION_505"
    message = "Length required"

    def __init__(self, *, limit: int, message: str | None = None, cause: Exception | None = None) -> None:
        """构造需要长度异常.

        Args:
            limit: 路由层级的请求体上限（字节）——与 504 同键，供客户端改发定长请求.
            message: 覆写消息（缺省回落类静态文案）.
            cause: 底层异常（可选）.
        """
        super().__init__(message=message, cause=cause, context={"stage": "body_size_limit", "limit": limit})
