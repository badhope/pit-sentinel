"""Prometheus 指标与可选 OpenTelemetry OTLP 追踪。

Prometheus 指标始终开启，供 /metrics 抓取；配置 PITSENTINEL_OTEL_ENDPOINT 后启用 OTLP
HTTP 导出，未配置或缺少依赖时自动降级，不影响主服务。
"""
from __future__ import annotations

import os
from contextlib import nullcontext
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry()
HTTP_REQUESTS = Counter(
    "pitsentinel_http_requests_total", "HTTP 请求总数", ["method", "path", "status"], registry=REGISTRY,
)
HTTP_LATENCY = Histogram(
    "pitsentinel_http_request_duration_seconds", "HTTP 请求耗时（秒）", ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0), registry=REGISTRY,
)
ALERTS_ACTIVE = Gauge("pitsentinel_alerts_active", "未闭环告警数", registry=REGISTRY)
ALERTS_TOTAL = Gauge("pitsentinel_alerts_total", "告警总数", registry=REGISTRY)
SENSOR_SAMPLES = Gauge("pitsentinel_sensor_samples_total", "传感器采样总数", registry=REGISTRY)
ASSETS_ONLINE = Gauge("pitsentinel_assets_online", "在线设备数", registry=REGISTRY)
ASSETS_STALE = Gauge("pitsentinel_assets_stale", "心跳延迟设备数", registry=REGISTRY)
ASSETS_OFFLINE = Gauge("pitsentinel_assets_offline", "离线设备数", registry=REGISTRY)
AGENT_TASKS = Gauge("pitsentinel_agent_tasks_total", "Agent 任务总数", registry=REGISTRY)
EVAL_CASES = Gauge("pitsentinel_evaluation_cases_total", "误报漏报评估样本数", registry=REGISTRY)
EVAL_PRECISION = Gauge("pitsentinel_evaluation_precision", "评估精确率", registry=REGISTRY)
EVAL_RECALL = Gauge("pitsentinel_evaluation_recall", "评估召回率", registry=REGISTRY)
PG_MIRROR_UP = Gauge("pitsentinel_pg_mirror_up", "PostgreSQL/PostGIS 镜像是否可用（1/0）", registry=REGISTRY)
OBJECT_STORE_UP = Gauge("pitsentinel_object_store_up", "对象存储是否可用（1/0）", registry=REGISTRY)


class Observability:
    def __init__(self) -> None:
        self.otel = self._setup_otel()

    @staticmethod
    def _setup_otel() -> dict[str, Any]:
        endpoint = os.environ.get("PITSENTINEL_OTEL_ENDPOINT", "").strip()
        if not endpoint:
            return {"configured": False, "active": False, "endpoint": ""}
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            provider = TracerProvider(resource=Resource.create({"service.name": "pitsentinel"}))
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
            trace.set_tracer_provider(provider)
            return {"configured": True, "active": True, "endpoint": endpoint}
        except Exception as exc:  # noqa: BLE001
            return {"configured": True, "active": False, "endpoint": endpoint, "error": type(exc).__name__}

    def span(self, name: str):
        if not self.otel.get("active"):
            return nullcontext()
        try:
            from opentelemetry import trace
            return trace.get_tracer("pitsentinel").start_as_current_span(name)
        except Exception:  # noqa: BLE001
            return nullcontext()

    @staticmethod
    def observe_http(method: str, path: str, status: int, seconds: float) -> None:
        HTTP_REQUESTS.labels(method=method, path=path, status=str(status)).inc()
        HTTP_LATENCY.labels(method=method, path=path).observe(max(0.0, seconds))

    @staticmethod
    def set_gauges(
        alert_stats: dict[str, Any] | None = None,
        sensor_samples: int = 0,
        asset_stats: dict[str, Any] | None = None,
        agent_metrics: dict[str, Any] | None = None,
        evaluation: dict[str, Any] | None = None,
        pg_status: dict[str, Any] | None = None,
        object_status: dict[str, Any] | None = None,
    ) -> None:
        alert_stats = alert_stats or {}
        ALERTS_ACTIVE.set(float(alert_stats.get("active", 0)))
        ALERTS_TOTAL.set(float(alert_stats.get("total", 0)))
        SENSOR_SAMPLES.set(float(sensor_samples or 0))
        asset_stats = asset_stats or {}
        ASSETS_ONLINE.set(float(asset_stats.get("online", 0)))
        ASSETS_STALE.set(float(asset_stats.get("stale", 0)))
        ASSETS_OFFLINE.set(float(asset_stats.get("offline", 0)))
        AGENT_TASKS.set(float((agent_metrics or {}).get("tasks_total", 0)))
        evaluation = evaluation or {}
        EVAL_CASES.set(float(evaluation.get("total", 0)))
        metrics = evaluation.get("metrics") or {}
        EVAL_PRECISION.set(float(metrics.get("precision") or 0.0))
        EVAL_RECALL.set(float(metrics.get("recall") or 0.0))
        PG_MIRROR_UP.set(1.0 if (pg_status or {}).get("connected") else 0.0)
        OBJECT_STORE_UP.set(1.0 if (object_status or {}).get("ok") else 0.0)

    @staticmethod
    def render() -> bytes:
        return generate_latest(REGISTRY)

    @staticmethod
    def content_type() -> str:
        return CONTENT_TYPE_LATEST
