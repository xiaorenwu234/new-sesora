"""修复 I 单元测试：RES-001 静态 timeout 检查不得以偏概全关闭假设。

背景：boutique checkout/frontend 的 context.WithTimeout 均在 collector
连接初始化（initTracing/mustConnGRPC），业务下游调用无超时保护；旧
_timeout_calls 只要服务有任何 timeout 模式即判 COMPLIANT，假设被提前
关闭、永不实验，GT 独立确证的 RES-001 V 成系统性 FN（bo17/20/21 三 run
假设集相同，重跑无法解决）。修复后：命中模式但无法静态确认逐调用覆盖
-> RISK_UNCONFIRMED 待动态验证（与 _retry_bounded 同语义）。
"""
from analyzers.compliance_checker import _timeout_calls
from common.models import ContractState as State


class Graph:
    def __init__(self, deps=None, timeout_sites=0):
        self._deps = deps or []
        self._sites = timeout_sites

    def downstream(self, svc):
        return self._deps

    def evidence(self, subject=None, kind=None, layer=None, view=None):
        if kind == "timeout_configuration" and self._sites:
            return [{"evidence_id": f"E-t{i}"} for i in range(self._sites)]
        return []


def test_timeout_sites_present_still_risk_unconfirmed():
    g = Graph(deps=["emailservice", "paymentservice"], timeout_sites=2)
    r = _timeout_calls(g, None, "checkoutservice")
    assert r["state"] == State.RISK_UNCONFIRMED.value
    assert "per-call coverage unverified" in r["detail"]
    assert r["evidence_ids"] == ["E-t0", "E-t1"]


def test_no_timeout_pattern_risk_unconfirmed():
    g = Graph(deps=["productcatalogservice"])
    r = _timeout_calls(g, None, "cartservice")
    assert r["state"] == State.RISK_UNCONFIRMED.value
    assert "no timeout pattern" in r["detail"]


def test_no_downstream_not_applicable():
    g = Graph(deps=[], timeout_sites=3)
    r = _timeout_calls(g, None, "redis-cart")
    assert r["state"] == State.NOT_APPLICABLE.value