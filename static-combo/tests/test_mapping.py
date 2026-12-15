"""tests/test_mapping.py：manifest_index 解析 + Semgrep 路径归属验证。"""
from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest

from scombo.adapters.semgrep import _map_path_to_service, _parse_semgrep
from scombo.manifest_index import load_manifest_dir


# ──────────────────────────────────────────────
# manifest_index
# ──────────────────────────────────────────────

@pytest.fixture
def tmp_manifest(tmp_path: Path) -> Path:
    d = tmp_path / "manifests"
    (d / "sub").mkdir(parents=True)
    (d / "deploy-frontend.yaml").write_text(textwrap.dedent("""
        apiVersion: apps/v1
        kind: Deployment
        metadata:
          name: frontend
          labels:
            app: frontend
        spec:
          replicas: 1
          strategy:
            type: RollingUpdate
            rollingUpdate: {}
          template:
            spec:
              terminationGracePeriodSeconds: 10
              containers:
                - name: frontend
                  image: foo/frontend:v1
                  imagePullPolicy: IfNotPresent
                  # 无 readinessProbe / livenessProbe
                  resources:
                    requests:
                      cpu: 100m
              volumes:
                - name: cache
                  hostPath:
                    path: /var/cache
    """))
    # 子目录里的 HPA（跨目录扫描验证）
    (d / "sub" / "hpa.yaml").write_text(textwrap.dedent("""
        apiVersion: autoscaling/v2
        kind: HorizontalPodAutoscaler
        metadata:
          name: carts-hpa
        spec:
          scaleTargetRef:
            kind: Deployment
            name: cartservice
          minReplicas: 2
          maxReplicas: 5
    """))
    (d / "sub" / "deploy-cart.yaml").write_text(textwrap.dedent("""
        apiVersion: apps/v1
        kind: Deployment
        metadata:
          name: cartservice
        spec:
          replicas: 1
          template:
            spec:
              containers:
                - name: server
                  image: foo/cart:v1
                  readinessProbe:
                    httpGet: {path: /, port: 80}
    """))
    # StatefulSet 隐式 replicas 未写 → 归一化为 1（不触发 SCA-001，因非 Deployment）
    (d / "sts.yaml").write_text(textwrap.dedent("""
        apiVersion: apps/v1
        kind: StatefulSet
        metadata:
          name: redis-cart
        spec:
          serviceName: redis
          template:
            spec:
              containers:
                - name: redis
                  image: redis:7
    """))
    return d


def test_manifest_recursive_scan(tmp_manifest):
    idx = load_manifest_dir(tmp_manifest)
    names = {w.workload_name for w in idx.workloads if w.role == "main"}
    assert {"frontend", "cartservice", "redis-cart"} <= names, f"got {names}"
    assert len(idx.hpas) == 1


def test_replicas_normalized(tmp_manifest):
    idx = load_manifest_dir(tmp_manifest)
    sts = next(w for w in idx.workloads if w.workload_name == "redis-cart")
    assert sts.replicas == 1, "未写 replicas 时应归一化为 1"


def test_hpa_link(tmp_manifest):
    idx = load_manifest_dir(tmp_manifest)
    cart = next(w for w in idx.workloads if w.workload_name == "cartservice")
    front = next(w for w in idx.workloads if w.workload_name == "frontend")
    assert cart.has_hpa is True
    assert front.has_hpa is False


def test_combine_json_shape(tmp_manifest):
    idx = load_manifest_dir(tmp_manifest)
    payload = idx.to_combine_json()
    assert "workloads" in payload and "hpas" in payload and "pdbs" in payload
    w = next(x for x in payload["workloads"] if x["metadata"]["name"] == "frontend")
    assert w["role"] == "main"
    assert w["hpa"] is False
    assert w["spec"]["hasPreStopHook"] is False
    assert w["spec"]["terminationGracePeriodSeconds"] == 10
    assert any(v.get("hostPath") for v in w["volumes"])


# ──────────────────────────────────────────────
# Semgrep 路径归属
# ──────────────────────────────────────────────

