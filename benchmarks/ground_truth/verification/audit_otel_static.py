#!/usr/bin/env python3
"""otel-demo-full GT 静态独立审计（不 import CNAA 模块，不读 CNAA run 产物）。

产出 runs/gt-otel-static-audit.json：
  deployments 事实（replicas/strategy/probes/resources/image）
  HPA 存在性、pod 节点分布、RED 指标覆盖（Prometheus 独立查询）
  源码仓库 git 状态、上游 tag 追溯（git ls-remote）
  DEP-004 漂移：导出 manifest vs live 关键字段逐项比对
"""
import json
import subprocess
import time
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[3]
KUBECONFIG = "/home/xueht/new-sesora/kubeconfig"
NS = "otel-demo-full"
PROM = "http://192.168.5.51:31091"
REPO = "/home/xueht/new-sesora/example/opentelemetry-demo"
MANIFEST_DIR = ROOT / "benchmarks/target_systems/otel_demo_full/manifests"
BIZ = ["accounting", "ad", "cart", "checkout", "currency", "email",
       "fraud-detection", "frontend", "frontend-proxy", "payment",
       "product-catalog", "quote", "recommendation", "shipping"]
CRITICAL = ["frontend", "checkout", "cart", "payment", "product-catalog",
            "currency", "shipping"]


def kc(*args):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


def main():
    out = {"audit_ts": time.strftime("%F %T"), "namespace": NS,
           "method": "independent kubectl/prometheus/git audit, no CNAA imports"}

    deps = json.loads(kc("-n", NS, "get", "deploy", "-o", "json"))["items"]
    facts = {}
    for d in deps:
        name = d["metadata"]["name"]
        spec = d["spec"]
        tpl = spec["template"]["spec"]
        cs = [c for c in tpl["containers"]]
        facts[name] = {
            "replicas": spec.get("replicas"),
            "ready": d["status"].get("readyReplicas", 0),
            "strategy": spec.get("strategy", {}).get("type"),
            "image": cs[0]["image"],
            "probes": {c["name"]: {"readiness": bool(c.get("readinessProbe")),
                                   "liveness": bool(c.get("livenessProbe"))}
                       for c in cs},
            "resources": {c["name"]: c.get("resources", {}) for c in cs},
        }
    out["deployments"] = facts
    out["hpa"] = json.loads(kc("-n", NS, "get", "hpa", "-o", "json"))["items"]

    pods = json.loads(kc("-n", NS, "get", "pods", "-o", "json"))["items"]
    nodes = {}
    for p in pods:
        n = p["spec"].get("nodeName")
        nodes[n] = nodes.get(n, 0) + 1
    out["pod_node_distribution"] = nodes

    r = requests.get(PROM + "/api/v1/query", params={
        "query": "count by (service_name) (traces_span_metrics_calls_total)"},
        timeout=30).json()
    red = {x["metric"]["service_name"] for x in r["data"]["result"]}
    out["red_coverage"] = {s: (s in red) for s in BIZ}

    def git(*args):
        p = subprocess.run(["git", "-C", REPO, *args],
                           capture_output=True, text=True, timeout=30)
        return {"rc": p.returncode, "out": p.stdout.strip(),
                "err": p.stderr.strip()[:200]}
    out["source_repo"] = {"path": REPO, "is_git": git("rev-parse", "--git-dir"),
                          "tags": git("tag")}
    p = subprocess.run(["git", "ls-remote", "--tags",
                        "https://github.com/open-telemetry/opentelemetry-demo"],
                       capture_output=True, text=True, timeout=60)
    tags = [ln.split("refs/tags/")[-1] for ln in p.stdout.splitlines()
            if "refs/tags/" in ln]
    out["upstream"] = {"rc": p.returncode,
                       "tag_3.0.0": [ln for ln in p.stdout.splitlines()
                                     if ln.endswith("refs/tags/3.0.0")],
                       "tag_count": len(tags)}

    # DEP-004 漂移：导出快照 vs live（replicas/image/strategy/resources/probes）
    drift = []
    for d in deps:
        name = d["metadata"]["name"]
        f = MANIFEST_DIR / f"deployment-{name}.yaml"
        if not f.exists():
            drift.append({"deployment": name, "issue": "manifest missing"})
            continue
        m = yaml.safe_load(open(f))
        ms, ls = m["spec"], d["spec"]
        for field, mv, lv in [
            ("replicas", ms.get("replicas"), ls.get("replicas")),
            ("strategy", ms.get("strategy", {}).get("type"),
             ls.get("strategy", {}).get("type")),
            ("image", ms["template"]["spec"]["containers"][0]["image"],
             ls["template"]["spec"]["containers"][0]["image"]),
            ("resources", ms["template"]["spec"]["containers"][0].get("resources"),
             ls["template"]["spec"]["containers"][0].get("resources")),
            ("readiness", bool(ms["template"]["spec"]["containers"][0].get("readinessProbe")),
             bool(ls["template"]["spec"]["containers"][0].get("readinessProbe"))),
        ]:
            if mv != lv:
                drift.append({"deployment": name, "field": field,
                              "manifest": mv, "live": lv})
    out["dep004_drift"] = drift

    dst = ROOT / "runs/gt-otel-static-audit.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"saved {dst}")
    print("biz services:", len(BIZ), "| hpa:", len(out["hpa"]),
          "| nodes:", nodes, "| drift items:", len(drift))
    print("RED missing:", [s for s, v in out["red_coverage"].items() if not v])


if __name__ == "__main__":
    main()