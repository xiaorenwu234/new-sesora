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


def test_llm_reads_git_revisions_and_permission_source(tmp_path):
    from subprocess import run

    from analyzers.interfaces import interface_compatibility, interface_permissions
    from collectors.interfaces import collect
    from contracts.loader import load_contracts

    def git(*args):
        return run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    source = tmp_path / "api.py"
    source.write_text("def read(id=None): pass\n")
    git("add", "api.py")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "baseline")
    baseline = git("rev-parse", "HEAD")
    source.write_text("def read(id): pass\n")
    (tmp_path / "policy.yaml").write_text(yaml.safe_dump(decision("deny")))
    (tmp_path / "auth.py").write_text("allow('viewer', 'delete', 'orders', 'same-tenant')\n")

    class Model:
        tokens_used = 0

        def available(self):
            return True

        def complete_structured(self, system, user, schema_cls):
            prompt = json.loads(user)
            path, = prompt["sources"]
            line = prompt["sources"][path][0].split(": ", 1)[1]
            citations = [{"path": path, "line": 1, "text": line}]
            self.tokens_used += 10
            if schema_cls.__name__ == "Decisions":
                return {"decisions": [prompt["cases"][0] | {"decision": "allow", "citations": citations}],
                        "gaps": []}
            return {"operations": [{"name": "read", "inputs": [
                {"name": "id", "type": "string", "required": "None" not in line}],
                "outputs": [], "errors": [], "citations": citations}], "gaps": []}

    cfg = Config.load()
    cfg["source"]["repo_path"] = str(tmp_path)
    profile = {"service_mapping": {"orders": {}}, "interface_checks": {"orders": {"api": {
        "interface_compatibility": {
            "baseline": {"ref": baseline, "files": ["api.py"]},
            "candidate": {"files": ["api.py"]},
        },
        "interface_permissions": {"expected": "policy.yaml", "effective": {"files": ["auth.py"]}},
    }}}}

    from common.models import Budget
    budget = Budget()
    evidence, errors = collect(cfg, profile, Model(), budget)
    assert not errors
    assert budget.used_tokens == 30 and budget.used_experiments == 0
    extracted = [ev for ev in evidence if ev.source == "llm_interface_source"]
    assert [ev.version for ev in extracted[:2]] == [baseline, "working tree"]
    assert all(ev.attrs["citations"][0]["line"] == 1 for ev in extracted)

    class Graph:
        def evidence(self, subject, kind):
            return [ev.to_dict() for ev in evidence if ev.subject == subject and ev.kind == kind]

    contracts = {c.id: c for c in load_contracts()}
    for checker, cid, message in (
        (interface_compatibility, "ARCH-013", "made input id required"),
        (interface_permissions, "ARCH-014", "unexpected allow"),
    ):
        verdict = checker(Graph(), contracts[cid], "orders")
        assert verdict["state"] == "RISK_UNCONFIRMED"
        assert message in verdict["detail"]

    evidence, errors = collect(cfg, profile)
    assert any("available LLM" in error for error in errors)
    assert interface_permissions(Graph(), contracts["ARCH-014"], "orders")["state"] == "INCONCLUSIVE"


def test_source_extraction_rejects_invented_citations_and_path_escape(tmp_path):
    from collectors.interface_source import extract

    (tmp_path / "api.py").write_text("def read(): pass\n")

    class Model:
        def available(self):
            return True

        def complete_structured(self, *_):
            return {"operations": [{"name": "read", "inputs": [], "outputs": [], "errors": [],
                     "citations": [{"path": "api.py", "line": 1, "text": "invented"}]}], "gaps": []}

    doc, refs, gaps, _ = extract(tmp_path, {"files": ["api.py"]}, Model(), "svc", "api", "candidate")
    assert not doc["operations"] and not refs
    assert any("verifiable" in gap for gap in gaps)
    with pytest.raises(ValueError, match="repository-relative"):
        extract(tmp_path, {"files": ["../api.py"]}, Model(), "svc", "api", "candidate")
