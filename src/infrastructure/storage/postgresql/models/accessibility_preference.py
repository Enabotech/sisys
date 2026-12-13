"""基础设施层 PostgreSQL 用户无障碍偏好 ORM 模型。

表 ``accessibility_preferences`` 主键为 ``user_id``（UUID，不建 ``users.id`` 外键），
镜像领域不变量的三条具名 CHECK 约束。

Author: SISYS Team
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID as SA_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.storage.postgresql.models.outbox import Base


class AccessibilityPreferenceModel(Base):
    """用户无障碍偏好 ORM 映射模型。"""

    __tablename__ = "accessibility_preferences"
    __table_args__ = (
        CheckConstraint(
            "font_scale_percent >= 100 AND font_scale_percent <= 200",
            name="ck_accessibility_pref_font_scale",
        ),
        CheckConstraint(
            "focus_ring_width_px >= 2 AND focus_ring_width_px <= 6",
            name="ck_accessibility_pref_focus_ring",
        ),
        CheckConstraint(
            "color_vision_mode IN ('standard', 'protanopia', 'deuteranopia', 'tritanopia')",
            name="ck_accessibility_pref_color_mode",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(SA_UUID(as_uuid=True), primary_key=True)
    color_vision_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    high_contrast: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reduced_motion: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    font_scale_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    screen_reader_optimized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    keyboard_shortcuts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    focus_ring_width_px: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    cli_no_color: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = ["AccessibilityPreferenceModel"]
