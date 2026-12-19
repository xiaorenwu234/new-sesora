import json
from unittest.mock import patch

import pytest
import yaml

from assessment import pipeline
from common.config import Config


def schema(version, *, required=False):
    return {"version": version, "operations": {
        "read": {
            "inputs": {"id": {"type": "string", "required": required}},
            "outputs": {"value": {"type": "string", "required": True}},
            "errors": ["missing"],
        },
    }}


def decision(effect, *, context="same-tenant"):
    return {"decisions": [{"subject": "viewer", "operation": "delete", "resource": "orders",
                           "context": context, "decision": effect}]}


@pytest.mark.parametrize(
    "candidate,effective,states,detail",
    [
        (schema("v2"), decision("deny"), ("COMPLIANT", "COMPLIANT"), (None, None)),
        (schema("v2", required=True), decision("allow"), ("VIOLATED", "VIOLATED"),
         ("made input id required", "unexpected allow")),
        ({"version": "v2", "operations": {}}, decision("allow", context="other-tenant"),
         ("VIOLATED", "INCONCLUSIVE"), ("removed operation read", "missing effective decision")),
        (None, {"decisions": []}, ("INCONCLUSIVE", "INCONCLUSIVE"),
         ("missing candidate snapshot", "missing effective decision")),
        ({"operations": {}}, {"decisions": decision("deny")["decisions"] * 2},
         ("INCONCLUSIVE", "INCONCLUSIVE"), ("expected version", "duplicate decision")),
    ],
)
def test_interface_assessment(tmp_path, monkeypatch, candidate, effective, states, detail):
    cfg = Config.load()
    cfg["output_dir"] = str(tmp_path)
    cfg["source"]["repo_path"] = str(tmp_path)
    profile = {
        "service_mapping": {"orders": {}, "unconfigured": {}},
        "interface_checks": {"orders": {"orders-api": {
            "interface_compatibility": {"baseline": "baseline.yaml", "candidate": "candidate.yaml"},
            "interface_permissions": {"expected": "expected.yaml", "effective": "effective.yaml"},
        }}},
    }
    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(yaml.safe_dump(profile))
    for name, snapshot in (("baseline", schema("v1")), ("candidate", candidate),
                           ("expected", decision("deny")), ("effective", effective)):
        if snapshot is not None:
            (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(snapshot))

    empty = {"evidence": []}
    monkeypatch.setattr(pipeline.tree_sitter_adapter, "collect",
                        lambda *_: empty | {"functions": [], "calls": []})
    for collector in (pipeline.manifest_collector, pipeline.k8s_collector,
                      pipeline.jaeger_collector, pipeline.prometheus_collector,
                      pipeline.event_collector):
        monkeypatch.setattr(collector, "collect", lambda *_: empty)
    monkeypatch.setattr(pipeline.semgrep_adapter, "collect", lambda *_: [])
    monkeypatch.setattr(pipeline.external_tools, "run_kubelinter", lambda *_: [])
    monkeypatch.setattr(pipeline.external_tools, "run_conftest", lambda *_: [])
    with patch("neo4j.GraphDatabase.driver", side_effect=OSError("offline fixture")):
        ctx = pipeline.create_context(cfg, str(profile_path))
    pipeline.step_collect(ctx)
    pipeline.step_deterministic(ctx)
    pipeline.step_finalize(ctx)
    report = json.loads((ctx.run_dir / "report.json").read_text())
    findings = report["compliance_findings"] + report["unconfirmed_risks"] + report["compliant"]
    for cid, state, message in zip(("ARCH-013", "ARCH-014"), states, detail):
        finding, = [item for item in findings if item["contract_id"] == cid]
        assert finding["target"] == "orders"
        assert finding["state"] == state
        if message:
            assert message in finding["summary"]
        assert len(finding["evidence_ids"]) >= 2
        assert all(eid in ctx.graph.nodes for eid in finding["evidence_ids"])
    assert all(h.contract_id not in {"ARCH-013", "ARCH-014"} for h in ctx.hypotheses)
