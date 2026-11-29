"""领域层上下文压缩器模块

检索-压缩循环的核心步骤（系统公理二：压缩前必须持久化）。
输入 Top-100 文档（~50K tokens），输出压缩后上下文（~2K tokens）。
压缩率 ≥ 70%，质量评分不足时触发二次生成。

设计决策：
- 注入 LLMClientPort（LLM 摘要生成，通过 generate() 标准文本生成，
  领域层不强制结构化 Schema，避免领域层依赖 pydantic）
- 注入 PersistentNoteTaker verify_persisted 检查前置条件
- 压缩算法：LLM 摘要生成（Temperature=0.3）+ 关键信息抽取
- 压缩率验证：≥70%，不足触发二次压缩
- 质量评估委托 CompressionQualityEvaluator（<0.7 触发二次生成）
- 领域层零外部依赖，仅依赖领域层端口
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from src.domain.exceptions import EntityValidationError
from src.domain.ports.l1_cache import L1CachePort
from src.domain.ports.l3_vector import SearchResult
from src.domain.ports.llm_client import LLMClientPort, LLMConfig
from src.domain.services.compression_quality_evaluator import (
    QUALITY_THRESHOLD,
    CompressionQualityEvaluator,
)
from src.domain.services.persistent_note_taker import PersistentNote, PersistentNoteTaker

logger = logging.getLogger(__name__)

# 压缩配置常量
_COMPRESSION_RATIO_TARGET: float = 0.70
_CONTEXT_SIZE_LIMIT: int = 2000
_LLM_TEMPERATURE: float = 0.3
# 思考模型兼容预算：reasoning 计入 completion tokens（实测 glm-5.3-flash 压缩
# 场景 reasoning 约 1400 字符≈消耗 1400+ tokens）——产出预算 2500 时思考链
# 耗尽预算致 content 空→压缩降级→ratio=0 门禁拒；4400 = 思考余量 1900 +
# 压缩产物预算 2500（UDMR 默认思考模型下压缩链可用；非思考模型 max_tokens
# 上限宽松不收紧产物）
DEFAULT_LLM_MAX_TOKENS: int = 4400
DEFAULT_LLM_TIMEOUT: float = 120.0
# 二次压缩（压缩率不足时的回退路径）的产出预算：原为函数体内硬编码——思考模型下 reasoning
# 即可耗尽 1500，产出为空且无异常、不回退；部署侧调整主预算时应同步评估
DEFAULT_LLM_RECOMPRESS_MAX_TOKENS: int = 1500
_KEY_ENTITY_LIMIT: int = 20
_DOCUMENT_CONTEXT_LIMIT: int = 20
_DOCUMENT_PREVIEW_CHARS: int = 500
_MIN_QUALITY_SCORE: float = QUALITY_THRESHOLD

# 压缩上下文缓存 TTL（24 小时，复用 L1 缓存）
_COMPRESSED_CACHE_TTL: int = 86400


@dataclass(frozen=True)
class CompressedContext:
    """压缩上下文值对象

    Attributes:
        context: 压缩后的上下文文本（~2K tokens）
        compression_ratio: 压缩率（≥0.70）
        quality_score: 质量评分（0-1，<0.7 触发二次生成）
        token_count: 压缩后 token 数（估算）
        original_token_count: 原始 token 数（估算）
        persistent_note_ref: 关联的持久化笔记 ID（UUID 字符串）
        query: 原始查询文本
        key_entities: 输入的关键实体列表
        rerun_count: 重试次数（首次为 0，二次生成为 1）
    """

    context: str = ""
    compression_ratio: float = 0.0
    quality_score: float = 0.0
    token_count: int = 0
    original_token_count: int = 0
    persistent_note_ref: str = ""
    query: str = ""
    key_entities: list[dict[str, Any]] = field(default_factory=list)
    rerun_count: int = 0


class ContextCompressor:
    """上下文压缩器

    压缩流程（对齐架构设计 §17.1.5.1）：
    1. 验证持久化笔记已完成（前置条件，失败抛出错误）
    2. 基于持久化笔记中的 Top-20 关键实体提取关键信息
    3. LLM 摘要生成（Temperature=0.3，低温度保证稳定性）
    4. 压缩率验证（≥70%，不足触发二次压缩）
    5. 质量评估委托 CompressionQualityEvaluator（<0.7 触发二次生成）
    6. 压缩结果缓存至 L1（TTL 24 小时）
    """

    def __init__(
        self,
        llm_client: LLMClientPort,
        note_taker: PersistentNoteTaker,
        quality_evaluator: CompressionQualityEvaluator | None = None,
        l1_cache: L1CachePort | None = None,
        llm_max_tokens: int = DEFAULT_LLM_MAX_TOKENS,
        llm_timeout: float = DEFAULT_LLM_TIMEOUT,
        llm_recompress_max_tokens: int = DEFAULT_LLM_RECOMPRESS_MAX_TOKENS,
    ) -> None:
        """初始化上下文压缩器

        Args:
            llm_client: LLM 客户端端口（用于摘要生成）
            note_taker: 持久化笔记记录器（用于 verify_persisted 前置检查）
            quality_evaluator: 压缩质量评估器（可选，None 时跳过质量评估）
            l1_cache: L1 缓存端口（可选，用于压缩结果缓存）
            llm_max_tokens: 摘要调用的产出预算（缺省 DEFAULT_LLM_MAX_TOKENS——由装配侧按部署模型配置）
            llm_timeout: 摘要调用的超时秒数（缺省 DEFAULT_LLM_TIMEOUT）
            llm_recompress_max_tokens: 二次压缩的产出预算（缺省 DEFAULT_LLM_RECOMPRESS_MAX_TOKENS）
        """
        self._llm_client = llm_client
        self._note_taker = note_taker
        self._quality_evaluator = quality_evaluator
        self._l1_cache = l1_cache
        self._llm_max_tokens = llm_max_tokens
        self._llm_timeout = llm_timeout
        self._llm_recompress_max_tokens = llm_recompress_max_tokens

    async def compress(
        self,
        retrieved_docs: list[SearchResult],
        query: str,
        persistent_note: PersistentNote,
    ) -> CompressedContext:
        """压缩检索结果至 LLM 上下文

        前置条件：persistent_note 已验证（压缩前必须持久化）。

        Args:
            retrieved_docs: 检索结果文档列表
            query: 原始查询文本
            persistent_note: 已持久化的笔记（persisted=True）

        Returns:
            CompressedContext 压缩上下文

        Raises:
            EntityValidationError: 持久化笔记未完成时
        """
        # 0. 验证持久化已完成（前置条件）
        if not PersistentNoteTaker.verify_persisted(persistent_note):
            raise EntityValidationError(
                message="Compression requires persistent note to be persisted first",
                context={"service": "ContextCompressor", "note_id": str(persistent_note.note_id)},
            )

        # 0.5 空语料早退：零文档无可压缩内容——ratio 分母为 0 语义无意义
        # （门禁 1-x/max(0,1) 恒≤0 必拒）；产出仅含查询锚的最小上下文，
        # ratio 视作 1.0（无可压缩内容即完全压缩——7-1 checkpoint 最小前置
        # retrieved_docs=[] 形态），并跳过 LLM 调用与质量评估
        if not retrieved_docs:
            empty_context = self._build_context("", query)
            await self._cache_compressed(persistent_note.note_id, empty_context)
            return CompressedContext(
                context=empty_context,
                compression_ratio=1.0,
                quality_score=1.0,
                token_count=self._estimate_chars_tokens(empty_context),
                original_token_count=0,
                persistent_note_ref=str(persistent_note.note_id),
                query=query,
                key_entities=persistent_note.entities[:_KEY_ENTITY_LIMIT],
                rerun_count=0,
            )

        # 获取关键实体（Top-20）
        key_entities = persistent_note.entities[:_KEY_ENTITY_LIMIT]

        # 估算原始 token 数
        original_token_count = self._estimate_tokens(retrieved_docs)

        # 1. LLM 摘要生成（Temperature=0.3）
        prompt = self._build_compress_prompt(
            retrieved_docs=retrieved_docs,
            query=query,
            key_entities=key_entities,
        )
        summary_text = await self._generate_summary(prompt)

        # 构建上下文
        context = self._build_context(summary_text, query)

        # 2. 压缩率验证 + 质量评估
        compressed_tokens = self._estimate_chars_tokens(context)
        compression_ratio = max(0.0, 1.0 - (compressed_tokens / max(original_token_count, 1)))
        rerun_count = 0

        if compression_ratio < _COMPRESSION_RATIO_TARGET:
            # 压缩率不足，触发二次压缩
            context = await self._recompress(context, query)
            compressed_tokens = self._estimate_chars_tokens(context)
            compression_ratio = max(0.0, 1.0 - (compressed_tokens / max(original_token_count, 1)))
            rerun_count = 1

        # 3. 质量评估
        quality_score = 1.0  # 默认评分（未注入评估器时，1.0 表示"无评估，视同合格"）
        if self._quality_evaluator is not None:
            quality_score = await self._quality_evaluator.evaluate(
                compressed_context=context,
                original_docs=retrieved_docs,
                key_entities=key_entities,
            )
            if quality_score < _MIN_QUALITY_SCORE:
                # 质量不足，触发二次生成
                context = await self._regenerate(context, query)
                compressed_tokens = self._estimate_chars_tokens(context)
                compression_ratio = max(0.0, 1.0 - (compressed_tokens / max(original_token_count, 1)))
                quality_score = await self._quality_evaluator.evaluate(
                    compressed_context=context,
                    original_docs=retrieved_docs,
                    key_entities=key_entities,
                )
                rerun_count += 1

        # 4. 缓存压缩结果
        await self._cache_compressed(persistent_note.note_id, context)

        return CompressedContext(
            context=context,
            compression_ratio=round(compression_ratio, 4),
            quality_score=round(quality_score, 4),
            token_count=compressed_tokens,
            original_token_count=original_token_count,
            persistent_note_ref=str(persistent_note.note_id),
            query=query,
            key_entities=key_entities,
            rerun_count=rerun_count,
        )

    async def _generate_summary(self, prompt: str) -> str:
        """LLM 摘要生成（Temperature=0.3）

        Args:
            prompt: 压缩 prompt

        Returns:
            摘要文本

        Raises:
            EntityValidationError: LLM 返回空内容时
        """
        result = await self._llm_client.generate(
            prompt=prompt,
            config=LLMConfig(
                temperature=_LLM_TEMPERATURE,
                max_tokens=self._llm_max_tokens,
                timeout=self._llm_timeout,
            ),
            system_prompt=(
                "你是一个专业的企业战略分析摘要生成器。"
                "请基于检索文档提取关键信息，保留核心事实、数据、结论和推理链。"
                "压缩目标：保留核心语义，去除冗余，压缩率≥70%。"
                "请直接输出摘要正文，不要包含任何额外的解释或格式标记。"
            ),
        )
        summary = result.content.strip()
        if not summary:
            raise EntityValidationError(
                message="LLM 摘要生成返回空内容",
                context={"service": "ContextCompressor"},
            )
        return summary

    async def _recompress(self, context: str, query: str) -> str:
        """二次压缩（压缩率不足时触发）

        Args:
            context: 初次压缩结果
            query: 原始查询

        Returns:
            进一步压缩后的上下文
        """
        prompt = (
            f"请对以下内容进行更强的压缩，在保留核心信息的前提下进一步减少篇幅。\n\n"
            f"原始查询：{query}\n\n"
            f"内容：{context[:_CONTEXT_SIZE_LIMIT]}\n\n"
            f"请直接输出压缩后的正文，不要包含解释或格式标记。"
        )
        try:
            result = await self._llm_client.generate(
                prompt=prompt,
                config=LLMConfig(temperature=0.2, max_tokens=self._llm_recompress_max_tokens, timeout=self._llm_timeout),
            )
            return self._truncate_context(result.content)
        except Exception:
            logger.warning("二次压缩失败，降级返回原始上下文")
            return self._truncate_context(context)

    async def _regenerate(self, context: str, query: str) -> str:
        """二次生成（质量不足时触发）

        Args:
            context: 初次生成的上下文
            query: 原始查询

        Returns:
            重新生成的上下文
        """
        prompt = (
            f"请重新生成以下内容的摘要，确保覆盖所有关键实体、数据点和推理链。\n\n"
            f"原始查询：{query}\n\n"
            f"内容：{context[:_CONTEXT_SIZE_LIMIT]}\n\n"
            f"请直接输出重新生成的摘要正文，不要包含解释或格式标记。"
        )
        try:
            result = await self._llm_client.generate(
                prompt=prompt,
                config=LLMConfig(temperature=0.4, max_tokens=self._llm_max_tokens, timeout=self._llm_timeout),
            )
            return self._truncate_context(result.content)
        except Exception:
            logger.warning("二次生成失败，降级返回原始上下文")
            return self._truncate_context(context)

    async def _cache_compressed(self, note_id: UUID, context: str) -> None:
        """缓存压缩结果

        Args:
            note_id: 笔记 ID
            context: 压缩上下文
        """
        if self._l1_cache is None:
            logger.debug("L1 缓存未注入，压缩结果缓存降级跳过")
            return
        try:
            await self._l1_cache.set(
                key=f"compressed:{note_id}",
                value=json.dumps({"context": context, "note_id": str(note_id)}, ensure_ascii=False),
                ttl=_COMPRESSED_CACHE_TTL,
            )
        except Exception:
            # 缓存失败降级跳过（不影响主流程）
            logger.warning("压缩结果写入 L1 缓存失败", exc_info=True)
            return

    @staticmethod
    def _build_compress_prompt(
        retrieved_docs: list[SearchResult],
        query: str,
        key_entities: list[dict[str, Any]],
    ) -> str:
        """构建压缩 prompt

        Args:
            retrieved_docs: 检索结果
            query: 原始查询
            key_entities: 关键实体列表

        Returns:
            LLM 输入 prompt
        """
        context_parts: list[str] = []
        for i, r in enumerate(retrieved_docs[:_DOCUMENT_CONTEXT_LIMIT], 1):
            if not isinstance(r, dict):
                continue
            payload = r.get("payload", {})
            if not isinstance(payload, dict):
                continue
            content = payload.get("content") or payload.get("summary_text") or ""
            if content:
                context_parts.append(f"[文档 {i}]\n{content[:_DOCUMENT_PREVIEW_CHARS]}")

        context_text = "\n\n".join(context_parts)
        entity_text = ", ".join(e.get("name", "") for e in key_entities if e.get("name"))

        return (
            f"请基于以下检索文档，为查询「{query}」生成摘要。\n\n"
            f"关键实体（需覆盖）：{entity_text}\n\n"
            f"检索文档：\n{context_text}\n\n"
            f"要求：\n"
            f"1. 保留核心事实、数据、结论和推理链\n"
            f"2. 覆盖关键实体\n"
            f"3. 压缩率≥70%，去除冗余"
        )

    @staticmethod
    def _build_context(summary_text: str, query: str) -> str:
        """构建最终上下文

        Args:
            summary_text: 摘要文本
            query: 原始查询

        Returns:
            格式化的上下文文本（截断至 _CONTEXT_SIZE_LIMIT）
        """
        return f"查询：{query}\n\n{summary_text}"[:_CONTEXT_SIZE_LIMIT]

    @staticmethod
    def _truncate_context(context: str) -> str:
        """截断上下文至上限

        Args:
            context: 待截断的上下文

        Returns:
            截断后的上下文
        """
        return context[:_CONTEXT_SIZE_LIMIT]

    @staticmethod
    def _estimate_tokens(docs: list[SearchResult]) -> int:
        """估算文档 token 总数

        CJK 感知估算：对 CJK 字符按 1.5 字符/token，其他字符按 4 字符/token。
        中文文本平均约 1.5-2 字符/token，英文约 3-4 字符/token。
        注意：仅统计 _build_compress_prompt 实际使用的前 _DOCUMENT_CONTEXT_LIMIT
        个文档，确保压缩率估算与 LLM 实际输入一致。

        Args:
            docs: 检索结果列表

        Returns:
            估算的 token 数
        """
        total_chars = 0
        total_cjk_chars = 0
        for r in docs[:_DOCUMENT_CONTEXT_LIMIT]:
            if not isinstance(r, dict):
                continue
            payload = r.get("payload", {})
            if not isinstance(payload, dict):
                continue
            # 与 _build_compress_prompt 截断一致：仅取前 _DOCUMENT_PREVIEW_CHARS 字符
            content = payload.get("content") or payload.get("summary_text") or ""
            text = str(content)[:_DOCUMENT_PREVIEW_CHARS]
            total_chars += len(text)
            total_cjk_chars += sum(1 for c in text if "一" <= c <= "鿿" or "　" <= c <= "〿" or "＀" <= c <= "￯")
        # CJK 字符按 1.5 字符/token，其余按 4 字符/token
        non_cjk_chars = max(total_chars - total_cjk_chars, 0)
        estimated = int(total_cjk_chars / 1.5 + non_cjk_chars / 4)
        return max(estimated, 1)

    @staticmethod
    def _estimate_chars_tokens(text: str) -> int:
        """估算文本 token 数

        CJK 感知估算：对 CJK 字符按 1.5 字符/token，其他字符按 4 字符/token。

        Args:
            text: 文本

        Returns:
            估算的 token 数
        """
        if not text:
            return 1
        cjk_count = sum(1 for c in text if "一" <= c <= "鿿" or "　" <= c <= "〿" or "＀" <= c <= "￯")
        non_cjk = max(len(text) - cjk_count, 0)
        estimated = int(cjk_count / 1.5 + non_cjk / 4)
        return max(estimated, 1)


__all__ = [
    "CompressedContext",
    "ContextCompressor",
]
