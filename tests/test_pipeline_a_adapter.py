"""tests/test_pipeline_a_adapter.py：pipeline-a → CNAA 映射适配器离线单测。

全部用内联构造的中立报告/画像 + 真实冻结映射表（pipeline_a_mapping.yaml），
不依赖集群、不依赖真实 run。锁定关键语义：
- SCA-002：四项资源控制全 PASS → COMPLIANT；任一 FAIL → VIOLATED（静态）；
- RES-004/DEP-001：探针/滚动更新 FAIL → VIOLATED；仅 PASS 不判 COMPLIANT
  （部分证据，缺副本数，不猜测）；
- pod-kill MEASURED：recovery breach → VIOLATED（runtime）；无 breach →
  COMPLIANT（恢复时长=oracle 原口径，测量等价披露）；
- network-delay/loss：入口 SLO breach → RES-005 VIOLATED target=observe；
  无 breach 不判 COMPLIANT（单依赖测试弱断言）；
- INEFFECTIVE/未生效：无信号不定罪，但计 baseline_supported；
- 同 (contract,target) 动态判定（V/C）优先于静态，静态仅补位无动态
  测量的对，只出一条；
- infra_services 剔除；未映射控制项仅入 audit；
- MicroRes r 仅 profiling，不影响任何判定。
"""
import unittest
from pathlib import Path

from evaluation.baselines.pipeline_a_adapter import adapt, load_mapping

MAPPING = load_mapping(Path(__file__).resolve().parents[1]
                       / "evaluation" / "baselines" / "pipeline_a_mapping.yaml")

PROFILE = {
    "system_id": "test-sys",
    "infra_services": ["loadgenerator"],
    "stateful_services": ["redis-cart"],
}

RES_CTRLS = ["Ensure CPU requests are set", "Ensure CPU limits are set",
            "Ensure memory requests are set", "Ensure memory limits are set"]


def _chk(name, target, status, kind="Deployment"):
    return {"control_name": name, "target": target, "status": status, "kind": kind}


def _static(checks):
    return {"run_id": "t", "method": "kubescape", "system_id": "test-sys",
            "checks": checks}


def _exp(service, fault, state="MEASURED", observe=None, recovery_breach=False,
         recovery_timeout=False, err_breach=False, p99_breach=False,
         effect=True, microres_r=None):
    return {"service": service, "fault_type": fault, "state": state,
            "observe": observe or service, "effect_verified": effect,
            "injected": effect, "recovery_s": 20.0,
            "recovery_time_breach": recovery_breach,
            "recovery_timeout": recovery_timeout,
            "slo_breach_observe": {"available": True,
                                   "error_rate_breach": err_breach,
                                   "p99_breach": p99_breach},
            "microres_r": microres_r}


def _dyn(exps):
    return {"run_id": "t", "method": "pipeline-a", "system_id": "test-sys",
            "experiments": exps}


def _pairs(report, state=None):
    out = []
    for bucket in ("compliance_findings", "validated_runtime_findings", "compliant"):
        for f in report[bucket]:
            if state is None or f["state"] == state:
                out.append((f["contract_id"], f["target"], bucket))
    return out


