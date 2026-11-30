"""测试时钟替身——冻结被测模块 ``datetime`` 类的当前时间读取入口。

只冻结 ``now`` / ``utcnow`` / ``today`` 三个类方法；``time.time``、``fromtimestamp`` 等其余取时
途径不受影响——调用方须自行证明冻结确实作用于被测路径（如断言两次调用的结果落在同一秒）。

用法：``monkeypatch.setattr(被测模块, "datetime", frozen_datetime(冻结时刻))``。
"""

from __future__ import annotations

from datetime import UTC, datetime, tzinfo


def frozen_datetime(at: datetime) -> type[datetime]:
    """返回当前时间恒为 ``at`` 的 datetime 子类。

    三个取时入口的时区语义与 ``datetime`` 一致；``at`` 为 naive 时按本地时间理解。

    Args:
        at: 冻结时刻

    Returns:
        datetime 子类
    """

    class _FrozenDatetime(datetime):
        """时钟冻结在固定时刻的 datetime 替身。"""

        @classmethod
        def now(cls, tz: tzinfo | None = None) -> _FrozenDatetime:
            """返回冻结时刻在 ``tz`` 时区的表示（``None`` 即本地、不带时区）。"""
            moment = at.astimezone(tz) if tz is not None else at.astimezone().replace(tzinfo=None)
            return cls._same_instant(moment)

        @classmethod
        def utcnow(cls) -> _FrozenDatetime:
            """返回冻结时刻的 UTC 表示（不带时区）。"""
            return cls._same_instant(at.astimezone(UTC).replace(tzinfo=None))

        @classmethod
        def today(cls) -> _FrozenDatetime:
            """返回冻结时刻的本地表示（不带时区）。"""
            return cls.now()

        @classmethod
        def _same_instant(cls, moment: datetime) -> _FrozenDatetime:
            """按 ``moment`` 的字段构造本类实例。"""
            return cls(
                moment.year,
                moment.month,
                moment.day,
                moment.hour,
                moment.minute,
                moment.second,
                moment.microsecond,
                fold=moment.fold,
                tzinfo=moment.tzinfo,
            )

    return _FrozenDatetime
