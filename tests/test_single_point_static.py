"""修复 H2 单元测试：single_point 运行图缺测时的静态依赖硬事实回退。

背景：boutique cart/shipping 不向 Jaeger 发 trace、currency/payment trace
不链接 checkout（插桩/传播缺陷），warmup（修复 H）无法使其进入运行拓扑，
ARCH-006 误降为 RISK_UNCONFIRMED。修复后：P0 服务缺测但 manifest 声明了
依赖（env *_ADDR -> DEPENDS_ON static_hint）时，以静态硬事实确认成员身份，
继续 replicas/resources 关键性核查（非缺测推断）。
"""
from types import SimpleNamespace

from analyzers.architecture import single_point, declared_dependency_evidence
from common.models import ContractState as State


class Graph:
    """最小图谱桩：evidence 过滤 + deps(basis)。"""

    def __init__(self, evidence=(), rels=()):
        self._ev = list(evidence)
        self._rels = list(rels)

    def evidence(self, subject=None, kind=None, layer=None, view=None):
        out = []
        for e in self._ev:
            if subject and e.get("subject") != subject:
                continue
            if kind and e.get("kind") != kind:
                continue
            if layer and e.get("layer") != layer:
                continue
            if view and e.get("config_view") != view:
                continue
            out.append(e)
        return out

    def deps(self, basis=None):
        return [(a, b, p) for a, b, p in self._rels
                if basis is None or p.get("basis") == basis]


def ev(eid, kind, subject, layer="deployment", view="OBSERVED_CONFIG", **attrs):
    return {"evidence_id": eid, "kind": kind, "subject": subject,
            "layer": layer, "config_view": view, "attrs": attrs}


CONTRACT = SimpleNamespace(check_params={"criticality_share": 0.5, "min_replicas": 2})

RT_EDGE = ev("E-rt", "service_dependency", "frontend", layer="runtime",
             downstream="checkoutservice", call_count=10)
P0 = ev("E-p0", "service_priority", "cartservice", layer="source", priority=0)
REP1 = ev("E-rep", "replica_count", "cartservice", replicas=1, ready_replicas=1)
REP2 = ev("E-rep2", "replica_count", "cartservice", replicas=2, ready_replicas=2)
RES = ev("E-res", "resource_configuration", "cartservice",
         container="server", requests={"cpu": "100m", "memory": "64Mi"})
ENV = ev("E-env", "env_configuration", "checkoutservice",
         env={"CART_SERVICE_ADDR": "cartservice:7070"})
HINT_REL = ("checkoutservice", "cartservice",
            {"basis": "static_hint", "evidence_id": "E-env"})


def _graph(*extra, rels=(HINT_REL,)):
    return Graph([RT_EDGE, P0, RES, ENV, *extra], rels)


def test_p0_missing_with_declared_dep_single_replica_violated():
    r = single_point(_graph(REP1), CONTRACT, "cartservice")
    assert r["state"] == State.VIOLATED.value
    assert "replicas=1" in r["detail"]
    assert "E-env" in r["evidence_ids"] and "E-rep" in r["evidence_ids"]


def test_p0_missing_with_declared_dep_two_replicas_compliant():
    r = single_point(_graph(REP2), CONTRACT, "cartservice")
    assert r["state"] == State.COMPLIANT.value


def test_p0_missing_without_declared_dep_stays_risk_unconfirmed():
    g = Graph([RT_EDGE, P0, REP1, RES], rels=())
    r = single_point(g, CONTRACT, "cartservice")
    assert r["state"] == State.RISK_UNCONFIRMED.value


def test_non_p0_missing_with_declared_dep_inconclusive():
    p1 = ev("E-p1", "service_priority", "cartservice", layer="source", priority=1)
    g = Graph([RT_EDGE, p1, REP1, RES, ENV], (HINT_REL,))
    r = single_point(g, CONTRACT, "cartservice")
    assert r["state"] == State.INCONCLUSIVE.value


def test_p0_no_runtime_edges_but_declared_dep_violated():
    g = Graph([P0, REP1, RES, ENV], (HINT_REL,))
    r = single_point(g, CONTRACT, "cartservice")
    assert r["state"] == State.VIOLATED.value


def test_declared_path_missing_resource_requests_issue():
    res_bad = ev("E-resb", "resource_configuration", "cartservice",
                 container="server", requests={"cpu": "100m"})
    g = Graph([RT_EDGE, P0, REP2, res_bad, ENV], (HINT_REL,))
    r = single_point(g, CONTRACT, "cartservice")
    assert r["state"] == State.VIOLATED.value
    assert "lacks CPU or memory requests" in r["detail"]


def test_service_in_runtime_topology_behavior_unchanged():
    edge = ev("E-rt2", "service_dependency", "checkoutservice", layer="runtime",
              downstream="cartservice", call_count=5)
    g = Graph([RT_EDGE, edge, P0, REP1, RES], ())
    r = single_point(g, CONTRACT, "cartservice")
    assert r["state"] == State.VIOLATED.value
    assert "E-rt2" in r["evidence_ids"]


def test_declared_dependency_evidence_carrier():
    evs = declared_dependency_evidence(_graph(REP1), "cartservice")
    assert [e["evidence_id"] for e in evs] == ["E-env"]
    assert declared_dependency_evidence(_graph(REP1), "emailservice") == []