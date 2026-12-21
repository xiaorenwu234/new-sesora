"""修复 H 单元测试：_runtime_warmup 门控按 serving 服务覆盖完整性判定。

旧版“只要有任何依赖边就跳过预热”过于宽松：带常驻负载发生器的系统
（boutique/otel）浏览流边常在但结账/支付流边因采样稀疏缺失，致部分 P0
服务不在运行拓扑、ARCH-006 误降为 RISK_UNCONFIRMED。修复后按近窗依赖图
是否覆盖全部期望 serving 服务判定，缺失则用业务工作负载预热补全。

全部用 mock，不依赖集群/Jaeger/LLM。
"""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assessment import pipeline


def _ctx(service_mapping, infra=None, stateful=None, workload=None):
    cfg = SimpleNamespace(workload=workload if workload is not None else {
        "frontend_url": "http://frontend", "warmup_s": 30,
        "users": 10, "spawn_rate": 2})
    profile = {"service_mapping": service_mapping,
               "infra_services": infra or [],
               "stateful_services": stateful or []}
    return SimpleNamespace(cfg=cfg, profile=profile, run_dir=Path("/tmp/run"))


def _deps(edges):
    """构造 jaeger_collector.aggregate 的返回值（dependencies 为 (a,b)->count）。"""
    return {"dependencies": {tuple(e): 1 for e in edges}, "stats": {},
            "error_traces": {}, "trace_count": len(edges)}


class TestRuntimeWarmupCoverageGate(unittest.TestCase):
    def test_skip_when_no_frontend_url(self):
        ctx = _ctx({"a": {"otel_name": "a"}}, workload={"warmup_s": 30})
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=True):
            meta = pipeline._runtime_warmup(ctx)
        self.assertFalse(meta["performed"])

    def test_skip_when_jaeger_unavailable(self):
        ctx = _ctx({"a": {"otel_name": "a"}})
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=False):
            meta = pipeline._runtime_warmup(ctx)
        self.assertFalse(meta["performed"])

    def test_complete_coverage_skips_warmup(self):
        # 两个 serving 服务都被依赖边覆盖 -> 不预热
        sm = {"frontend": {"otel_name": "frontend"},
              "cart": {"otel_name": "cart"}}
        ctx = _ctx(sm)
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=True), \
             mock.patch.object(pipeline.jaeger_collector, "fetch_traces", return_value=[]), \
             mock.patch.object(pipeline.jaeger_collector, "aggregate",
                               return_value=_deps([("frontend", "cart")])), \
             mock.patch.object(pipeline.locust_adapter, "start_background") as sb:
            meta = pipeline._runtime_warmup(ctx)
        self.assertFalse(meta["performed"])
        self.assertEqual(meta.get("coverage"), "complete")
        sb.assert_not_called()

    def test_missing_serving_service_triggers_warmup(self):
        # 浏览流边在（frontend->productcatalog），但结账链 cart/currency 缺失 -> 预热
        sm = {"frontend": {"otel_name": "frontend"},
              "productcatalog": {"otel_name": "productcatalog"},
              "cart": {"otel_name": "cart"},
              "currency": {"otel_name": "currency"}}
        ctx = _ctx(sm)
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=True), \
             mock.patch.object(pipeline.jaeger_collector, "fetch_traces", return_value=[]), \
             mock.patch.object(pipeline.jaeger_collector, "aggregate",
                               return_value=_deps([("frontend", "productcatalog")])), \
             mock.patch.object(pipeline.locust_adapter, "start_background",
                               return_value="proc") as sb, \
             mock.patch.object(pipeline.locust_adapter, "finish_background",
                               return_value={"requests": 100}) as fb:
            meta = pipeline._runtime_warmup(ctx)
        self.assertTrue(meta["performed"])
        self.assertEqual(meta["missing_services_before"], ["cart", "currency"])
        self.assertEqual(meta["duration_s"], 30)
        sb.assert_called_once()
        fb.assert_called_once()

    def test_infra_and_stateful_excluded_from_expected(self):
        # redis(stateful)/collector(infra) 无 otel 边也不算缺失；serving 全覆盖 -> 不预热
        sm = {"frontend": {"otel_name": "frontend"},
              "cart": {"otel_name": "cart"},
              "redis": {"otel_name": "redis"},
              "collector": {"otel_name": "collector"}}
        ctx = _ctx(sm, infra=["collector"], stateful=["redis"])
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=True), \
             mock.patch.object(pipeline.jaeger_collector, "fetch_traces", return_value=[]), \
             mock.patch.object(pipeline.jaeger_collector, "aggregate",
                               return_value=_deps([("frontend", "cart")])), \
             mock.patch.object(pipeline.locust_adapter, "start_background") as sb:
            meta = pipeline._runtime_warmup(ctx)
        self.assertFalse(meta["performed"])
        sb.assert_not_called()

    def test_partial_coverage_only_missing_reported(self):
        # cart 已覆盖，currency/payment/shipping 缺失 -> 仅报缺失三者
        sm = {s: {"otel_name": s} for s in
              ["frontend", "cart", "currency", "payment", "shipping"]}
        ctx = _ctx(sm)
        with mock.patch.object(pipeline.jaeger_collector, "available", return_value=True), \
             mock.patch.object(pipeline.jaeger_collector, "fetch_traces", return_value=[]), \
             mock.patch.object(pipeline.jaeger_collector, "aggregate",
                               return_value=_deps([("frontend", "cart")])), \
             mock.patch.object(pipeline.locust_adapter, "start_background", return_value="p"), \
             mock.patch.object(pipeline.locust_adapter, "finish_background", return_value={}):
            meta = pipeline._runtime_warmup(ctx)
        self.assertTrue(meta["performed"])
        self.assertEqual(meta["missing_services_before"],
                         ["currency", "payment", "shipping"])


if __name__ == "__main__":
    unittest.main()