class TestPipelineAAdapter(unittest.TestCase):
    def test_sca002_all_pass_compliant(self):
        rep = adapt(_dyn([]), _static([_chk(c, "svc-a", "PASS") for c in RES_CTRLS]),
                    MAPPING, PROFILE)
        self.assertIn(("SCA-002", "svc-a", "compliant"), _pairs(rep))
        self.assertEqual(rep["audit"]["violated"], 0)

    def test_sca002_one_fail_violated(self):
        checks = [_chk(c, "svc-a", "PASS") for c in RES_CTRLS]
        checks[0] = _chk(RES_CTRLS[0], "svc-a", "FAIL")
        rep = adapt(_dyn([]), _static(checks), MAPPING, PROFILE)
        self.assertIn(("SCA-002", "svc-a", "compliance_findings"), _pairs(rep))
        self.assertNotIn(("SCA-002", "svc-a", "compliant"), _pairs(rep))

    def test_probe_fail_violated_pass_not_compliant(self):
        rep = adapt(_dyn([]),
                    _static([_chk("Configured readiness probe", "svc-a", "FAIL"),
                             _chk("Configured liveness probe", "svc-b", "PASS")]),
                    MAPPING, PROFILE)
        self.assertIn(("RES-004", "svc-a", "compliance_findings"), _pairs(rep))
        # svc-b 仅探针 PASS（缺副本证据）→ 不判 COMPLIANT
        self.assertNotIn(("RES-004", "svc-b", "compliant"), _pairs(rep))

    def test_podkill_breach_violated_runtime(self):
        rep = adapt(_dyn([_exp("svc-a", "pod-kill", recovery_breach=True)]),
                    None, MAPPING, PROFILE)
        self.assertIn(("RES-004", "svc-a", "validated_runtime_findings"), _pairs(rep))

    def test_podkill_no_breach_compliant(self):
        rep = adapt(_dyn([_exp("svc-a", "pod-kill")]), None, MAPPING, PROFILE)
        self.assertIn(("RES-004", "svc-a", "compliant"), _pairs(rep))

    def test_podkill_ineffective_no_verdict_but_supported(self):
        rep = adapt(_dyn([_exp("svc-a", "pod-kill", state="INEFFECTIVE", effect=False)]),
                    None, MAPPING, PROFILE)
        self.assertEqual(_pairs(rep), [])
        self.assertIn(["RES-004", "svc-a"], rep["baseline_supported"])

    def test_network_breach_res005_target_observe(self):
        rep = adapt(_dyn([_exp("dep-svc", "network-loss", observe="frontend",
                               err_breach=True)]), None, MAPPING, PROFILE)
        self.assertIn(("RES-005", "frontend", "validated_runtime_findings"), _pairs(rep))

    def test_network_no_breach_not_compliant(self):
        rep = adapt(_dyn([_exp("dep-svc", "network-delay", observe="frontend")]),
                    None, MAPPING, PROFILE)
        self.assertEqual(_pairs(rep), [])
        self.assertIn(["RES-005", "frontend"], rep["baseline_supported"])

    def test_dynamic_violated_overrides_static_single_finding(self):
        rep = adapt(_dyn([_exp("svc-a", "pod-kill", recovery_breach=True)]),
                    _static([_chk("Configured readiness probe", "svc-a", "FAIL")]),
                    MAPPING, PROFILE)
        hits = [p for p in _pairs(rep) if p[:2] == ("RES-004", "svc-a")]
        self.assertEqual(hits, [("RES-004", "svc-a", "validated_runtime_findings")])

    def test_dynamic_compliant_not_overridden_by_static_fail(self):
        # 回归：pod-kill 已测得恢复合规（oracle 原口径），探针 FAIL 只是
        # 部分静态证据，不得推翻动态 COMPLIANT（otel 全量首裁 19 FP 根因）。
        rep = adapt(_dyn([_exp("svc-a", "pod-kill")]),
                    _static([_chk("Configured liveness probe", "svc-a", "FAIL"),
                             _chk("Configured readiness probe", "svc-a", "FAIL")]),
                    MAPPING, PROFILE)
        hits = [p for p in _pairs(rep) if p[:2] == ("RES-004", "svc-a")]
        self.assertEqual(hits, [("RES-004", "svc-a", "compliant")])

    def test_static_fail_still_convicts_unmeasured_pair(self):
        # 补位语义保留：无动态测量（INEFFECTIVE）时静态 FAIL 仍定罪。
        rep = adapt(_dyn([_exp("svc-a", "pod-kill", state="INEFFECTIVE", effect=False)]),
                    _static([_chk("Configured readiness probe", "svc-a", "FAIL")]),
                    MAPPING, PROFILE)
        self.assertIn(("RES-004", "svc-a", "compliance_findings"), _pairs(rep))

    def test_infra_filtered(self):
        rep = adapt(_dyn([_exp("loadgenerator", "pod-kill", recovery_breach=True)]),
                    _static([_chk(RES_CTRLS[0], "loadgenerator", "FAIL")]),
                    MAPPING, PROFILE)
        self.assertEqual(_pairs(rep), [])
        self.assertEqual(rep["baseline_supported"], [])

    def test_unmapped_control_audit_only(self):
        rep = adapt(_dyn([]),
                    _static([_chk("K8s common labels usage", "svc-a", "FAIL")]),
                    MAPPING, PROFILE)
        self.assertEqual(_pairs(rep), [])
        self.assertIn("K8s common labels usage", rep["audit"]["unmapped_static_controls"])

    def test_microres_profiling_only(self):
        rep = adapt(_dyn([_exp("svc-a", "pod-kill", microres_r=1e-300)]),
                    None, MAPPING, PROFILE)
        self.assertIn(("RES-004", "svc-a", "compliant"), _pairs(rep))
        self.assertEqual(rep["audit"]["microres_profiling"]["n"], 1)


if __name__ == "__main__":
    unittest.main()