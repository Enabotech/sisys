"""基础设施层 LiteLLM 客户端实现

使用 LiteLLM 统一调用接口访问多种 LLM API（OpenAI、Anthropic、OpenAI Responses 等），
实现 LLMClientPort 协议。

故障恢复策略：
- 指数退避重试：对 500/502/503/504 等可恢复服务端错误，最多重试 3 次
  （首次 1s → 2s → 4s，含 0.1x 随机抖动避免惊群）
- 熔断器保护：连续 5 次失败断开 30 秒，防止对已宕服务无效重试

架构参考: architecture.md §4.3 LLM 模型配置
异常规范: sisys-uni-exception-design.md — 使用统一异常层次结构
依赖: litellm, tenacity

用量捕获（Story 7-4）：generate 与 structured_generate 在响应解析成功后把真实 usage 交给
可选依赖 LLMUsageRecorder（metrics 计数器 + 逐次调用明细账本）；未注入时零行为变化。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import litellm
from litellm.exceptions import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)
from litellm.exceptions import (
    Timeout as LiteLLMTimeout,
)
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from src.domain.exceptions import (
    LLMAPIError,
    LLMConfigError,
    LLMResponseError,
    ServiceUnavailableError,
    TimeoutError,
)
from src.domain.ports.llm_client import LLMClientPort, LLMConfig, LLMResponse
from src.infrastructure.config.udmr import CloudModelConfig
from src.infrastructure.external_services.embedding.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpenError,
)
from src.infrastructure.monitoring.llm_usage_recorder import LLMUsageRecorder

logger = logging.getLogger(__name__)

# 可恢复的服务端 HTTP 状态码：这些错误可能因瞬时故障自行恢复
_RETRYABLE_STATUS_CODES = {500, 502, 503, 504}

# 非重试的客户端错误
_NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 429}

# 用量入账的等待上限（秒）：LLM 主链内联等待账本写入——PG 池耗尽时每次返回最长多等 pool_timeout；
# 进程内的 metrics 转发在前（同步零 IO），1 秒预算实际归账本（Story 7-4 DC-20）
USAGE_LEDGER_TIMEOUT_SECONDS: float = 1.0


def _is_retryable_llm_error(exception: BaseException) -> bool:
    """判断异常是否可重试

    规则：
    - LiteLLMTimeout → 可重试（网络抖动）
    - APIConnectionError → 可重试（临时连接故障）
    - InternalServerError → 可重试（服务端错误 500/502/503/504）
    - 其他 litellm 异常 → 不可重试（客户端错误直接抛出）
    """
    if isinstance(exception, (LiteLLMTimeout, APIConnectionError)):
        return True
    if isinstance(exception, InternalServerError):
        return True
    return False


def _strip_markdown_fence(content: str) -> str:
    """剥离 LLM 输出外的 markdown 代码围栏（```json ... ```）。

    用于 structured_generate 多策略解析：策略 1 失败时尝试此函数。
    比直接的 startswith/endswith 处理更鲁棒（支持 ```json\\n ... \\n``` 嵌套）。

    Args:
        content: LLM 原始返回内容

    Returns:
        剥离围栏后的字符串（如无围栏则原样返回）
    """
    content = content.strip()
    if not content.startswith("```"):
        return content
    # 跳过第一行（```json 或 ```）
    first_newline = content.find("\n")
    if first_newline == -1:
        return content
    body = content[first_newline + 1 :]
    # 剥离结尾的 ```
    if body.rstrip().endswith("```"):
        # 找到最后一个 ``` 的位置
        last_idx = body.rfind("```")
        body = body[:last_idx].rstrip()
    return body


def _extract_first_json_object(content: str | None) -> str | None:
    """从文本中提取第一个完整的 JSON 对象或数组。

    修复根因：LLM 经常在 JSON 之后追加解释文本（如 "以上是抽取结果..."），
    导致 json.loads() 抛 JSONDecodeError: Extra data。

    实现：花括号/方括号配对计数 + 字符串边界感知（避免字符串内的括号干扰）。
    O(n) 单次扫描。

    Args:
        content: LLM 原始/部分剥离后的内容

    Returns:
        第一个完整 JSON 对象/数组字符串；找不到返回 None
    """
    if not content:
        return None
    # 定位首个 JSON 起始字符（跳过前导非 JSON 文本）
    start_idx = -1
    open_ch = ""
    close_ch = ""
    for i, ch in enumerate(content):
        if ch == "{":
            start_idx = i
            open_ch = "{"
            close_ch = "}"
            break
        if ch == "[":
            start_idx = i
            open_ch = "["
            close_ch = "]"
            break
    if start_idx == -1:
        return None

    # 花括号配对计数 + 字符串边界感知
    depth = 0
    in_string = False
    escape_next = False
    for end_idx in range(start_idx, len(content)):
        c = content[end_idx]
        if escape_next:
            escape_next = False
            continue
        # 处理 JSON 字符串内的转义
        if c == "\\" and in_string:
            escape_next = True
            continue
        if c == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return content[start_idx : end_idx + 1]
    return None


class LitellmLLMClient(LLMClientPort):
    """LiteLLM LLM 客户端

    使用 LiteLLM 统一调用多种 LLM API，实现 LLMClientPort 协议。
    调用方直接 await 无需 asyncio.to_thread 包装。

    内置容错机制：
    - 指数退避重试（最多 3 次，针对 500/502/503/504/超时/网络故障）
    - 熔断器（5 次连续失败断开 30 秒）

    异常策略：
    - 超时 → TimeoutError (EXCEPTION_302)
    - 网络故障 → ServiceUnavailableError (EXCEPTION_303)
    - 熔断器断开 → ServiceUnavailableError (EXCEPTION_303)
    - 认证/限流/请求错误 → LLMAPIError (EXCEPTION_330)
    - 服务端错误 → LLMAPIError (EXCEPTION_330)
    - 响应格式/结构异常 → LLMResponseError (EXCEPTION_331)
    - 配置错误 → LLMConfigError (EXCEPTION_332)
    """

    def __init__(
        self,
        config: LLMConfig | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        retry_max_attempts: int = 3,
        retry_min_wait: float = 1.0,
        retry_max_wait: float = 4.0,
        *,
        usage_recorder: LLMUsageRecorder | None = None,
    ) -> None:
        """初始化 LiteLLM 客户端

        Args:
            config: 默认 LLM 调用配置
            circuit_breaker: 熔断器实例，默认使用故障阈值 5、恢复超时 30 秒
            retry_max_attempts: 最大重试次数（含首次，默认 3）
            retry_min_wait: 最小重试等待秒数（默认 1.0）
            retry_max_wait: 最大重试等待秒数（默认 4.0）
            usage_recorder: 用量记录器（可选，keyword-only——未注入时不捕获用量）
        """
        self._config = config or LLMConfig.from_env()
        self._closed = False
        self._usage_recorder = usage_recorder
        self._circuit_breaker = circuit_breaker or CircuitBreaker(
            failure_threshold=5,
            recovery_timeout=30.0,
            half_open_max_calls=1,
            name="llm-api",
        )
        self._retry_max_attempts = retry_max_attempts
        self._retry_min_wait = retry_min_wait
        self._retry_max_wait = retry_max_wait

    @property
    def config(self) -> LLMConfig:
        """默认配置"""
        return self._config

    def _check_closed(self) -> None:
        """检查客户端是否已关闭

        Raises:
            ServiceUnavailableError: 客户端已关闭时
        """
        if self._closed:
            raise ServiceUnavailableError("LLM 客户端已关闭，无法执行生成操作")

    def _validate_config(self, config: LLMConfig) -> None:
        """调用前配置校验：云端模型缺少 api_key 时抛出 LLMConfigError

        设计契约（异常映射表）：API Key 缺失 → LLMConfigError (EXCEPTION_332)。
        在发起网络请求前做确定性校验，而非依赖 litellm 异常字符串匹配，
        确保配置错误的分类稳定且不泄露敏感信息。

        Args:
            config: LLM 调用配置

        Raises:
            LLMConfigError: 非本地端点的模型缺少 api_key 时
        """
        if config.api_key:
            return  # 已配置密钥，无需校验

        # 未配置 api_key：判断是否为本地端点（本地模型如 Ollama 无需密钥）
        endpoint = (config.endpoint or "").lower()
        is_local_endpoint = (
            endpoint.startswith("http://localhost")
            or endpoint.startswith("https://localhost")
            or endpoint.startswith("http://127.0.0.1")
            or endpoint.startswith("https://127.0.0.1")
            or endpoint.startswith("http://0.0.0.0")
            or endpoint.startswith("https://0.0.0.0")
        )
        if not is_local_endpoint:
            raise LLMConfigError(
                "LLM API Key 未配置，云端模型调用需要提供 api_key",
                config_key="api_key",
            )

    def _merge_config(self, config: LLMConfig | None) -> LLMConfig:
        """调用 config 与默认配置合并（调优型回落连接基底+完整型直用）.

        domain/application 调用方（compressor/agent_workflow/blm_planning 等 5 服务
        9 处）仅传调优参数的裸 LLMConfig（domain 层无 env 访问——连接字段属 infra
        职责）；修复前的 ``config or self._config`` 整体替换语义会丢
        api_key/endpoint 触发 332（UDMR-only 环境必现）。

        合并语义（api_key 为连接凭据判别字段）：
        - config.api_key 非空 → 完整连接配置（structured_generate 的 anthropic
          通道切换先例——连接字段全取调用值，调优字段同步取调用值）；
        - config.api_key 空 → 调优型（连接四字段取默认配置基底，调优三字段
          temperature/max_tokens/timeout 取调用 config）。

        Args:
            config: 调用方传入配置（None 则直接用默认配置）

        Returns:
            合并后的调用配置。
        """
        if config is None or config.api_key:
            return config or self._config
        base = self._config
        return LLMConfig(
            api_type=base.api_type,
            model=base.model,
            endpoint=base.endpoint,
            api_key=base.api_key,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
            timeout=config.timeout,
        )

    def _build_acompletion_kwargs(
        self,
        prompt: str,
        config: LLMConfig | None = None,
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        """构建 litellm.acompletion() 调用参数

        Args:
            prompt: 输入提示
            config: LLM 调用配置
            system_prompt: 系统提示（可选，作为 system role 输入）

        Returns:
            litellm.acompletion() 关键字参数字典
        """
        cfg = self._merge_config(config)
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "temperature": cfg.temperature,
        }

        if cfg.endpoint:
            kwargs["base_url"] = cfg.endpoint
        if cfg.api_key:
            kwargs["api_key"] = cfg.api_key
        if cfg.max_tokens is not None:
            kwargs["max_tokens"] = cfg.max_tokens
        if cfg.timeout:
            kwargs["timeout"] = cfg.timeout

        # 根据 api_type 设置 litellm 的自定义 API 类型
        # openai/anthropic 也需要显式指定 custom_llm_provider，
        # 否则 litellm 无法从 model 名称推断 provider（如 "glm-5.2"）
        custom_llm = cfg.api_type
        if custom_llm:
            kwargs["custom_llm_provider"] = custom_llm

        return kwargs

    def _build_llm_config_from_cloud_model(self, cloud_cfg: CloudModelConfig) -> LLMConfig:
        """从 CloudModelConfig 构建 LLMConfig

        遵循 infrastructure 层提取原始值 → 调用 domain 层构造器的模式。
        与 build_cost_calculator() 模式一致。

        Args:
            cloud_cfg: UDMR 云端模型配置

        Returns:
            LLMConfig 实例（领域层值对象）
        """
        return LLMConfig(
            api_type=cloud_cfg.api_type,
            model=cloud_cfg.model,
            endpoint=cloud_cfg.endpoint,
            api_key=cloud_cfg.api_key,
            temperature=cloud_cfg.temperature,
            max_tokens=cloud_cfg.max_tokens,
            timeout=self._config.timeout,
        )

    def _map_llm_error(self, exception: Exception, config: LLMConfig) -> Exception:
        """将 litellm 原始异常映射为领域异常

        Args:
            exception: litellm 原始异常
            config: 当前调用配置

        Returns:
            映射后的领域异常

        Note:
            异常消息中不嵌入 str(exception) 以避免敏感信息泄露（如 API Key）。
            使用 exception.__class__.__name__ 作为结构化标识。
        """
        exc_type = type(exception).__name__

        if isinstance(exception, LiteLLMTimeout):
            return TimeoutError(
                message=f"LLM 请求超时 ({exc_type})",
                cause=exception,
            )

        if isinstance(exception, APIConnectionError):
            return ServiceUnavailableError(
                message=f"LLM API 连接失败 ({exc_type})",
                cause=exception,
            )

        if isinstance(exception, AuthenticationError):
            return LLMAPIError(
                message="LLM API 认证失败",
                cause=exception,
                model=config.model,
                endpoint=config.endpoint or "",
                status_code=401,
            )

        if isinstance(exception, RateLimitError):
            return LLMAPIError(
                message="LLM API 请求限流",
                cause=exception,
                model=config.model,
                endpoint=config.endpoint or "",
                status_code=429,
            )

        if isinstance(exception, BadRequestError):
            return LLMAPIError(
                message=f"LLM API 请求错误 ({exc_type})",
                cause=exception,
                model=config.model,
                endpoint=config.endpoint or "",
                status_code=400,
            )

        if isinstance(exception, InternalServerError):
            return LLMAPIError(
                message=f"LLM API 服务端错误 ({exc_type})",
                cause=exception,
                model=config.model,
                endpoint=config.endpoint or "",
                status_code=500,
            )

        if isinstance(exception, APIError):
            return LLMAPIError(
                message=f"LLM API 错误 ({exc_type})",
                cause=exception,
                model=config.model,
                endpoint=config.endpoint or "",
            )

        # 配置错误（如 API Key 缺失）
        # 使用异常类名而非 str(exception) 避免敏感信息泄露
        if "api_key" in str(exception).lower() or "auth" in str(exception).lower():
            return LLMConfigError(
                message=f"LLM 配置错误 ({exc_type})",
                cause=exception,
                config_key="api_key",
            )

        # 兜底：未知异常
        return LLMAPIError(
            message=f"LLM 调用未知错误 ({exc_type})",
            cause=exception,
            model=config.model,
        )

    def _extract_structured_tool_arguments(self, response: Any) -> str | None:
        """提取结构化输出通道的 tool_use arguments（Story 5-3 补）。

        anthropic tools 通道（tool_choice 强制）下，模型经 tool_use 返回
        Schema JSON——litellm 将其转为 openai 形态的 message.tool_calls，
        arguments 即 Schema JSON 字符串。无 tool_calls（非 anthropic 通道或
        模型偶发文本直出）返回 None（调用方回退 content 文本解析）。

        Args:
            response: LiteLLM acompletion() 返回值

        Returns:
            tool_calls[0].function.arguments 字符串；无有效 tool_calls 时 None
        """
        try:
            message = response.choices[0].message
            tool_calls = getattr(message, "tool_calls", None)
            if tool_calls:
                arguments = tool_calls[0].function.arguments
                if isinstance(arguments, str) and arguments.strip():
                    return arguments
        except (AttributeError, IndexError, TypeError):
            return None
        return None

    async def _record_usage(self, llm_response: LLMResponse, config: LLMConfig, *, call_kind: str, started: float) -> None:
        """把本次调用的真实用量交给记录器（捕获点唯一——记录器自身不吞异常）.

        整个记录器调用（metrics 转发在内）以 asyncio.wait_for 设等待上限；超时与任何异常同等处理：
        记一条 WARNING，不影响 LLM 调用的返回值与异常。只捕获 Exception——外层任务的取消
        （CancelledError）原样穿透。

        Args:
            llm_response: 解析后的响应（usage 为空时不调用）
            config: 合并后的生效配置
            call_kind: 调用类型（由所在路径给出）
            started: 重试块的计时起点（time.perf_counter 口径）
        """
        if self._usage_recorder is None or not llm_response.usage:
            return
        try:
            await asyncio.wait_for(
                self._usage_recorder.record(
                    llm_response, config, call_kind=call_kind, duration_seconds=time.perf_counter() - started
                ),
                timeout=USAGE_LEDGER_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.warning("LLM 用量入账失败（不影响 LLM 调用结果）: %s: %s", type(error).__name__, error)

    def _parse_llm_response(self, response: Any, config: LLMConfig) -> LLMResponse:
        """解析 LiteLLM 响应为 LLMResponse

        Args:
            response: LiteLLM acompletion() 返回值
            config: 当前调用配置

        Returns:
            LLMResponse 实例

        Raises:
            LLMResponseError: 响应结构异常时
        """
        try:
            if not hasattr(response, "choices") or not response.choices:
                raise LLMResponseError(
                    "LLM 响应缺少 choices 字段",
                    model=config.model,
                    response_summary=str(response)[:200],
                )

            choice = response.choices[0]
            if not hasattr(choice, "message") or not hasattr(choice.message, "content"):
                raise LLMResponseError(
                    "LLM 响应缺少 message.content 字段",
                    model=config.model,
                    response_summary=str(response)[:200],
                )

            content = choice.message.content or ""
            finish_reason = getattr(choice, "finish_reason", None)
            if finish_reason and finish_reason not in ("stop", "length", "content_filter", "tool_calls"):
                logger.warning("LLM 响应异常 finish_reason: %s", finish_reason)

            # 提取 usage 信息
            usage = None
            if hasattr(response, "usage") and response.usage:
                usage = {
                    "prompt_tokens": getattr(response.usage, "prompt_tokens", None),
                    "completion_tokens": getattr(response.usage, "completion_tokens", None),
                    "total_tokens": getattr(response.usage, "total_tokens", None),
                }
                # 过滤 None 值
                usage = {k: v for k, v in usage.items() if v is not None}

            model_used = getattr(response, "model", None) or config.model

            return LLMResponse(
                content=content,
                finish_reason=finish_reason,
                usage=usage or None,
                model=model_used,
            )
        except (AttributeError, IndexError, KeyError) as e:
            raise LLMResponseError(
                f"LLM 响应解析失败: {e}",
                cause=e,
                model=config.model,
                response_summary=str(response)[:200],
            )

    async def generate(
        self,
        prompt: str,
        config: LLMConfig | None = None,
        system_prompt: str | None = None,
    ) -> LLMResponse:
        """标准 LLM 文本生成

        Args:
            prompt: 输入提示文本
            config: LLM 调用配置（可选，使用默认配置）

        Returns:
            LLMResponse 包含生成的文本内容

        Raises:
            LLMAPIError: LLM API 返回错误
            LLMResponseError: 响应解析错误
            LLMConfigError: 配置错误
            ServiceUnavailableError: 熔断器断开或客户端已关闭
            TimeoutError: 请求超时
        """
        self._check_closed()
        cfg = self._merge_config(config)
        self._validate_config(cfg)

        # 第 1 步：检查熔断器状态（快速失败，不发起网络请求）
        try:
            self._circuit_breaker.before_call()
        except CircuitBreakerOpenError as e:
            raise ServiceUnavailableError(
                f"LLM 熔断器已断开: {e}",
                cause=e,
            ) from e

        # 第 2 步：构建 litellm 调用参数
        kwargs = self._build_acompletion_kwargs(prompt, cfg, system_prompt=system_prompt)

        # 第 3 步：指数退避重试（计时围绕整个重试块——含重试与退避的端到端耗时）
        started = time.perf_counter()
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._retry_max_attempts),
                wait=wait_exponential(
                    multiplier=1,
                    min=self._retry_min_wait,
                    max=self._retry_max_wait,
                ),
                retry=retry_if_exception(_is_retryable_llm_error),
                before_sleep=before_sleep_log(logger, logging.WARNING),
                reraise=True,
            ):
                with attempt:
                    response = await litellm.acompletion(**kwargs)
        except Exception as e:
            self._circuit_breaker.on_failure()
            mapped = self._map_llm_error(e, cfg)
            raise mapped from e

        # 第 4 步：解析响应（如失败，通知熔断器并抛出领域异常）
        try:
            llm_response = self._parse_llm_response(response, cfg)
        except LLMResponseError:
            self._circuit_breaker.on_failure()
            raise
        except Exception as e:
            self._circuit_breaker.on_failure()
            raise LLMResponseError(
                f"LLM 响应解析失败 ({type(e).__name__})",
                cause=e,
                model=cfg.model,
                response_summary=str(response)[:200],
            ) from e

        # 成功 → 先通知熔断器（API 调用已成功；入账等待期间被取消时不得漏记成功）
        self._circuit_breaker.on_success()

        # 用量捕获：解析成功后入账（入账失败不影响返回值）
        await self._record_usage(llm_response, cfg, call_kind="generate", started=started)
        return llm_response

    async def structured_generate(
        self,
        prompt: str,
        response_schema: type,
        config: LLMConfig | None = None,
        system_prompt: str | None = None,
    ) -> Any:
        """结构化输出生成

        使用 LiteLLM 的 response_format 参数实现结构化输出。
        调用方需确保 response_schema 是 Pydantic BaseModel 子类。

        Args:
            prompt: 输入提示文本
            response_schema: 目标 Schema 类（Pydantic BaseModel 子类）
            config: LLM 调用配置（可选，使用默认配置）

        Returns:
            response_schema 类型的实例（已验证）

        Raises:
            LLMAPIError: LLM API 返回错误
            LLMResponseError: 响应解析错误（含 Schema 验证失败）
            LLMConfigError: 配置错误
            ServiceUnavailableError: 熔断器断开或客户端已关闭
            TimeoutError: 请求超时
        """
        self._check_closed()
        cfg = self._merge_config(config)
        self._validate_config(cfg)

        # 第 1 步：检查熔断器状态
        try:
            self._circuit_breaker.before_call()
        except CircuitBreakerOpenError as e:
            raise ServiceUnavailableError(
                f"LLM 熔断器已断开: {e}",
                cause=e,
            ) from e

        # 第 2 步：构建 litellm 调用参数（含 response_format）
        kwargs = self._build_acompletion_kwargs(prompt, cfg, system_prompt=system_prompt)
        # 将 Pydantic Schema 转换为 JSON Schema dict（litellm 原生支持）
        # 领域层不依赖 pydantic，此处仅在基础设施层访问 model_json_schema()
        # 结构化输出通道按 api_type 分派（Story 5-3 补——anthropic 通道绕过
        # litellm response_format 转换缺陷）：openai 协议 response_format
        # 原生直传（json_schema）；anthropic 协议改用标准 tools 传法 +
        # tool_choice 强制（litellm 1.83 对 anthropic 的 response_format=
        # json_schema 转换生成病态请求——嵌套 Schema 实测触发 GLM-5.3 端点
        # 服务端 500 StackOverflowError；**注意**：tools 传法仅解决传输层
        # 可靠性——GLM-5.3 anthropic 端点对「嵌套 Schema」本身的服务端栈
        # 溢出仍在（扁平 Schema 正常，见集成场景④豁免注记）——嵌套结构化
        # 输出在 anthropic 端点需等服务端修复或切 openai 兼容端点）
        schema_name = getattr(response_schema, "__name__", "response")
        if hasattr(response_schema, "model_json_schema"):
            schema_dict: dict[str, Any] = response_schema.model_json_schema()
        else:
            schema_dict = {"type": "object"}

        if cfg.api_type == "anthropic":
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": schema_name,
                        "description": f"按 {schema_name} JSON Schema 结构输出结果",
                        "parameters": schema_dict,
                    },
                }
            ]
            kwargs["tool_choice"] = {"type": "function", "function": {"name": schema_name}}
        elif hasattr(response_schema, "model_json_schema"):
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": schema_dict,
                },
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        # 第 3 步：指数退避重试（计时围绕整个重试块——含重试与退避的端到端耗时）
        started = time.perf_counter()
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._retry_max_attempts),
                wait=wait_exponential(
                    multiplier=1,
                    min=self._retry_min_wait,
                    max=self._retry_max_wait,
                ),
                retry=retry_if_exception(_is_retryable_llm_error),
                before_sleep=before_sleep_log(logger, logging.WARNING),
                reraise=True,
            ):
                with attempt:
                    response = await litellm.acompletion(**kwargs)
        except Exception as e:
            self._circuit_breaker.on_failure()
            mapped = self._map_llm_error(e, cfg)
            raise mapped from e

        # 第 4 步：解析响应（如失败，通知熔断器并抛出领域异常）
        try:
            llm_response = self._parse_llm_response(response, cfg)
        except LLMResponseError:
            self._circuit_breaker.on_failure()
            raise
        except Exception as e:
            self._circuit_breaker.on_failure()
            raise LLMResponseError(
                f"LLM 响应解析失败 ({type(e).__name__})",
                cause=e,
                model=cfg.model,
                response_summary=str(response)[:200],
            ) from e

        # anthropic tools 通道：tool_use 响应（litellm 转 openai 形态的
        # message.tool_calls）优先作为结构化解析源——content 为空或为思考
        # 文本时 tool_calls[0].function.arguments 承载 Schema JSON；
        # 无 tool_calls（模型偶发文本直出）回退 content 文本解析
        tool_json = self._extract_structured_tool_arguments(response)
        if tool_json is not None:
            llm_response = LLMResponse(
                content=tool_json,
                finish_reason=llm_response.finish_reason,
                usage=llm_response.usage,
                model=llm_response.model,
            )

        # API 响应解析成功 → 先通知熔断器（与 generate() 路径一致）
        # Schema 转换失败是独立的业务逻辑错误，不应回滚 API 调用的成功记录；
        # 入账等待期间被取消时也不得漏记成功
        self._circuit_breaker.on_success()

        # 用量捕获：tool_json 重建之后、Schema 转换之前——用量已实际发生，入账不依赖 Schema 校验结果
        await self._record_usage(llm_response, cfg, call_kind="structured_generate", started=started)

        # 第 5 步：尝试将解析结果转换为 Schema 对象（校验失败 fail-fast——多策略级联
        # 解析后仍失败即抛 LLMResponseError，本路径无重试；tenacity 重试仅包裹第 2 步 acompletion）
        try:
            import json

            raw_content = llm_response.content or ""
            content = raw_content
            parsed: Any = None
            last_error: Exception | None = None

            # 多策略级联解析（修复 JSONDecodeError: Extra data 根因）
            # 策略 1：剥离 markdown 围栏后直接解析（覆盖 90%+ 场景）
            if content:
                content = content.strip()
                if content.startswith("```"):
                    # 移除开头的 ```json / ``` 等围栏标记
                    first_newline = content.find("\n")
                    if first_newline != -1:
                        content = content[first_newline + 1 :]
                    # 移除结尾的 ```
                    if content.endswith("```"):
                        content = content[:-3].rstrip()
                # 移除 JSON 中的单行注释（部分 LLM 会在 JSON 后追加注释说明）
                # 使用正则一次性移除所有 // 注释（O(n) 而非 O(n²) 循环）
                content = re.sub(r'(?<!:)//[^"\n]*', "", content)

            # 策略 1：直接解析（首选，覆盖 90%+ 场景）
            try:
                parsed = json.loads(content) if content else {}
            except json.JSONDecodeError as e:
                last_error = e
                # 策略 2：剥离 markdown 围栏后再次尝试（如果策略 1 未剥离干净）
                stripped = _strip_markdown_fence(raw_content)
                if stripped != content:
                    try:
                        parsed = json.loads(stripped)
                        content = stripped
                    except json.JSONDecodeError:
                        pass
                # 策略 3：提取首个完整 JSON 对象（修复 "JSON + 额外文本" 场景根因）
                if parsed is None:
                    first_json = _extract_first_json_object(content)
                    if first_json:
                        try:
                            parsed = json.loads(first_json)
                        except json.JSONDecodeError as e:
                            last_error = e

            if parsed is None:
                # 全部策略失败，抛出业务异常（context 保留原文摘要便于诊断）
                raise LLMResponseError(
                    f"结构化输出解析失败 (JSONDecodeError: {last_error})",
                    cause=last_error,
                    model=cfg.model,
                    response_summary=raw_content[:200],
                )

            if isinstance(parsed, dict):
                obj = response_schema(**parsed)
            else:
                raise LLMResponseError(
                    "LLM 返回的 JSON 结构不是预期的对象类型，期望 dict 类型",
                    model=cfg.model,
                    response_summary=raw_content[:200],
                )

            return obj

        except (json.JSONDecodeError, TypeError, ValueError, LLMResponseError) as e:
            # 结构化解析失败：通知熔断器（API 成功后的解析失败计入熔断统计），fail-fast 无重试
            self._circuit_breaker.on_failure()

            # 检测 finish_reason == "length" 导致的截断
            if llm_response.finish_reason == "length":
                logger.warning("结构化输出因 finish_reason=length 截断，model=%s", cfg.model)

            raise LLMResponseError(
                f"结构化输出解析失败 ({type(e).__name__})",
                cause=e,
                model=cfg.model,
                response_summary=llm_response.content[:200] if llm_response.content else "",
            ) from e

    async def close(self) -> None:
        """关闭客户端，释放资源

        关闭后实例不可再使用，再次调用 generate 将抛出 ServiceUnavailableError。
        重复调用 close() 是安全的（幂等）。
        """
        if not self._closed:
            self._closed = True
            # LiteLLM 使用全局连接池，无需手动关闭；
            # 但其全局日志工作线程会在事件循环中创建后台任务，关闭时需一并停止，
            # 否则协程会在事件循环关闭后被 GC，触发 "Event loop is closed" 告警。
            await self._stop_litellm_logging_worker()
            logger.info("LLM 客户端已关闭")

    @staticmethod
    async def _stop_litellm_logging_worker() -> None:
        """停止 LiteLLM 全局日志工作线程

        LiteLLM 通过模块级 LoggingWorker 在事件循环中异步处理日志/回调。
        若不在关闭时停止，该后台协程会在事件循环关闭后被垃圾回收时触发
        "RuntimeError: Event loop is closed" 告警（PytestUnraisableExceptionWarning）。

        清理顺序（关键：先等待任务完成，而非取消）：
        1. 等待正在运行的任务自然完成，而非直接取消。
           _worker_loop 出队极快，协程几乎立即进入 _running_tasks 的
           processing_task 中。若直接 stop() 取消这些 task，其中的
           async_success_handler 协程会悬挂，GC 时触发 "coroutine was never awaited"。
           等待完成确保了协程被正常 await 执行完毕。
        2. 清除队列中尚未被 worker 出队的协程，直接 await 避免悬挂。
        3. 最后停止工作线程（此时已无运行中任务，stop() 几乎无操作）。

        stop() 幂等且可安全重复调用；worker 会在下一次 enqueue 时自动重建，
        因此多个客户端实例共享同一全局 worker 也无副作用。
        """
        try:
            from litellm.litellm_core_utils.logging_worker import GLOBAL_LOGGING_WORKER

            # 第 1 步：等待正在运行的任务自然完成
            # 这些 processing_task 正在 await async_success_handler 等协程，
            # 直接取消会导致协程悬挂。等待完成确保协程被正常执行完毕。
            running = list(GLOBAL_LOGGING_WORKER._running_tasks)
            if running:
                await asyncio.gather(*running, return_exceptions=True)

            # 第 2 步：清除队列中尚未被 worker 出队的协程
            queue = getattr(GLOBAL_LOGGING_WORKER, "_queue", None)
            if queue is not None:
                max_clear = 10000  # 安全上限，防止无限循环
                for _ in range(max_clear):
                    try:
                        item = queue.get_nowait()
                        coroutine = item.get("coroutine")
                        if coroutine is not None:
                            try:
                                await asyncio.wait_for(coroutine, timeout=1.0)
                            except (asyncio.TimeoutError, asyncio.CancelledError):
                                # 清理阶段协程超时/取消直接忽略
                                pass
                            except Exception:
                                # 队列清理阶段协程执行失败不影响主流程
                                pass
                    except asyncio.QueueEmpty:
                        break

            # 第 3 步：停止工作线程（此时已无运行中任务，安全）
            await GLOBAL_LOGGING_WORKER.stop()
        except Exception:
            logger.warning("停止 LiteLLM 日志工作线程失败", exc_info=True)


__all__ = ["LitellmLLMClient"]
