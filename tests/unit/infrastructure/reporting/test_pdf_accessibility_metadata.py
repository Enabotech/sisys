"""Story 7-5 — ReportLab PDF 无障碍元数据增强单元测试（W-11）。

验证默认态与全部三套内置白标预设渲染生成的 PDF 字节流均包含：
- ``/Lang (zh-CN)``（WCAG 3.1.1 / PDF/UA 文档语言声明）
- ``/DisplayDocTitle true``（WCAG 2.4.2 / ViewerPreferences 标题栏展示标题）
"""

from __future__ import annotations

import pytest

from src.application.ports.brand_template import COLOR_SCHEME_PRESETS
from src.application.ports.pdf_report import BrandRenderSpec
from src.domain.value_objects.markdown_report import (
    MarkdownReportDocument,
    ReportBlock,
    ReportSection,
)
from src.infrastructure.reporting.reportlab_pdf_renderer import ReportLabPdfRenderer


def _make_sample_document() -> MarkdownReportDocument:
    """构造含目录、正文与标注块的最小 PDF 报告文档模型。"""
    return MarkdownReportDocument(
        plan_id="11111111-2222-3333-4444-555555555555",
        title="SISYS 无障碍 PDF 元数据验证报告",
        meta_rows=(("编制主题", "战略规划无障碍合规验证"),),
        sections=(
            ReportSection(
                title="1 核心结论",
                level=2,
                blocks=(
                    ReportBlock(kind="paragraph", text="所有导出报告必须具备语言与标题元数据。"),
                    ReportBlock(kind="callout", text="[降级] 示例文本标记不依赖颜色"),
                ),
            ),
        ),
        toc_enabled=True,
    )


class TestPdfAccessibilityMetadata:
    """W-11 承载类：ReportLab PDF /Lang 与 /DisplayDocTitle 无障碍元数据校验。"""

    def test_default_pdf_contains_lang_and_display_doc_title(self) -> None:
        """默认渲染态 PDF 字节流包含 /Lang (zh-CN) 与 /DisplayDocTitle true。"""
        renderer = ReportLabPdfRenderer()
        pdf_bytes = renderer.render(_make_sample_document())
        assert b"/Lang (zh-CN)" in pdf_bytes
        assert b"/DisplayDocTitle true" in pdf_bytes

    @pytest.mark.parametrize("preset_name", sorted(COLOR_SCHEME_PRESETS))
    def test_white_label_presets_pdf_contain_accessibility_metadata(self, preset_name: str) -> None:
        """全部三套内置白标预设渲染的 PDF 同样携带 /Lang (zh-CN) 与 /DisplayDocTitle true。"""
        preset = COLOR_SCHEME_PRESETS[preset_name]
        spec = BrandRenderSpec(
            font_name="STSong-Light",
            title_color=preset.title_color,
            header_bg_color=preset.header_bg_color,
            grid_color=preset.grid_color,
            callout_bg_color=preset.callout_bg_color,
            callout_text_color=preset.callout_text_color,
        )
        renderer = ReportLabPdfRenderer()
        pdf_bytes = renderer.render(_make_sample_document(), brand=spec)
        assert b"/Lang (zh-CN)" in pdf_bytes
        assert b"/DisplayDocTitle true" in pdf_bytes