# 简洁形式：{服务名: source_dir}（suite 文件采用）
SVC_MAP = {
    "frontend":         "src/frontend",
    "checkoutservice":  "src/checkout",
    "loadgenerator":    "src/loadgenerator",
    "ts-order-service": "ts-order-service",
    "redis-cart":       None,
}
# 旧字典形式：{服务名: {source_dir}}（CNAA profile 采用），应与简洁形式等价
SVC_MAP_LEGACY = {k: ({"source_dir": v} if v is not None else {"source_dir": None}) for k, v in SVC_MAP.items()}


def test_map_path_boutique_style(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src" / "frontend" / "cmd").mkdir(parents=True)
    p = repo / "src" / "frontend" / "cmd" / "main.go"
    p.write_text("//")
    assert _map_path_to_service(str(p), repo, SVC_MAP) == "frontend"


def test_map_path_legacy_dict_form_supported(tmp_path):
    """_map_path_to_service 同时兼容旧的 {svc: {source_dir}} 字典形式。"""
    repo = tmp_path / "repo"
    (repo / "src" / "frontend").mkdir(parents=True)
    p = repo / "src" / "frontend" / "main.go"
    p.write_text("//")
    assert _map_path_to_service(str(p), repo, SVC_MAP_LEGACY) == "frontend"


def test_map_path_trainticket_style(tmp_path):
    repo = tmp_path / "repo"
    (repo / "ts-order-service" / "src").mkdir(parents=True)
    p = repo / "ts-order-service" / "src" / "Order.java"
    p.write_text("//")
    assert _map_path_to_service(str(p), repo, SVC_MAP) == "ts-order-service"


def test_map_path_unmatched(tmp_path):
    repo = tmp_path / "repo"
    (repo / "unrelated").mkdir(parents=True)
    p = repo / "unrelated" / "x.py"
    p.write_text("#")
    assert _map_path_to_service(str(p), repo, SVC_MAP) is None


def test_map_path_null_source_dir_skipped(tmp_path):
    """source_dir=None 的 redis-cart 不参与路径匹配（外部镜像服务）。"""
    repo = tmp_path / "repo"
    (repo / "redis-cart").mkdir(parents=True)
    p = repo / "redis-cart" / "x"
    p.write_text("")
    assert _map_path_to_service(str(p), repo, SVC_MAP) is None


def test_parse_semgrep_rule_id_from_metadata(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src" / "frontend").mkdir(parents=True)
    data = {
        "results": [{
            "check_id": "rules.go.go-http-client-no-timeout",
            "path": str(repo / "src" / "frontend" / "main.go"),
            "extra": {
                "message": "no timeout",
                "severity": "WARNING",
                "metadata": {"rule_id": "http_no_timeout", "category": "resilience"},
            },
        }]
    }
    findings = _parse_semgrep(data, repo.resolve(), SVC_MAP)
    assert len(findings) == 1
    assert findings[0]["rule_id"] == "http_no_timeout"
    assert findings[0]["domain"] == "resilience"
    assert findings[0]["target"] == "frontend"
    assert findings[0]["status"] == "FAIL"


def test_parse_semgrep_rule_id_fallback(tmp_path):
    """metadata.rule_id 缺失时，semgrep rule id 尾段关键字应触发通用 rule_id fallback。"""
    repo = tmp_path / "repo"
    (repo / "src" / "frontend").mkdir(parents=True)
    data = {
        "results": [{
            "check_id": "rules.java.java-resttemplate-no-timeout",
            "path": str(repo / "src" / "frontend" / "x.java"),
            "extra": {
                "message": "no timeout",
                "severity": "ERROR",
                "metadata": {},
            },
        }]
    }
    findings = _parse_semgrep(data, repo.resolve(), SVC_MAP)
    assert len(findings) == 1
    # "no-timeout" 关键词命中 → http_no_timeout
    assert findings[0]["rule_id"] == "http_no_timeout"
    assert findings[0]["severity"] == "high"
