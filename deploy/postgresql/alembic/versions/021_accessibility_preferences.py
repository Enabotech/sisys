"""accessibility_preferences 用户无障碍偏好表迁移（Story 7-5）。

主键 user_id（UUID，不建 users.id 外键，与 audit_log / token_usage_log / brand_templates 一致），
镜像 AccessibilityPreferenceModel 三条具名 CHECK 约束。

Revision ID: 021
Revises: 020
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None

_CHECK_FONT_SCALE = (
    "ck_accessibility_pref_font_scale",
    "font_scale_percent >= 100 AND font_scale_percent <= 200",
)
_CHECK_FOCUS_RING = (
    "ck_accessibility_pref_focus_ring",
    "focus_ring_width_px >= 2 AND focus_ring_width_px <= 6",
)
_CHECK_COLOR_MODE = (
    "ck_accessibility_pref_color_mode",
    "color_vision_mode IN ('standard', 'protanopia', 'deuteranopia', 'tritanopia')",
)


def upgrade() -> None:
    """创建 accessibility_preferences 表及三条具名 CHECK 约束。"""
    op.create_table(
        "accessibility_preferences",
        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("color_vision_mode", sa.String(length=32), nullable=False),
        sa.Column("high_contrast", sa.Boolean(), nullable=False),
        sa.Column("reduced_motion", sa.Boolean(), nullable=False),
        sa.Column("font_scale_percent", sa.Integer(), nullable=False),
        sa.Column("screen_reader_optimized", sa.Boolean(), nullable=False),
        sa.Column("keyboard_shortcuts_enabled", sa.Boolean(), nullable=False),
        sa.Column("focus_ring_width_px", sa.Integer(), nullable=False),
        sa.Column("cli_no_color", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
        sa.CheckConstraint(_CHECK_FONT_SCALE[1], name=_CHECK_FONT_SCALE[0]),
        sa.CheckConstraint(_CHECK_FOCUS_RING[1], name=_CHECK_FOCUS_RING[0]),
        sa.CheckConstraint(_CHECK_COLOR_MODE[1], name=_CHECK_COLOR_MODE[0]),
    )


def downgrade() -> None:
    """回滚删除 accessibility_preferences 表。"""
    op.drop_table("accessibility_preferences")
