"""Unit tests for K8s configuration validation.

Story 1.13: K8s 动态扩缩容
TDD 循环 [A]: K8s 配置验证
- 🔴 红: 编写失败测试
- 🟢 绿: 实现配置验证逻辑
- 🔄 重构: 配置验证器优化

Run with: pytest tests/unit/infrastructure/test_k8s_config.py -v
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.routing import APIRoute
from yaml.constructor import SafeConstructor

_ROOT = Path(__file__).resolve().parents[4]
_HEALTH_PATH = "/api/v1/system/health"
_METRICS_PATH = "/api/v1/system/metrics"


class TestServiceMonitorConfig:
    """Test suite for Prometheus ServiceMonitor configuration."""

    @pytest.fixture
    def servicemonitor_path(self):
        """Get ServiceMonitor config path."""
        return Path(__file__).resolve().parents[4] / "deploy/kubernetes/apps/sisys/base/prometheus-servicemonitor.yaml"

    def test_servicemonitor_file_exists(self, servicemonitor_path):
        """🔴 RED: ServiceMonitor configuration file should exist."""
        assert servicemonitor_path.exists(), f"ServiceMonitor not found at {servicemonitor_path}"

    def test_servicemonitor_has_required_fields(self, servicemonitor_path):
        """🔴 RED: ServiceMonitor should have required fields."""
        import yaml

        with open(servicemonitor_path) as f:
            content = f.read()

        # Skip YAML document separator
        lines = [line for line in content.split("\n") if line and not line.startswith("---")]
        yaml_content = "\n".join(lines)
        config = yaml.safe_load(yaml_content)

        assert config["kind"] == "ServiceMonitor"
        assert "metadata" in config
        assert "spec" in config
        assert config["metadata"]["name"] == "sisys-app"

    def test_servicemonitor_has_prometheus_scrape_endpoint(self, servicemonitor_path):
        """🔴 RED: ServiceMonitor should scrape the gateway metrics route (/api/v1/system/metrics)."""
        import yaml

        with open(servicemonitor_path) as f:
            content = f.read()

        lines = [line for line in content.split("\n") if line and not line.startswith("---")]
        yaml_content = "\n".join(lines)
        config = yaml.safe_load(yaml_content)

        endpoints = config["spec"].get("endpoints", [])
        assert len(endpoints) > 0
        assert endpoints[0].get("path") == _METRICS_PATH

    def test_servicemonitor_scrape_interval_15s(self, servicemonitor_path):
        """🔴 RED: ServiceMonitor scrape interval should be ≤15 seconds for HPA requirements."""
        import yaml

        with open(servicemonitor_path) as f:
            content = f.read()

        lines = [line for line in content.split("\n") if line and not line.startswith("---")]
        yaml_content = "\n".join(lines)
        config = yaml.safe_load(yaml_content)

        scrape_interval = config["spec"].get("scrapeInterval", "30s")
        # Parse interval (e.g., "15s")
        interval_seconds = int(scrape_interval.rstrip("s"))
        assert interval_seconds <= 15, f"scrapeInterval {scrape_interval} > 15s requirement"


class TestServiceAnnotations:
    """Test suite for Prometheus annotations on Service."""

    @pytest.fixture
    def service_path(self):
        """Get Service config path."""
        return Path(__file__).resolve().parents[4] / "deploy/kubernetes/apps/sisys/base/service.yaml"

    def test_service_has_prometheus_annotations(self, service_path):
        """🔴 RED: Service should have Prometheus scrape annotations."""
        import yaml

        with open(service_path) as f:
            content = f.read()

        # Parse multi-document YAML
        docs = list(yaml.safe_load_all(content))
        service_doc = next((d for d in docs if d and d.get("kind") == "Service"), None)

        assert service_doc is not None
        annotations = service_doc.get("metadata", {}).get("annotations", {})

        assert "prometheus.io/scrape" in annotations
        assert annotations["prometheus.io/scrape"] == "true"
        assert "prometheus.io/port" in annotations
        assert "prometheus.io/path" in annotations


class TestHPAConfig:
    """Test suite for HPA configuration."""

    @pytest.fixture
    def hpa_path(self):
        """Get HPA config path."""
        return Path(__file__).resolve().parents[4] / "deploy/kubernetes/apps/sisys/base/hpa.yaml"

    def test_hpa_file_exists(self, hpa_path):
        """🔴 RED: HPA configuration file should exist."""
        assert hpa_path.exists(), f"HPA config not found at {hpa_path}"

    def test_hpa_has_resource_metrics(self, hpa_path):
        """🔴 RED: HPA should have CPU and memory resource metrics."""
        import yaml

        with open(hpa_path) as f:
            content = f.read()

        docs = list(yaml.safe_load_all(content))
        hpa_doc = next((d for d in docs if d and d.get("kind") == "HorizontalPodAutoscaler"), None)

        assert hpa_doc is not None
        metrics = hpa_doc.get("spec", {}).get("metrics", [])

        resource_metrics = [m for m in metrics if m.get("type") == "Resource"]
        assert len(resource_metrics) >= 2  # CPU and memory

        resource_names = [m.get("resource", {}).get("name") for m in resource_metrics]
        assert "cpu" in resource_names
        assert "memory" in resource_names

    def test_hpa_min_replicas_positive(self, hpa_path):
        """🔴 RED: HPA minReplicas should be positive."""
        import yaml

        with open(hpa_path) as f:
            content = f.read()

        docs = list(yaml.safe_load_all(content))
        hpa_doc = next((d for d in docs if d and d.get("kind") == "HorizontalPodAutoscaler"), None)

        min_replicas = hpa_doc.get("spec", {}).get("minReplicas", 1)
        assert min_replicas >= 1

    def test_hpa_max_replicas_greater_than_min(self, hpa_path):
        """🔴 RED: HPA maxReplicas should be greater than minReplicas."""
        import yaml

        with open(hpa_path) as f:
            content = f.read()

        docs = list(yaml.safe_load_all(content))
        hpa_doc = next((d for d in docs if d and d.get("kind") == "HorizontalPodAutoscaler"), None)

        min_replicas = hpa_doc.get("spec", {}).get("minReplicas", 1)
        max_replicas = hpa_doc.get("spec", {}).get("maxReplicas", 10)
        assert max_replicas > min_replicas


class TestGrafanaDashboard:
    """Test suite for Grafana Dashboard configuration."""

    @pytest.fixture
    def dashboard_path(self):
        """Get Grafana Dashboard config path."""
        return Path(__file__).resolve().parents[4] / "deploy/kubernetes/apps/sisys/base/grafana-dashboard.json"

    def test_dashboard_file_exists(self, dashboard_path):
        """🔴 RED: Grafana Dashboard JSON should exist."""
        assert dashboard_path.exists(), f"Dashboard not found at {dashboard_path}"

    def test_dashboard_is_valid_json(self, dashboard_path):
        """🔴 RED: Dashboard should be valid JSON."""
        with open(dashboard_path) as f:
            dashboard = json.load(f)
        assert dashboard is not None

    def test_dashboard_has_required_fields(self, dashboard_path):
        """🔴 RED: Dashboard should have required fields."""
        with open(dashboard_path) as f:
            dashboard = json.load(f)

        assert "title" in dashboard
        assert "panels" in dashboard
        assert "uid" in dashboard

    def test_dashboard_has_sisys_panels(self, dashboard_path):
        """🔴 RED: Dashboard should have SISYS-specific panels."""
        with open(dashboard_path) as f:
            dashboard = json.load(f)

        panel_titles = [p.get("title", "") for p in dashboard.get("panels", [])]

        expected_panels = ["Agent Sessions Active", "Task Queue Length", "Event Processing Rate", "Cache Hit Rate"]
        for expected in expected_panels:
            assert any(expected in title for title in panel_titles), f"Missing panel: {expected}"

    def test_dashboard_has_scaling_events_panel(self, dashboard_path):
        """🔴 RED: Dashboard should have HPA scaling events timeline panel."""
        with open(dashboard_path) as f:
            dashboard = json.load(f)

        panel_titles = [p.get("title", "") for p in dashboard.get("panels", [])]
        assert any("Scaling" in title or "Replica" in title for title in panel_titles)

    def test_dashboard_refresh_interval(self, dashboard_path):
        """🔴 RED: Dashboard refresh interval should be ≤30s for real-time monitoring."""
        with open(dashboard_path) as f:
            dashboard = json.load(f)

        refresh = dashboard.get("refresh", "5s")
        if isinstance(refresh, str):
            interval = int(refresh.rstrip("s"))
            assert interval <= 30


def _docs(relative: str) -> list[dict[str, Any]]:
    """读取 YAML 文件的全部非空文档."""
    return [doc for doc in yaml.safe_load_all((_ROOT / relative).read_text(encoding="utf-8")) if doc]


def _doc(relative: str, kind: str) -> dict[str, Any]:
    """取指定 kind 的文档."""
    return next(doc for doc in _docs(relative) if doc.get("kind") == kind)


def _deployment(relative: str) -> dict[str, Any]:
    """取 Deployment 文档."""
    return _doc(f"deploy/kubernetes/apps/sisys/{relative}", "Deployment")


def _container_env(deployment: dict[str, Any]) -> dict[str, str]:
    """容器环境变量 → 取值（缺省容器）."""
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    return {item["name"]: item.get("value") for item in container["env"]}


def _top_level_key_values(path: Path, key: str) -> list[Any]:
    """取顶层键 key 的全部取值——节点流解析保留重复键（safe_load 会静默丢弃前一个）."""
    root = yaml.compose(path.read_text(encoding="utf-8"))
    constructor = SafeConstructor()
    return [constructor.construct_object(value_node, deep=True) for key_node, value_node in root.value if key_node.value == key]


def _patch_operations(overlay: str) -> list[dict[str, Any]]:
    """overlay 的 kustomization.yaml 中全部 patches 块内的 JSON Patch 操作."""
    path = _ROOT / f"deploy/kubernetes/apps/sisys/{overlay}/kustomization.yaml"
    return [
        operation
        for block in _top_level_key_values(path, "patches")
        for entry in block
        for operation in yaml.safe_load(entry["patch"])
    ]


class TestProbeAndMetricsPaths:
    """探针与指标路径随网关统一入口迁移（Story 7-3）——与运行时路由表对账."""

    @pytest.fixture(scope="class")
    def route_paths(self) -> set[str]:
        """create_app() 的路由表路径（运行时事实）."""
        from src.entrypoints.api_app import create_app

        return {route.path for route in create_app().routes if isinstance(route, APIRoute)}

    def test_health_and_metrics_routes_exist(self, route_paths: set[str]) -> None:
        """健康路由与指标路由都在路由表中."""
        assert _HEALTH_PATH in route_paths
        assert _METRICS_PATH in route_paths

    def test_liveness_and_readiness_probes_hit_health_route(self, route_paths: set[str]) -> None:
        """存活与就绪探针路径 == /api/v1/system/health（端口名 http）."""
        container = _deployment("base/deployment.yaml")["spec"]["template"]["spec"]["containers"][0]
        for probe in ("livenessProbe", "readinessProbe"):
            http_get = container[probe]["httpGet"]
            assert http_get["path"] == _HEALTH_PATH, probe
            assert http_get["path"] in route_paths
            assert http_get["port"] == "http"

    def test_deployment_metrics_path_env_matches_route_table(self, route_paths: set[str]) -> None:
        """Deployment 的 METRICS_PATH == /api/v1/system/metrics."""
        value = _container_env(_deployment("base/deployment.yaml"))["METRICS_PATH"]
        assert value == _METRICS_PATH
        assert value in route_paths

    def test_service_prometheus_annotation(self, route_paths: set[str]) -> None:
        """Service 注解 prometheus.io/path == 指标路由."""
        annotations = _doc("deploy/kubernetes/apps/sisys/base/service.yaml", "Service")["metadata"]["annotations"]
        assert annotations["prometheus.io/path"] == _METRICS_PATH
        assert annotations["prometheus.io/path"] in route_paths

    def test_service_monitor_endpoint(self, route_paths: set[str]) -> None:
        """ServiceMonitor 端点 path == 指标路由（与网关限源的指标端点同一路径）."""
        endpoints = _doc("deploy/kubernetes/apps/sisys/base/prometheus-servicemonitor.yaml", "ServiceMonitor")["spec"][
            "endpoints"
        ]
        assert endpoints[0]["path"] == _METRICS_PATH
        assert endpoints[0]["path"] in route_paths

    def test_prometheus_app_jobs_scrape_metrics_route(self, route_paths: set[str]) -> None:
        """Prometheus 的 sisys-app 与 sisys-app-pods 两个任务的 metrics_path == 指标路由."""
        config_map = _doc("deploy/kubernetes/metrics/prometheus.yaml", "ConfigMap")
        scrape_config = yaml.safe_load(config_map["data"]["prometheus.yml"])
        jobs = {job["job_name"]: job for job in scrape_config["scrape_configs"]}
        for job_name in ("sisys-app", "sisys-app-pods"):
            assert jobs[job_name]["metrics_path"] == _METRICS_PATH, job_name
            assert jobs[job_name]["metrics_path"] in route_paths


class TestPlaceholderModeTransition:
    """k3s 以显式占位模式过渡（Story 7-3）：base 声明 + 注释写明移除触发条件，overlay 不得覆盖."""

    def test_base_deployment_declares_placeholder_mode_with_removal_trigger(self) -> None:
        """base Deployment 含 SISYS_ENTRYPOINT_MODE=placeholder，其上方注释写明移除触发条件."""
        relative = "deploy/kubernetes/apps/sisys/base/deployment.yaml"
        assert _container_env(_deployment("base/deployment.yaml"))["SISYS_ENTRYPOINT_MODE"] == "placeholder"
        lines = (_ROOT / relative).read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if "name: SISYS_ENTRYPOINT_MODE" in line)
        assert lines[index + 1].strip().startswith("value:"), "环境变量条目应紧跟 name 行"
        assert "移除触发条件" in "\n".join(lines[max(0, index - 8) : index]), "占位模式环境变量须注释移除触发条件"

    @pytest.mark.parametrize("overlay", ["dev", "test", "prod"])
    def test_overlays_do_not_override_placeholder_mode_or_probes(self, overlay: str) -> None:
        """三个 overlay 的 patches 块（含重复键的全部块）都不触碰占位模式环境变量与探针路径."""
        operations = _patch_operations(overlay)
        assert operations, f"{overlay} overlay 应有 patches"
        for operation in operations:
            path = operation["path"]
            for guarded in ("SISYS_ENTRYPOINT_MODE", "livenessProbe", "readinessProbe", "SISYS_APP_LISTEN_PORT"):
                assert guarded not in path, (overlay, operation)
            value = operation.get("value")
            if isinstance(value, dict):
                assert value.get("name") != "SISYS_ENTRYPOINT_MODE", (overlay, operation)

    def test_duplicate_patches_keys_are_all_inspected(self) -> None:
        """dev 与 prod 的 kustomization.yaml 各有两个 patches 块（重复键——节点流解析须全部看到）."""
        counts = {
            overlay: len(_top_level_key_values(_ROOT / f"deploy/kubernetes/apps/sisys/{overlay}/kustomization.yaml", "patches"))
            for overlay in ("dev", "test", "prod")
        }
        assert counts == {"dev": 2, "test": 1, "prod": 2}, counts
