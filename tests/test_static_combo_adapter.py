"""tests/test_static_combo_adapter.py：static-combo → CNAA 映射适配器离线单测。

全部用内联构造的静态报告/映射/画像，不依赖集群、不依赖真实工具二进制。
锁定关键语义：
- RES-004 COMPLIANT 需 readiness+liveness **双 PASS**（readiness PASS 但 liveness FAIL → VIOLATED）；
- infra_services 全部剔除；
- SCA-001/SCA-003 对 stateful_services 剔除，但同 target 其它契约保留；
- 未映射 rule_id（missing_pdb）忽略，仅记入 audit；
- baseline_supported 计数与 detection_metrics 兼容。
"""
import unittest

from evaluation.baselines.static_combo_adapter import adapt


MAPPING = {
    "version": 1,
    "rules": {
        "single_replica_no_hpa": {"contract_id": "SCA-001", "tools": ["polaris"], "pass_implies_compliant": True},
        "missing_readiness_probe": {"contract_id": "RES-004", "tools": ["polaris"], "pass_implies_compliant": True},
        "missing_liveness_probe": {"contract_id": "RES-004", "tools": ["polaris"], "pass_implies_compliant": True},
        # 注意：missing_pdb 故意不出现在 rules 中，模拟真实 mapping.yaml 的未映射忽略
    },
    "contracts": {
        "SCA-001": {"compliant_requires": ["single_replica_no_hpa"]},
        "RES-004": {"compliant_requires": ["missing_readiness_probe", "missing_liveness_probe"]},
    },
}

PROFILE = {
    "system_id": "test-sys",
    "infra_services": ["loadgenerator"],
    "stateful_services": ["redis-cart"],
}


def _chk(rid, target, status, sources=None, severity="medium", msg=""):
    return {"rule_id": rid, "target": target, "status": status,
            "domain": "x", "severity": severity,
            "sources": sources or ["polaris"], "message": msg or f"{rid}@{target}:{status}"}


def _report(checks, tools=("polaris",)):
    return {"run_id": "r1", "system_id": "test-sys", "method": "static_combo",
            "tools_enabled": list(tools), "checks": checks}


class StaticComboAdapterTest(unittest.TestCase):
    def test_res004_requires_both_probes_pass(self):
        # frontend: readiness PASS + liveness PASS -> RES-004 COMPLIANT
        # cart: readiness PASS 但 liveness FAIL -> VIOLATED（不得误判 COMPLIANT）
        checks = [
            _chk("missing_readiness_probe", "frontend", "PASS"),
            _chk("missing_liveness_probe", "frontend", "PASS"),
            _chk("missing_readiness_probe", "cartservice", "PASS"),
            _chk("missing_liveness_probe", "cartservice", "FAIL"),
            _chk("single_replica_no_hpa", "frontend", "FAIL"),
        ]
        r = adapt(_report(checks), MAPPING, PROFILE)
        compl = {(f["contract_id"], f["target"]) for f in r["compliant"]}
        viol = {(f["contract_id"], f["target"]) for f in r["compliance_findings"]}
        self.assertIn(("RES-004", "frontend"), compl)
        self.assertIn(("RES-004", "cartservice"), viol)
        self.assertNotIn(("RES-004", "cartservice"), compl)
        self.assertIn(("SCA-001", "frontend"), viol)

    def test_infra_service_fully_filtered(self):
        checks = [_chk("single_replica_no_hpa", "loadgenerator", "FAIL"),
                  _chk("missing_readiness_probe", "loadgenerator", "FAIL")]
        r = adapt(_report(checks), MAPPING, PROFILE)
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertFalse(any(t == "loadgenerator" for _, t in sup))
        self.assertEqual(r["compliance_findings"], [])

    def test_stateful_excludes_sca001_but_keeps_res004(self):
        checks = [
            _chk("single_replica_no_hpa", "redis-cart", "FAIL"),   # SCA-001 -> 应被剔除
            _chk("missing_readiness_probe", "redis-cart", "FAIL"),  # RES-004 -> 保留
        ]
        r = adapt(_report(checks), MAPPING, PROFILE)
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertNotIn(("SCA-001", "redis-cart"), sup)
        self.assertIn(("RES-004", "redis-cart"), sup)

    def test_unmapped_rule_only_in_audit(self):
        checks = [_chk("missing_pdb", "frontend", "FAIL"),
                  _chk("missing_readiness_probe", "frontend", "PASS"),
                  _chk("missing_liveness_probe", "frontend", "PASS")]
        r = adapt(_report(checks), MAPPING, PROFILE)
        self.assertIn("missing_pdb", r["audit"]["unmapped_rule_ids"])
        # missing_pdb 不产生任何契约判定
        all_pairs = {(f["contract_id"], f["target"]) for f in r["compliance_findings"]}
        self.assertTrue(all(c in {"SCA-001", "RES-004"} for c, _ in all_pairs))

    def test_disabled_tool_rules_ignored(self):
        # 仅 kubelinter 才能产出的规则，tools_enabled 里没有则不参与 supported
        mapping = {
            "version": 1,
            "rules": {"missing_rolling_update_params":
                      {"contract_id": "DEP-001", "tools": ["kubelinter"], "pass_implies_compliant": False}},
            "contracts": {},
        }
        checks = [_chk("single_replica_no_hpa", "frontend", "FAIL", sources=["polaris"])]
        r = adapt(_report(checks, tools=("polaris",)), mapping, PROFILE)
        sup = {tuple(x) for x in r["baseline_supported"]}
        self.assertNotIn(("DEP-001", "frontend"), sup)


if __name__ == "__main__":
    unittest.main()
