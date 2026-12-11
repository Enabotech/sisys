"""基础设施层异常指标适配器单元测试

验证 ExceptionMetricsAdapter 的委托行为：
构造函数创建内部 ExceptionMetricsImpl 实例，
record_exception 正确委托调用
"""

from __future__ import annotations

from unittest.mock import MagicMock

from src.infrastructure.monitoring.exception_metrics_adapter import ExceptionMetricsAdapter


class TestExceptionMetricsAdapterConstruction:
    """ExceptionMetricsAdapter 构造函数测试"""

    def test_creates_internal_impl_instance(self) -> None:
        """构造函数应创建 ExceptionMetricsImpl 实例"""
        adapter = ExceptionMetricsAdapter()
        assert adapter._impl is not None

    def test_impl_is_exception_metrics_impl(self) -> None:
        """内部 _impl 应为 ExceptionMetricsImpl 类型"""
        from src.infrastructure.logging.exception_metrics_impl import ExceptionMetricsImpl

        adapter = ExceptionMetricsAdapter()
        assert isinstance(adapter._impl, ExceptionMetricsImpl)

    def test_multiple_constructions_create_separate_instances(self) -> None:
        """每次构造应创建独立的 _impl 实例"""
        adapter1 = ExceptionMetricsAdapter()
        adapter2 = ExceptionMetricsAdapter()
        assert adapter1._impl is not adapter2._impl


class TestExceptionMetricsAdapterDelegation:
    """ExceptionMetricsAdapter 委托行为测试"""

    def test_record_exception_delegates_to_impl(self) -> None:
        """record_exception 应委托到 _impl"""
        adapter = ExceptionMetricsAdapter()
        impl_mock = MagicMock()
        adapter._impl = impl_mock

        adapter.record_exception("ValueError")

        impl_mock.record_exception.assert_called_once_with("ValueError", None)

    def test_record_exception_with_code(self) -> None:
        """record_exception 含 code 参数应正确传递"""
        adapter = ExceptionMetricsAdapter()
        impl_mock = MagicMock()
        adapter._impl = impl_mock

        adapter.record_exception("ConnectionError", code="E001")

        impl_mock.record_exception.assert_called_once_with("ConnectionError", "E001")

    def test_record_exception_without_code_passes_none(self) -> None:
        """record_exception 不含 code 参数时应传递 None"""
        adapter = ExceptionMetricsAdapter()
        impl_mock = MagicMock()
        adapter._impl = impl_mock

        adapter.record_exception("RuntimeError")

        impl_mock.record_exception.assert_called_once_with("RuntimeError", None)

    def test_adapter_has_record_exception_method(self) -> None:
        """ExceptionMetricsAdapter 应具备 record_exception 方法"""
        adapter = ExceptionMetricsAdapter()
        assert hasattr(adapter, "record_exception")
        assert callable(adapter.record_exception)


class TestCollectAsDictDelegation:
    """Story 7-4：collect_as_dict 读面委托到实现（行为断言而非 hasattr）。"""

    def test_collect_as_dict_delegates_to_impl(self) -> None:
        """collect_as_dict 应委托到 _impl 并原样返回其计数字典."""
        adapter = ExceptionMetricsAdapter()
        impl_mock = MagicMock()
        impl_mock.collect_as_dict.return_value = {"StorageError:EXCEPTION_103": 3}
        adapter._impl = impl_mock

        assert adapter.collect_as_dict() == {"StorageError:EXCEPTION_103": 3}
        impl_mock.collect_as_dict.assert_called_once_with()

    def test_collect_as_dict_reflects_recorded_exceptions(self) -> None:
        """真实实现：record_exception 后 collect_as_dict 以「类型:异常码」为键给出计数."""
        adapter = ExceptionMetricsAdapter()
        adapter.record_exception("StorageError", "EXCEPTION_103")

        assert adapter.collect_as_dict().get("StorageError:EXCEPTION_103") == 1
