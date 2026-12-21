"""扩展模块单元测试（RQ3 效率指标 / 受控 mutation / JVM 动作 / 消融矩阵 / Conftest 解析）。

不依赖集群/Neo4j/LLM/外部二进制，全部用桩对象或 mock。
"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pydantic import BaseModel

from evaluation.metrics import efficiency_metrics as em
from benchmarks.mutations import runner as mut
from evaluation.ablations import ablation_runner as ab
from active_verification import action_generator as ag
from experiment_runtime import controller
from experiment_runtime.jvm_injection_adapter import JvmInjectionAdapter
from experiment_runtime.chaosblade_adapter import ChaosBladeAdapter
from analyzers import external_tools


def _rec(i, state, cid="RES-001", target="frontend", cost=100):
    return {"index": i, "experiment_id": f"X-{i}", "action": "NETWORK_DELAY",
            "fault_target": "productcatalogservice", "observe_target": target,
            "contract_id": cid, "state": state, "cost_s": cost, "utility": 0.5}


class TestEfficiencyMetrics(unittest.TestCase):
    def test_dedup_same_defect(self):
        recs = [_rec(0, "VIOLATED"), _rec(1, "VIOLATED"), _rec(2, "COMPLIANT")]
        m = em.efficiency_metrics(recs)
        self.assertEqual(m["n_violated"], 2)
        self.assertEqual(m["n_distinct_defects"], 1)  # 同 (contract, target) 去重

    def test_distinct_targets_count_separately(self):
        recs = [_rec(0, "VIOLATED"), _rec(1, "VIOLATED", target="checkoutservice")]
        self.assertEqual(em.efficiency_metrics(recs)["n_distinct_defects"], 2)

    def test_auc_early_beats_late(self):
        early = em.efficiency_metrics([_rec(0, "VIOLATED"), _rec(1, "COMPLIANT")])
        late = em.efficiency_metrics([_rec(0, "COMPLIANT"), _rec(1, "VIOLATED")])
        self.assertGreater(early["auc"], late["auc"])
        self.assertAlmostEqual(early["auc"], 0.75, places=3)
        self.assertAlmostEqual(late["auc"], 0.25, places=3)

    def test_no_defect_auc_zero(self):
        m = em.efficiency_metrics([_rec(0, "INCONCLUSIVE"), _rec(1, "COMPLIANT")])
        self.assertEqual(m["auc"], 0.0)
        self.assertEqual(m["inconclusive_ratio"], 0.5)
        self.assertIsNone(m["time_to_first_defect_s"])

    def test_budget_extension(self):
        # 预算 4 只用 1 次且首次即发现：剩余区间按末值延伸，AUC=0.875
        m = em.efficiency_metrics([_rec(0, "VIOLATED")], budget_n=4)
        self.assertAlmostEqual(m["auc"], 0.875, places=3)

    def test_load_records_action_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            line = {"experiment": {"experiment_id": "X-0", "action_type": "POD_TERMINATION",
                                   "observe_target": "frontend", "cost_actual": 120},
                    "verdict": {"state": "INCONCLUSIVE"}, "candidate": {}}
            (Path(d) / "experiments.jsonl").write_text(json.dumps(line) + "\n")
            recs = em.load_records(d)
            self.assertEqual(recs[0]["contract_id"], "RES-004")  # 动作回退映射
            self.assertEqual(recs[0]["cost_s"], 120)


class TestMutationOps(unittest.TestCase):
    DOC = {"spec": {"template": {"spec": {"containers": [
        {"name": "server", "readinessProbe": {"httpGet": {"path": "/"}}}]}}}}

    def test_split_path_index(self):
        parts = mut._split_path("spec.template.spec.containers[0].readinessProbe")
        self.assertEqual(parts, ["spec", "template", "spec", "containers", 0, "readinessProbe"])

    def test_set_nested(self):
        import copy
        doc = copy.deepcopy(self.DOC)
        mut._apply_op(doc, {"op": "set", "path": "spec.replicas", "value": 1})
        self.assertEqual(doc["spec"]["replicas"], 1)

    def test_delete_list_element(self):
        import copy
        doc = copy.deepcopy(self.DOC)
        mut._apply_op(doc, {"op": "delete",
                            "path": "spec.template.spec.containers[0].readinessProbe"})
        self.assertNotIn("readinessProbe", doc["spec"]["template"]["spec"]["containers"][0])

    def test_unknown_op_raises(self):
        with self.assertRaises(ValueError):
            mut._apply_op({}, {"op": "patch", "path": "a"})


class TestAblationMatrix(unittest.TestCase):
    def test_variants_complete(self):
        self.assertEqual(len(ab.VARIANTS), 11)
        for v in ("no_cost", "no_inconclusive", "v1_algorithm_only", "v5_agent_dynamic"):
            self.assertIn(v, ab.VARIANTS)

    def test_component_switches(self):
        self.assertEqual(ab._components("v1_algorithm_only"), (True, False, False))
        self.assertEqual(ab._components("v2_agent_only"), (False, True, False))
        self.assertEqual(ab._components("v3_algo_agent"), (True, True, False))
        self.assertEqual(ab._components("v4_algo_dynamic"), (True, False, True))
        self.assertEqual(ab._components("v5_agent_dynamic"), (False, True, True))
        self.assertEqual(ab._components("full"), (True, True, True))
        self.assertEqual(ab._components("no_kg"), (True, True, True))


class TestJvmAction(unittest.TestCase):
    def test_action_tables_cover_jvm(self):
        for a in ("JVM_DELAY", "JVM_EXCEPTION"):
            self.assertIn(a, ag.ACTION_PROVIDES)
            self.assertIn(a, ag.ACTION_COST)
            self.assertIn(a, ag.ACTION_RISK)

    def test_params_contain_matchers(self):
        cfg = SimpleNamespace(safety={"max_fault_duration_s": 180})
        h = SimpleNamespace(jvm_classname="com.example.AdService",
                            jvm_methodname="getAds")
        p = ag._params("JVM_DELAY", h, None, cfg)
        self.assertEqual(p["classname"], "com.example.AdService")
        self.assertEqual(p["methodname"], "getAds")
        self.assertEqual(p["time_ms"], 3000)
        pe = ag._params("JVM_EXCEPTION", h, None, cfg)
        self.assertIn("exception", pe)

    def test_verify_effect_jvm_delay(self):
        base = {"p99_latency_ms": 100}
        during = {"p99_latency_ms": 2500}
        ok, _ = controller._verify_effect("JVM_DELAY", {"time_ms": 3000},
                                          base, during, base, during, {})
        self.assertTrue(ok)
        ok, _ = controller._verify_effect("JVM_DELAY", {"time_ms": 3000},
                                          base, base, base, base, {})
        self.assertFalse(ok)

    def test_verify_effect_jvm_exception(self):
        base = {"error_rate": 0.0}
        during = {"error_rate": 0.3}
        ok, _ = controller._verify_effect("JVM_EXCEPTION", {},
                                          base, during, base, during, {})
        self.assertTrue(ok)
        ok, _ = controller._verify_effect("JVM_EXCEPTION", {},
                                          base, base, base, base, {})
        self.assertFalse(ok)

    def test_build_experiment_spec(self):
        with mock.patch.object(ChaosBladeAdapter, "__init__", lambda self, cfg: None):
            adapter = JvmInjectionAdapter(None)
        params = {"classname": "com.example.AdService", "methodname": "getAds",
                  "time_ms": 3000}
        spec = adapter.build_experiment("JVM_DELAY", "demo", {"app": "adservice"}, params)
        self.assertEqual((spec["scope"], spec["target"], spec["action"]),
                         ("pod", "jvm", "delay"))
        names = {m["name"] for m in spec["matchers"]}
        self.assertTrue({"classname", "methodname", "effect-count", "time"} <= names)
        spec = adapter.build_experiment("JVM_EXCEPTION", "demo", {"app": "adservice"}, params)
        self.assertEqual(spec["action"], "throwCustomException")

    def test_build_experiment_requires_matchers(self):
        with mock.patch.object(ChaosBladeAdapter, "__init__", lambda self, cfg: None):
            adapter = JvmInjectionAdapter(None)
        with self.assertRaises(ValueError):
            adapter.build_experiment("JVM_DELAY", "demo", {}, {})


class TestNetworkEffectClientSide(unittest.TestCase):
    """live-agent-05 X-84707043c3 回归：遥测全负但不变量违例的故障不得误判 INEFFECTIVE。"""

    def test_network_loss_invariant_evidence(self):
        base_ft = {"p99_latency_ms": 10, "error_rate": 0.0, "throughput_rps": 0.5}
        during_ft = {"p99_latency_ms": 10, "error_rate": 0.0, "throughput_rps": 0.41}
        base_ot = {"p99_latency_ms": 10, "error_rate": 0.0, "throughput_rps": 0.5,
                   "invariant_violations": 0}
        during_ot = {"p99_latency_ms": 10, "error_rate": 0.001, "throughput_rps": 0.41,
                     "invariant_violations": 11}
        ok, detail = controller._verify_effect(
            "NETWORK_LOSS", {"percent": 60}, base_ft, during_ft, base_ot, during_ot, {})
        self.assertTrue(ok)
        self.assertIn("invariant violations +11", detail)

    def test_network_loss_no_client_evidence_stays_ineffective(self):
        base = {"p99_latency_ms": 10, "error_rate": 0.0, "throughput_rps": 0.5,
                "invariant_violations": 0}
        during = {"p99_latency_ms": 12, "error_rate": 0.001, "throughput_rps": 0.41,
                  "invariant_violations": 0}
        ok, _ = controller._verify_effect(
            "NETWORK_LOSS", {"percent": 60}, base, during, base, during, {})
        self.assertFalse(ok)

    def test_preexisting_invariants_not_counted(self):
        # 基线已存在的存量违例不能当作本次故障生效证据
        base = {"p99_latency_ms": 10, "error_rate": 0.0, "throughput_rps": 0.5,
                "invariant_violations": 3}
        during = {"p99_latency_ms": 12, "error_rate": 0.001, "throughput_rps": 0.41,
                  "invariant_violations": 3}
        ok, _ = controller._verify_effect(
            "NETWORK_DELAY", {"time_ms": 3000}, base, during, base, during, {})
        self.assertFalse(ok)

    def test_oracle_state_flows_when_effect_verified(self):
        # 生效标记为真后 business_invariant 应出 VIOLATED 而非 INCONCLUSIVE
        from experiment_runtime import oracle_runner as orr
        from common.models import ContractState as CS
        contract = SimpleNamespace(
            oracle={"type": "business_invariant",
                    "metrics": {"invariant_violations":
                                {"slo_key": "global.invariant_violations_max"}}},
            oracle_thresholds=lambda slo: {"invariant_violations": 0})
        slo = {"global": {"invariant_violations_max": 0}}
        obs = {
            "baseline": SimpleNamespace(metrics={"invariant_violations": 0,
                                                 "span_count": 50}),
            "during": SimpleNamespace(metrics={"invariant_violations": 11,
                                               "span_count": 50},
                                      effect_verified=True),
            "recovery": SimpleNamespace(metrics={}, effect_verified=False)}
        v = orr.run_oracle(None, contract,
                           {"observe_target": "paymentservice",
                            "action_type": "NETWORK_LOSS"}, obs, slo, None)
        self.assertEqual(v["state"], CS.VIOLATED.value)


class TestOracleZeroSampleSemantics(unittest.TestCase):
    """零错误样本/缺测不得定罪：无错误样本不能断言吞异常，
    未测量指标存在性不能当作指标缺失。"""

    def _run(self, otype, metrics, thresholds):
        from experiment_runtime import oracle_runner as orr
        contract = SimpleNamespace(
            oracle={"type": otype,
                    "metrics": {m: {"slo_key": f"global.{m}"} for m in thresholds}},
            oracle_thresholds=lambda slo: thresholds)
        slo = {"global": dict(thresholds)}
        obs = {"baseline": SimpleNamespace(metrics={"span_count": 50}),
               "during": SimpleNamespace(metrics=metrics, effect_verified=True),
               "recovery": SimpleNamespace(metrics={}, effect_verified=False)}
        return orr.run_oracle(None, contract,
                              {"observe_target": "checkoutservice",
                               "action_type": "NETWORK_LOSS"}, obs, slo, None)

    def test_error_signal_no_samples_inconclusive(self):
        from common.models import ContractState as CS
        v = self._run("error_signal_presence",
                      {"span_count": 50, "error_count": 0},
                      {"error_signal_detected": True})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)

    def test_error_signal_detected_via_error_spans(self):
        from common.models import ContractState as CS
        v = self._run("error_signal_presence",
                      {"span_count": 50, "error_count": 5},
                      {"error_signal_detected": True})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_metric_presence_unmeasured_inconclusive(self):
        from common.models import ContractState as CS
        v = self._run("metric_presence", {"span_count": 50},
                      {"metric_series_present": True})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)

    def test_metric_presence_measured_absent_violated(self):
        from common.models import ContractState as CS
        v = self._run("metric_presence",
                      {"span_count": 50, "metric_series_present": False},
                      {"metric_series_present": True})
        self.assertEqual(v["state"], CS.VIOLATED.value)


class TestConftestParsing(unittest.TestCase):
    def test_msg_and_metadata_split(self):
        # conftest 将 deny 对象的 msg 提升为 failure.msg，其余键入 metadata
        canned = [{"filename": "frontend.yaml", "failures": [
            {"msg": "container server image has no tag",
             "metadata": {"contract": "DEP-001", "target": "frontend"}}]}]
        cfg = SimpleNamespace(system_id=" boutique",
                              kubernetes=SimpleNamespace(manifest_dir="manifests"))
        proc = SimpleNamespace(stdout=json.dumps(canned))
        with mock.patch.object(external_tools.shutil, "which", return_value="/bin/conftest"), \
                mock.patch.object(external_tools.subprocess, "run", return_value=proc):
            evs = external_tools.run_conftest(cfg, Path(__file__).parent)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].attrs["metadata"]["contract"], "DEP-001")
        self.assertEqual(evs[0].attrs["msg"], "container server image has no tag")
        self.assertEqual(evs[0].kind, "conftest_policy")


class TestInvariantCounting(unittest.TestCase):
    """重复扣款只数 paymentservice 服务端 Charge span；
    客户端+服务端各一条是一次正常扣款的固有形态，不得误判。"""

    def _trace(self, tid, server_charges):
        spans = [{"processID": "p1", "operationName": "hipstershop.CheckoutService/PlaceOrder"},
                 {"processID": "p1", "operationName": "hipstershop.PaymentService/Charge"}]
        spans += [{"processID": "p2", "operationName": "grpc.hipstershop.PaymentService/Charge"}
                  for _ in range(server_charges)]
        return {"traceID": tid,
                "processes": {"p1": {"serviceName": "checkoutservice"},
                              "p2": {"serviceName": "paymentservice"}},
                "spans": spans}

    def test_normal_order_not_violation(self):
        from experiment_runtime import oracle_runner as orr
        traces = [self._trace("t1", 1), self._trace("t2", 1)]
        with mock.patch.object(orr.jaeger, "fetch_traces", return_value=traces):
            m = orr.measure_invariants(None, 0, 100)
        self.assertEqual(m["orders_checked"], 2)
        self.assertEqual(m["invariant_violations"], 0)

    def test_duplicate_server_charge_is_violation(self):
        from experiment_runtime import oracle_runner as orr
        traces = [self._trace("t1", 2), self._trace("t2", 1)]
        with mock.patch.object(orr.jaeger, "fetch_traces", return_value=traces):
            m = orr.measure_invariants(None, 0, 100)
        self.assertEqual(m["invariant_violations"], 1)
        self.assertEqual(m["details"][0]["trace_id"], "t1")


class TestConftestPrecedence(unittest.TestCase):
    """conftest 只读 DESIRED 视图，不得推翻 OBSERVED 权威判定，infra 豁免。"""

    def _ctx(self, coverage, nodes=None):
        from assessment import pipeline  # 延迟导入，避免无关用例承担重依赖
        self.pipeline = pipeline
        contract = SimpleNamespace(id="DEP-001", name="Rolling Update Safety",
                                   severity="high", dimension="deployability")
        evs = [{"evidence_id": "E-1",
                "attrs": {"msg": "container server image has no tag",
                          "metadata": {"contract": "DEP-001", "target": t}}}
               for t in ("frontend", "loadgenerator")]
        graph = SimpleNamespace(
            evidence=lambda kind=None: evs if kind == "conftest_policy" else [],
            service_props=lambda svc: (nodes or {}).get(svc, {}),
            add_finding=lambda f: None, add_hypothesis=lambda h: None)
        return SimpleNamespace(
            graph=graph, contracts=[], contracts_by_id={"DEP-001": contract},
            cfg=SimpleNamespace(system_id="s"), coverage=dict(coverage),
            findings=[], hypotheses=[])

    def _run(self, ctx):
        with mock.patch.object(self.pipeline.graph_analyzer, "analyze", return_value={}), \
                mock.patch.object(self.pipeline.risk_generator, "generate",
                                  return_value=([], [])):
            return self.pipeline.step_deterministic(ctx)

    def test_observed_compliant_not_overridden(self):
        # 回归 live-agent-05：OBSERVED 已判 COMPLIANT，conftest DESIRED deny 不得覆盖
        ctx = self._ctx({("DEP-001", "frontend"): "COMPLIANT"},
                        nodes={"loadgenerator": {"infra": True}})
        meta = self._run(ctx)
        self.assertEqual(meta["conftest"], 0)
        self.assertEqual(meta["conftest_superseded"], 2)
        self.assertEqual(ctx.coverage[("DEP-001", "frontend")], "COMPLIANT")
        self.assertEqual(ctx.findings, [])

    def test_uncovered_pair_still_convicted(self):
        # 自研检查未触及的对，conftest 仍可确定性定罪（非 infra）
        ctx = self._ctx({}, nodes={"loadgenerator": {"infra": True}})
        meta = self._run(ctx)
        self.assertEqual(meta["conftest"], 1)
        self.assertEqual(ctx.coverage[("DEP-001", "frontend")], "VIOLATED")
        self.assertNotIn(("DEP-001", "loadgenerator"), ctx.coverage)

    def test_not_applicable_not_overridden(self):
        ctx = self._ctx({("DEP-001", "frontend"): "NOT_APPLICABLE"},
                        nodes={"loadgenerator": {"infra": True}})
        meta = self._run(ctx)
        self.assertEqual(meta["conftest"], 0)
        self.assertEqual(ctx.coverage[("DEP-001", "frontend")], "NOT_APPLICABLE")


class TestErrorLogOracleSemantics(unittest.TestCase):
    """OBS-002 错误可观测性以错误日志为判据：有错误 span 但零错误日志
    且伴随用户可见损害 = 吞异常 VIOLATED；无佐证（优雅降级不可区分）
    降 INCONCLUSIVE；日志未测量时退回 span 代理不得定罪。"""

    def _run(self, metrics, base_metrics=None):
        from experiment_runtime import oracle_runner as orr
        contract = SimpleNamespace(
            oracle={"type": "error_signal_presence",
                    "metrics": {"error_signal_detected":
                                {"slo_key": "global.error_signal_detected"}}},
            oracle_thresholds=lambda slo: {"error_signal_detected": True})
        obs = {"baseline": SimpleNamespace(
                   metrics={"span_count": 50} | (base_metrics or {})),
               "during": SimpleNamespace(metrics=metrics, effect_verified=True),
               "recovery": SimpleNamespace(metrics={}, effect_verified=False)}
        return orr.run_oracle(None, contract,
                              {"observe_target": "checkoutservice",
                               "action_type": "NETWORK_LOSS"},
                              obs, {"global": {"error_signal_detected": True}}, None)

    def test_errors_without_logs_violated(self):
        from common.models import ContractState as CS
        # 佐证：locust 用户可见失败率增量 > 0.02
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_line_count": 0,
                       "locust_window": {"error_rate": 0.10}})
        self.assertEqual(v["state"], CS.VIOLATED.value)

    def test_errors_with_logs_compliant(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_line_count": 3})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_logs_only_signal_compliant(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 0,
                       "error_log_line_count": 2})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_logs_unmeasured_fallback_proxy(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_exploration_error_log_count_key(self):
        # 只读深挖路径的 error_log_count 键同口径生效（佐证同样必需）
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_count": 0,
                       "locust_window": {"error_rate": 0.10}})
        self.assertEqual(v["state"], CS.VIOLATED.value)

    def test_no_corroboration_inconclusive(self):
        # 优雅降级：错误 span 有/日志无但用户无感 → 不定罪
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_line_count": 0,
                       "locust_window": {"error_rate": 0.0}})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)
        self.assertTrue(any("indistinguishable" in r for r in v["reasons"]))

    def test_invariant_delta_corroborates(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_line_count": 0,
                       "invariant_violations": 2},
                      base_metrics={"invariant_violations": 0})
        self.assertEqual(v["state"], CS.VIOLATED.value)

    def test_preexisting_locust_failures_no_delta(self):
        # 基线已高失败率但无增量 → 无佐证，不定罪
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_count": 5,
                       "error_log_line_count": 0,
                       "locust_window": {"error_rate": 0.10}},
                      base_metrics={"locust_window": {"error_rate": 0.10}})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)


class TestActionContractGate(unittest.TestCase):
    """动作-契约门禁：注入动作必须在契约 verification.actions 内，
    防止网络故障去"确认"优雅终止这类无关契约；只读深挖不受限。"""

    def setUp(self):
        from common.models import Hypothesis
        self.cfg = SimpleNamespace(
            system_id="test",
            safety={"allowed_actions": ["NETWORK_DELAY", "POD_TERMINATION",
                                        "SOURCE_INSPECTION"],
                    "protected_services": ["redis-cart"],
                    "max_fault_duration_s": 180},
            workload={"users": 20})
        self.g = SimpleNamespace(
            services=lambda: ["frontend", "adservice", "redis-cart"],
            service_props=lambda svc: {},
            latest_evidence=lambda *a, **kw: None,
            downstream=lambda svc: ["adservice"] if svc == "frontend" else [])
        self.h = Hypothesis(contract_id="DEP-002", target="frontend",
                            statement="x",
                            missing_evidence=["request_loss_during_termination"])
        self.hyps = {self.h.hypothesis_id: self.h}

    def _contract(self, actions):
        return SimpleNamespace(id="DEP-002", name="Graceful Termination",
                               dimension="deployability", actions=actions,
                               missing_evidence=["request_loss_during_termination"],
                               oracle={"type": "slo_violation"})

    def _norm(self, action, actions=("POD_TERMINATION",)):
        return ag.normalize_proposal(
            {"hypothesis_id": self.h.hypothesis_id, "action_type": action,
             "fault_target": "adservice", "observe_target": "frontend"},
            self.hyps, {"DEP-002": self._contract(list(actions))},
            self.cfg, self.g)

    def test_mismatched_injection_rejected(self):
        # 网络故障不能确认优雅终止契约
        self.assertIsNone(self._norm("NETWORK_DELAY"))

    def test_declared_injection_accepted(self):
        self.assertIsNotNone(self._norm("POD_TERMINATION"))

    def test_readonly_exempt(self):
        # 只读深挖是补证据，即使未被契约声明也不受动作门禁
        # （oracle 需属只读可判定类型，否则被既有 oracle 兼容门禁拒绝）
        c = self._contract(["POD_TERMINATION"])
        c.oracle = {"type": "error_signal_presence"}
        out = ag.normalize_proposal(
            {"hypothesis_id": self.h.hypothesis_id,
             "action_type": "SOURCE_INSPECTION",
             "fault_target": "none", "observe_target": "frontend"},
            self.hyps, {"DEP-002": c}, self.cfg, self.g)
        self.assertIsNotNone(out)

    def test_empty_actions_no_gate(self):
        self.assertIsNotNone(self._norm("NETWORK_DELAY", actions=()))


class TestStarvationGate(unittest.TestCase):
    """样本饥饿重试上限：同假设跨动作累计 3 次零样本/样本不足
    INCONCLUSIVE 后剔除全部候选；其他原因 INCONCLUSIVE 与已定论不计入。"""

    def _sel(self):
        from active_verification.experiment_selector import ExperimentSelector
        from common.models import Budget
        return ExperimentSelector(SimpleNamespace(), Budget(max_wall_time_s=1000))

    def _cand(self, hid="H-1", action="NETWORK_LOSS"):
        return {"hypothesis_id": hid, "action_type": action,
                "fault_target": "currencyservice",
                "observe_target": "currencyservice"}

    def _starve(self, sel, n, hid="H-1"):
        for i in range(n):
            sel.record_outcome(
                self._cand(hid=hid, action=f"ACTION_{i}"),
                {"state": "INCONCLUSIVE",
                 "reasons": ["no error samples in window; "
                             "fault injection needed to confirm"]})

    def test_starved_after_three_attempts(self):
        sel = self._sel()
        self._starve(sel, 3)
        self.assertEqual(sel.filter_starved([self._cand()]), [])

    def test_two_attempts_still_allowed(self):
        sel = self._sel()
        self._starve(sel, 2)
        self.assertEqual(len(sel.filter_starved([self._cand()])), 1)

    def test_other_hypothesis_kept(self):
        sel = self._sel()
        self._starve(sel, 3, hid="H-1")
        self.assertEqual(len(sel.filter_starved([self._cand(hid="H-2")])), 1)

    def test_non_starvation_inconclusive_not_counted(self):
        sel = self._sel()
        for i in range(4):
            sel.record_outcome(self._cand(action=f"A{i}"),
                               {"state": "INCONCLUSIVE",
                                "reasons": ["localization accuracy not measured"]})
        self.assertEqual(len(sel.filter_starved([self._cand()])), 1)

    def test_resolved_outcome_not_counted(self):
        sel = self._sel()
        for st in ("VIOLATED", "COMPLIANT", "VIOLATED"):
            sel.record_outcome(self._cand(), {"state": st, "reasons": []})
        self.assertEqual(len(sel.filter_starved([self._cand()])), 1)

    def test_insufficient_samples_counts(self):
        sel = self._sel()
        for i in range(3):
            sel.record_outcome(self._cand(action=f"A{i}"),
                               {"state": "INCONCLUSIVE",
                                "reasons": ["insufficient samples in fault "
                                            "window (spans=6)"]})
        self.assertEqual(sel.filter_starved([self._cand()]), [])


class TestTrafficGate(unittest.TestCase):
    """零流量门禁：近窗样本近零的注入目标剔除；只读豁免；未知不剔除。"""

    def _cand(self, action="NETWORK_LOSS", ft="adservice", ot="frontend"):
        return {"hypothesis_id": "H-1", "action_type": action,
                "fault_target": ft, "observe_target": ot}

    def _gate(self, samples, cands):
        from assessment import pipeline as pl
        ctx = SimpleNamespace(cfg=SimpleNamespace())
        with mock.patch.object(pl, "_service_recent_samples",
                               side_effect=lambda cfg, svc: samples.get(svc)):
            return pl._traffic_gate(ctx, cands)

    def test_quiet_observe_target_dropped(self):
        out = self._gate({"adservice": 500, "frontend": 0}, [self._cand()])
        self.assertEqual(out, [])

    def test_quiet_fault_target_dropped(self):
        out = self._gate({"adservice": 0, "frontend": 500}, [self._cand()])
        self.assertEqual(out, [])

    def test_busy_targets_kept(self):
        out = self._gate({"adservice": 500, "frontend": 500}, [self._cand()])
        self.assertEqual(len(out), 1)

    def test_unknown_kept(self):
        out = self._gate({}, [self._cand()])
        self.assertEqual(len(out), 1)

    def test_readonly_exempt(self):
        out = self._gate({"adservice": 0},
                         [self._cand(action="LOG_DEEP_DIVE", ft="adservice",
                                     ot="adservice")])
        self.assertEqual(len(out), 1)


class TestAdaptiveFaultDuration(unittest.TestCase):
    """自适应故障窗：低吞吐拉长到 MIN_SAMPLES×1.25 所需时长，
    上限 safety 封顶；吞吐未知/近零/充足保持原值。"""

    def _cfg(self, cap=180):
        return SimpleNamespace(safety={"max_fault_duration_s": cap})

    def _stretch(self, rps, base=90, cap=180):
        with mock.patch.object(controller, "_recent_rps", return_value=rps):
            return controller._stretch_fault_duration(self._cfg(cap),
                                                      "paymentservice", base)

    def test_low_traffic_stretched_to_cap(self):
        self.assertEqual(self._stretch(0.1), 180)

    def test_mid_traffic_exact_need(self):
        # 20×1.25/0.2 = 125s
        self.assertEqual(self._stretch(0.2), 125)

    def test_high_traffic_keeps_base(self):
        self.assertEqual(self._stretch(5.0), 90)

    def test_unknown_keeps_base(self):
        self.assertEqual(self._stretch(None), 90)

    def test_zero_rps_keeps_base(self):
        self.assertEqual(self._stretch(0.0), 90)

    def test_safety_cap_respected(self):
        self.assertEqual(self._stretch(0.1, cap=120), 120)


class TestMapStructured(unittest.TestCase):
    """保序并发批量接口：结果与 prompts 一一对应、单项失败 None、
    并发度 1/不可用退化串行、真实并发压缩墙钟。"""

    def _client(self, concurrency=4):
        from common.llm import LLMClient
        from common.config import Config
        c = LLMClient(Config())
        c.max_concurrency = concurrency
        return c

    def test_order_preserved(self):
        import time as _t
        c = self._client()
        def fake(system, user, schema):
            _t.sleep(0.02)
            return {"echo": user}
        with mock.patch.object(c, "available", return_value=True), \
                mock.patch.object(c, "complete_structured", side_effect=fake):
            out = c.map_structured("s", ["a", "b", "c", "d"], BaseModel)
        self.assertEqual([o["echo"] for o in out], ["a", "b", "c", "d"])

    def test_item_failure_is_none(self):
        c = self._client()
        def fake(system, user, schema):
            return None if user == "b" else {"echo": user}
        with mock.patch.object(c, "available", return_value=True), \
                mock.patch.object(c, "complete_structured", side_effect=fake):
            out = c.map_structured("s", ["a", "b", "c"], BaseModel)
        self.assertIsNone(out[1])
        self.assertEqual(out[0]["echo"], "a")
        self.assertEqual(out[2]["echo"], "c")

    def test_parallel_faster_than_serial(self):
        import time as _t
        c = self._client(concurrency=4)
        def fake(system, user, schema):
            _t.sleep(0.1)
            return {"echo": user}
        with mock.patch.object(c, "available", return_value=True), \
                mock.patch.object(c, "complete_structured", side_effect=fake):
            t0 = _t.time()
            out = c.map_structured("s", [str(i) for i in range(8)], BaseModel)
            dt = _t.time() - t0
        self.assertEqual(len(out), 8)
        self.assertLess(dt, 0.6)   # 串行需 0.8s，4 并发约 0.2s

    def test_serial_degradation(self):
        c = self._client(concurrency=1)
        with mock.patch.object(c, "available", return_value=True), \
                mock.patch.object(c, "complete_structured",
                                  return_value={"ok": 1}) as m:
            out = c.map_structured("s", ["a", "b"], BaseModel)
        self.assertEqual(out, [{"ok": 1}, {"ok": 1}])
        self.assertEqual(m.call_count, 2)

    def test_unavailable_all_none(self):
        c = self._client()
        self.assertEqual(c.map_structured("s", ["a", "b"], BaseModel),
                         [None, None])

    def test_empty_prompts(self):
        self.assertEqual(self._client().map_structured("s", [], BaseModel), [])


class TestRes003AmplificationOnly(unittest.TestCase):
    """RES-003 定罪判据只用请求放大比：error_rate 升高是下游故障的
    正常错误传播，对"重试无界"无诊断力，不得据此定罪。"""

    def _contract(self):
        from contracts.loader import load_contracts
        return next(c for c in load_contracts() if c.id == "RES-003")

    def _run(self, metrics):
        from experiment_runtime import oracle_runner as orr
        obs = {"baseline": SimpleNamespace(metrics={"span_count": 50}),
               "during": SimpleNamespace(metrics=metrics, effect_verified=True),
               "recovery": SimpleNamespace(metrics={})}
        return orr.run_oracle(None, self._contract(),
                              {"observe_target": "frontend",
                               "action_type": "NETWORK_DELAY"},
                              obs, {"global": {"amplification_max": 3.0}}, None)

    def test_error_rate_not_a_criterion(self):
        self.assertNotIn("error_rate", self._contract().oracle["metrics"])

    def test_high_error_rate_low_amplification_compliant(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_rate": 0.06,
                       "request_amplification": 1.2})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_amplification_unmeasured_inconclusive(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "error_rate": 0.06})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)

    def test_real_amplification_violated(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "request_amplification": 4.0})
        self.assertEqual(v["state"], CS.VIOLATED.value)


class TestObs002DownstreamTargets(unittest.TestCase):
    """OBS-002 证伪空间是下游依赖故障：吞异常缺陷只在特定依赖
    故障窗暴露，自故障候选无法覆盖。"""

    def _h(self):
        from common.models import Hypothesis
        return Hypothesis(contract_id="OBS-002", target="checkoutservice",
                          statement="x")

    def test_obs002_in_fault_on_downstream(self):
        self.assertIn("OBS-002", ag.FAULT_ON_DOWNSTREAM)

    def test_downstream_fault_pairs(self):
        g = SimpleNamespace(
            downstream=lambda s: ["emailservice", "paymentservice"],
            service_props=lambda s: {})
        cfg = SimpleNamespace(safety={"protected_services": []})
        pairs = ag._targets(self._h(), "NETWORK_DELAY", g, cfg)
        self.assertEqual(pairs, [("emailservice", "checkoutservice"),
                                 ("paymentservice", "checkoutservice")])

    def test_no_downstream_falls_back_self(self):
        g = SimpleNamespace(downstream=lambda s: [],
                            service_props=lambda s: {})
        cfg = SimpleNamespace(safety={"protected_services": []})
        self.assertEqual(ag._targets(self._h(), "NETWORK_LOSS", g, cfg),
                         [("checkoutservice", "checkoutservice")])

    def test_protected_downstream_excluded(self):
        g = SimpleNamespace(
            downstream=lambda s: ["emailservice", "paymentservice"],
            service_props=lambda s: {})
        cfg = SimpleNamespace(safety={"protected_services": ["emailservice"]})
        self.assertEqual(ag._targets(self._h(), "NETWORK_DELAY", g, cfg),
                         [("paymentservice", "checkoutservice")])


class TestSupplementMeasurements(unittest.TestCase):
    """共享重判前按次要假设契约补测：判定跟着测量走，
    补测失败 = 未测量，不得抛异常中断主流程。"""

    def _obs(self, metrics=None):
        return {"baseline": SimpleNamespace(metrics={}, window=(0.0, 100.0)),
                "during": SimpleNamespace(metrics=metrics if metrics is not None
                                          else {}, window=(100.0, 200.0),
                                          effect_verified=True)}

    def _ctx_x(self):
        return (SimpleNamespace(cfg=None),
                SimpleNamespace(fault_target="emailservice"))

    def test_localization_supplemented(self):
        from assessment import pipeline
        ctx, x = self._ctx_x()
        c2 = SimpleNamespace(oracle={"type": "fault_localization"})
        obs = self._obs()
        with mock.patch.object(pipeline.oracle_runner, "measure_localization",
                               return_value={"localization_accuracy": 0.9}) as m:
            pipeline._supplement_measurements(ctx, c2, x, obs)
        self.assertEqual(obs["during"].metrics["localization_accuracy"], 0.9)
        m.assert_called_once_with(None, "emailservice", 100.0, 200.0)

    def test_already_measured_not_recalled(self):
        from assessment import pipeline
        ctx, x = self._ctx_x()
        c2 = SimpleNamespace(oracle={"type": "fault_localization"})
        obs = self._obs({"localization_accuracy": 0.5})
        with mock.patch.object(pipeline.oracle_runner,
                               "measure_localization") as m:
            pipeline._supplement_measurements(ctx, c2, x, obs)
        m.assert_not_called()
        self.assertEqual(obs["during"].metrics["localization_accuracy"], 0.5)

    def test_invariants_supplemented_with_baseline(self):
        from assessment import pipeline
        ctx, x = self._ctx_x()
        c2 = SimpleNamespace(oracle={"type": "error_signal_presence"})
        obs = self._obs()
        with mock.patch.object(pipeline.oracle_runner, "measure_invariants",
                               return_value={"invariant_violations": 1}) as m:
            pipeline._supplement_measurements(ctx, c2, x, obs)
        self.assertEqual(obs["during"].metrics["invariant_violations"], 1)
        self.assertEqual(obs["baseline"].metrics["invariant_violations"], 1)
        self.assertEqual(m.call_count, 2)

    def test_measurement_failure_swallowed(self):
        from assessment import pipeline
        ctx, x = self._ctx_x()
        c2 = SimpleNamespace(oracle={"type": "fault_localization"})
        obs = self._obs()
        with mock.patch.object(pipeline.oracle_runner, "measure_localization",
                               side_effect=RuntimeError("jaeger down")):
            pipeline._supplement_measurements(ctx, c2, x, obs)
        self.assertNotIn("localization_accuracy", obs["during"].metrics)


class TestScenarioScopedCompliance(unittest.TestCase):
    """共享 COMPLIANT 只排除该故障场景的风险：次要假设降权保持开放，
    不得关闭（缺陷可能藏在另一故障窗）；主假设判定不受影响。"""

    def _ctx(self, tmp, downs=("emailservice",), primary_cid="RES-001"):
        from assessment import pipeline
        from common.models import Hypothesis
        from active_verification.feedback_updater import FeedbackUpdater
        h = Hypothesis(contract_id=primary_cid, target="checkoutservice",
                       statement="primary")
        h2 = Hypothesis(contract_id="OBS-002", target="checkoutservice",
                        statement="secondary", weight=0.8)
        graph = SimpleNamespace(
            add_experiment=lambda x: None, update_hypothesis=lambda h: None,
            add_evidence=lambda e: None, experiments=lambda: [],
            service_props=lambda s: {},
            downstream=lambda s: list(downs))
        x = SimpleNamespace(
            experiment_id="X-1", fault_target="emailservice",
            observe_target="checkoutservice", cost_actual=100,
            to_dict=lambda: {"experiment_id": "X-1",
                             "action_type": "NETWORK_DELAY",
                             "fault_target": "emailservice",
                             "observe_target": "checkoutservice",
                             "hypothesis_id": h.hypothesis_id})
        obs = {"baseline": SimpleNamespace(metrics={}, window=(0.0, 100.0)),
               "during": SimpleNamespace(metrics={"span_count": 50},
                                         effect_verified=True,
                                         window=(100.0, 200.0)),
               "recovery": SimpleNamespace(metrics={})}
        verdict = {"state": "COMPLIANT", "violated": False, "sufficient": True,
                   "reasons": [], "comparisons": [], "oracle_type": "slo_violation"}
        ctx = SimpleNamespace(
            cfg=SimpleNamespace(safety={"protected_services": []}),
            slo={}, safety=SimpleNamespace(),
            run_dir=Path(tmp), hypotheses=[h, h2],
            contracts_by_id={
                primary_cid: SimpleNamespace(
                    id=primary_cid, oracle={"type": "slo_violation"},
                    actions=["NETWORK_DELAY"]),
                "OBS-002": SimpleNamespace(
                    id="OBS-002",
                    oracle={"type": "error_signal_presence"},
                    actions=["NETWORK_DELAY", "NETWORK_LOSS"])},
            planner=SimpleNamespace(plan=lambda cand, hh, c, slo: x),
            graph=graph,
            selector=SimpleNamespace(record_attempt=lambda c: None,
                                     record_outcome=lambda c, v: None),
            llm=SimpleNamespace(tokens_used=0),
            feedback=FeedbackUpdater(graph),
            coverage={}, analyses=[], pending_proposals=[],
            analyst=SimpleNamespace(analyze=lambda *a: {"explanation": "x"}),
            budget=SimpleNamespace(consume=lambda *a, **k: None),
            iterations=0)
        candidate = {"hypothesis_id": h.hypothesis_id,
                     "action_type": "NETWORK_DELAY",
                     "fault_target": "emailservice",
                     "observe_target": "checkoutservice",
                     "contract_id": primary_cid, "estimated_cost": 100,
                     "provides": []}
        return pipeline, ctx, candidate, h, h2, obs, verdict

    def _execute(self, h2_verdict, downs=("emailservice",),
                 primary_cid="RES-001"):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline, ctx, cand, h, h2, obs, verdict = self._ctx(
                tmp, downs=downs, primary_cid=primary_cid)
            with mock.patch.object(pipeline.controller, "execute_controlled",
                                   return_value=(obs, verdict)), \
                    mock.patch.object(pipeline.oracle_runner, "run_oracle",
                                      return_value=h2_verdict), \
                    mock.patch.object(pipeline.oracle_runner,
                                      "measure_invariants",
                                      return_value={"invariant_violations": 0}):
                pipeline.step_execute(ctx, cand)
            return h, h2

    def test_shared_compliant_keeps_open_and_halves_weight(self):
        from common.models import ContractState as CS
        h, h2 = self._execute({"state": CS.COMPLIANT.value, "violated": False,
                               "sufficient": True, "reasons": [],
                               "comparisons": [],
                               "oracle_type": "error_signal_presence"})
        self.assertEqual(h.status, CS.COMPLIANT.value)      # 主假设正常关闭
        self.assertEqual(h2.status, CS.RISK_UNCONFIRMED.value)
        self.assertEqual(h2.weight, 0.4)

    def test_shared_violated_still_closes(self):
        from common.models import ContractState as CS
        h, h2 = self._execute({"state": CS.VIOLATED.value, "violated": True,
                               "sufficient": True, "reasons": [],
                               "comparisons": [],
                               "oracle_type": "error_signal_presence"})
        self.assertEqual(h2.status, CS.VIOLATED.value)
        self.assertEqual(h2.weight, 0.8)

    def test_shared_inconclusive_weight_unchanged(self):
        from common.models import ContractState as CS
        h, h2 = self._execute({"state": CS.INCONCLUSIVE.value, "violated": False,
                               "sufficient": False, "reasons": ["x"],
                               "comparisons": [],
                               "oracle_type": "error_signal_presence"})
        self.assertEqual(h2.status, CS.INCONCLUSIVE.value)
        self.assertEqual(h2.weight, 0.8)

    def test_primary_compliant_untested_scenario_stays_open(self):
        # 主假设 COMPLIANT 但尚有未测下游故障场景 → 不关闭
        from common.models import ContractState as CS
        h, h2 = self._execute(
            {"state": CS.COMPLIANT.value, "violated": False,
             "sufficient": True, "reasons": [], "comparisons": [],
             "oracle_type": "error_signal_presence"},
            downs=("emailservice", "paymentservice"))
        self.assertEqual(h.status, CS.RISK_UNCONFIRMED.value)
        self.assertEqual(h.weight, 0.5)

    def test_primary_compliant_all_scenarios_tested_closes(self):
        from common.models import ContractState as CS
        h, h2 = self._execute(
            {"state": CS.COMPLIANT.value, "violated": False,
             "sufficient": True, "reasons": [], "comparisons": [],
             "oracle_type": "error_signal_presence"},
            downs=("emailservice",))
        self.assertEqual(h.status, CS.COMPLIANT.value)

    def test_primary_non_downstream_contract_closes(self):
        # 非 FAULT_ON_DOWNSTREAM 契约（自故障语义）主 COMPLIANT 正常关闭
        from common.models import ContractState as CS
        h, h2 = self._execute(
            {"state": CS.COMPLIANT.value, "violated": False,
             "sufficient": True, "reasons": [], "comparisons": [],
             "oracle_type": "error_signal_presence"},
            downs=("emailservice", "paymentservice"), primary_cid="OBS-001")
        self.assertEqual(h.status, CS.COMPLIANT.value)


class TestScalingGain(unittest.TestCase):
    """扩容增益仅在副本数变化时可测：无扩容的负载变化不得定罪 SCA-004。"""

    def test_replicas_unchanged_unmeasurable(self):
        self.assertIsNone(controller._scaling_gain(10.0, 9.64, 1, 1))

    def test_near_zero_baseline_unmeasurable(self):
        self.assertIsNone(controller._scaling_gain(0.0, 5.0, 1, 2))

    def test_scaled_gain_measured(self):
        self.assertEqual(controller._scaling_gain(10.0, 18.0, 1, 2), 1.8)

    def test_scaled_no_gain_measured_zero(self):
        self.assertEqual(controller._scaling_gain(10.0, 0.0, 1, 2), 0.0)


class TestLoadVariationScaleOut(unittest.TestCase):
    """scaling_target 契约的 LOAD_VARIATION 须真实扩容并恢复；
    其他契约不扩容；副本未变时增益不可测且 effect_verified=False。"""

    def _run(self, otype, pods_before, pods_after):
        cfg = SimpleNamespace(workload={"users": 20}, system_id="test")
        graph = SimpleNamespace(add_observation=lambda o: None,
                                update_experiment=lambda e: None)
        x = SimpleNamespace(experiment_id="X-l", observe_target="frontend",
                            fault_target="frontend", action_type="LOAD_VARIATION",
                            params={"duration_s": 1}, status="", started_at=0.0,
                            notes="")
        c = SimpleNamespace(oracle={"type": otype})
        pods = iter([pods_before, pods_after])
        with mock.patch.object(controller.recovery_manager, "pod_inventory",
                               side_effect=lambda cfg, s: next(pods)), \
                mock.patch.object(controller.recovery_manager,
                                  "scale_deployment", return_value=True) as mscale, \
                mock.patch.object(controller.recovery_manager,
                                  "wait_deployment_ready", return_value=(True, 1.0)), \
                mock.patch.object(controller.locust_adapter, "start_background",
                                  return_value=object()), \
                mock.patch.object(controller.locust_adapter, "finish_background",
                                  return_value={"csv_prefix": "x"}), \
                mock.patch.object(controller.locust_adapter,
                                  "window_failure_rate", return_value={}), \
                mock.patch.object(controller, "_window_metrics",
                                  side_effect=[{"throughput_rps": 10.0},
                                               {"throughput_rps": 18.0}]), \
                mock.patch.object(controller, "BASELINE_S", 0), \
                mock.patch.object(controller.time, "sleep"), \
                mock.patch.object(controller.oracle_runner, "run_oracle",
                                  return_value={"state": "COMPLIANT"}):
            obs, _ = controller._load_variation(cfg, graph, x, c, {}, None)
        return obs, mscale

    def test_scaling_contract_scales_out_and_restores(self):
        obs, mscale = self._run("scaling_target", {"p1"}, {"p1", "p2"})
        self.assertEqual([c.args[1:] for c in mscale.call_args_list],
                         [("frontend", 2), ("frontend", 1)])
        self.assertEqual(obs["during"].metrics["throughput_gain_ratio"], 1.8)
        self.assertTrue(obs["during"].effect_verified)

    def test_non_scaling_contract_no_scale(self):
        obs, mscale = self._run("slo_violation", {"p1"}, {"p1"})
        mscale.assert_not_called()
        self.assertIsNone(obs["during"].metrics["throughput_gain_ratio"])
        self.assertTrue(obs["during"].effect_verified)

    def test_scaling_pods_unchanged_unmeasurable(self):
        obs, mscale = self._run("scaling_target", {"p1"}, {"p1"})
        self.assertIsNone(obs["during"].metrics["throughput_gain_ratio"])
        self.assertFalse(obs["during"].effect_verified)
        # 即使副本未变，扩容补丁也必须回滚
        self.assertEqual(mscale.call_args_list[-1].args[1:], ("frontend", 1))


class TestMetricPresenceTrafficAware(unittest.TestCase):
    """OBS-003 指标存在性须流量感知：安静窗口 = 未测量，
    有流量却无 RED 序列才判缺失。"""

    def _run(self, span_count, red, available=True):
        cfg = SimpleNamespace(runtime=SimpleNamespace(jaeger_url="http://j"),
                              system_id="test")
        graph = SimpleNamespace(add_observation=lambda o: None,
                                update_experiment=lambda e: None)
        x = SimpleNamespace(experiment_id="X-t", observe_target="paymentservice",
                            action_type="OBSERVATION_ONLY", params={},
                            status="", started_at=0.0, notes="")
        c = SimpleNamespace(oracle={"type": "metric_presence"})
        with mock.patch.object(controller, "_window_metrics",
                               return_value={"span_count": span_count}), \
                mock.patch.object(controller.prom, "available",
                                  return_value=available), \
                mock.patch.object(controller.prom, "service_red",
                                  return_value=red) as mred, \
                mock.patch.object(controller.oracle_runner,
                                  "measure_error_logs", return_value=0), \
                mock.patch.object(controller.oracle_runner, "run_oracle",
                                  return_value={"state": "INCONCLUSIVE"}):
            obs, _ = controller._observation_only(cfg, graph, x, c, {}, None)
        if available:
            self.assertEqual(mred.call_args.kwargs.get("window"), "600s")
        return obs["during"].metrics

    def test_requests_present_true(self):
        m = self._run(0, {"request_count": 5})
        self.assertIs(m["metric_series_present"], True)
        self.assertEqual(m["metric_series_source"], "span_derived")

    def test_traffic_without_series_false(self):
        m = self._run(50, {"request_count": 0})
        self.assertIs(m["metric_series_present"], False)
        self.assertEqual(m["metric_series_source"], "span_derived")

    def test_quiet_window_unmeasured(self):
        m = self._run(0, {"request_count": 0})
        self.assertNotIn("metric_series_present", m)

    def test_prom_unavailable_unmeasured(self):
        m = self._run(50, {}, available=False)
        self.assertNotIn("metric_series_present", m)


class TestPromQueryEmptyNoAbsence(unittest.TestCase):
    """空 PromQL 结果不宣称指标缺失：安静窗口与错误查询不可区分。"""

    def _tools(self):
        from experiment_runtime.exploration_tools import ExplorationTools
        cfg = SimpleNamespace(system_id="test",
                              runtime=SimpleNamespace(prometheus_url="http://p"))
        graph = SimpleNamespace(add_evidence=lambda e: None)
        return ExplorationTools(cfg, graph)

    def _resp(self, series):
        r = SimpleNamespace(raise_for_status=lambda: None,
                            json=lambda: {"status": "success",
                                          "data": {"result": series}})
        return r

    def test_empty_series_no_absence_claim(self):
        t = self._tools()
        with mock.patch("requests.get", return_value=self._resp([])):
            out = t.call("prom_query", {"promql": "up", "window_s": 600})
        self.assertTrue(out["ok"])
        self.assertNotIn("metric_series_present", out["metrics"])
        self.assertEqual(out["metrics"]["series_count"], 0)

    def test_nonempty_series_present_true(self):
        t = self._tools()
        series = [{"metric": {"service_name": "x"}, "values": [[1, "1"]]}]
        with mock.patch("requests.get", return_value=self._resp(series)):
            out = t.call("prom_query", {"promql": "up", "window_s": 600})
        self.assertIs(out["metrics"]["metric_series_present"], True)
        self.assertEqual(out["metrics"]["metric_series_source"], "promql")

    def test_spanmetrics_promql_tagged_span_derived(self):
        t = self._tools()
        series = [{"metric": {"service_name": "x"}, "values": [[1, "1"]]}]
        with mock.patch("requests.get", return_value=self._resp(series)):
            out = t.call("prom_query", {
                "promql": 'traces_span_metrics_calls_total{service_name="x"}',
                "window_s": 600})
        self.assertEqual(out["metrics"]["metric_series_source"], "span_derived")


class TestMetricPresenceSpanDerivedGuard(unittest.TestCase):
    """A3 防伪：span 派生 RED 的"存在"不能证明服务自身暴露 metrics，
    COMPLIANT 须降为 INCONCLUSIVE；缺失定罪路径不受影响。"""

    def _run(self, metrics):
        from experiment_runtime import oracle_runner as orr
        contract = SimpleNamespace(
            oracle={"type": "metric_presence",
                    "metrics": {"metric_series_present":
                                {"slo_key": "global.metric_series_present"}}},
            oracle_thresholds=lambda slo: {"metric_series_present": True})
        obs = {"baseline": SimpleNamespace(metrics={"span_count": 50}),
               "during": SimpleNamespace(metrics=metrics, effect_verified=True),
               "recovery": SimpleNamespace(metrics={}, effect_verified=False)}
        return orr.run_oracle(None, contract,
                              {"observe_target": "checkoutservice",
                               "action_type": "OBSERVATION_ONLY"}, obs,
                              {"global": {"metric_series_present": True}}, None)

    def test_span_derived_present_inconclusive(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "metric_series_present": True,
                       "metric_series_source": "span_derived"})
        self.assertEqual(v["state"], CS.INCONCLUSIVE.value)

    def test_span_derived_absent_still_violated(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "metric_series_present": False,
                       "metric_series_source": "span_derived"})
        self.assertEqual(v["state"], CS.VIOLATED.value)

    def test_unattributed_present_compliant(self):
        from common.models import ContractState as CS
        v = self._run({"span_count": 50, "metric_series_present": True})
        self.assertEqual(v["state"], CS.COMPLIANT.value)

    def test_aggregate_propagates_source(self):
        from experiment_runtime.exploration_runner import _aggregate
        agg = {}
        _aggregate(agg, {"metric_series_present": True,
                         "metric_series_source": "span_derived"})
        self.assertEqual(agg["metric_series_source"], "span_derived")
        # 后续缺失测量不得覆盖已确立"存在"的来源
        _aggregate(agg, {"metric_series_present": False,
                         "metric_series_source": "promql"})
        self.assertIs(agg["metric_series_present"], True)
        self.assertEqual(agg["metric_series_source"], "span_derived")


if __name__ == "__main__":
    unittest.main()