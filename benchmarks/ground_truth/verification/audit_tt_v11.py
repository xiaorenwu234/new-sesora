#!/usr/bin/env python3
"""train-ticket GT v1.1 独立扩审计（不 import CNAA 模块，不读 CNAA run 产物）。

动机（跨系统 GT 语义一致性 + 覆盖扩全，boutique v6 扩覆盖先例同口径）：
  1) ARCH-011 P0 共置子句：v1 冻结把单副本服务整体 EXCLUDE，但 boutique/otel
     GT 对单副本 P0 服务按"P0 共置"子句判 V（契约 hypothesis 原文："Check
     replica concentration by node or zone AND colocation of P0 services"，
     min_replicas=2 只前提副本集中子句，P0 共置子句不依赖副本数）。
     三系统必须同一契约语义 → 对 tt 单副本 P0 服务重判。
  2) ARCH-011 副本集中子句扩覆盖：nacosdb-mysql / tsdb-mysql 多副本 sts
     未入 v1 网格（仅 nacos 在网格内），按同一子句独立裁决。
  3) OBS-003 扩覆盖：v1 网格仅 ts-* 服务；画像 stateful_services
     （nacos/nacosdb-mysql/rabbitmq/tsdb-mysql）同样部署在集群且契约
     requires=[deployed_service] 对其生效（与 boutique v6 redis-cart 先例
     同口径），按同一 RED 判据独立裁决。

证据全部独立采集：kubectl pod 放置 / deployment env 插桩事实、Prometheus
RED 序列查询、画像 critical_services（系统描述，P0 优先级来源）。
产出 runs/gt-tt-v11-audit.json（事实 + 逐对建议裁决，人工复核后冻结）。
"""
import json
import subprocess
from collections import Counter
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[3]
KUBECONFIG = "/home/xueht/new-sesora/kubeconfig"
NS = "train-ticket"
PROM = "http://192.168.5.51:31091"
PROFILE = yaml.safe_load(open(ROOT / "benchmarks/systems/train_ticket.yaml"))
P0 = set(PROFILE.get("critical_services") or [])
STATEFUL = list(PROFILE.get("stateful_services") or [])
MIN_REPLICAS = 2   # 契约 check_params 定义值，非调参


def kc(*args, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


def main():
    pods = json.loads(kc("get", "pods", "-n", NS, "-o", "json"))["items"]
    placement = {}
    for p in pods:
        if (p["status"].get("phase") or "") != "Running":
            continue
        owner = p["metadata"].get("ownerReferences", [{}])[0].get("name", "")
        # sts/deploy 名归一：去掉 pod 模板哈希后缀由 workload 侧聚合
        placement.setdefault(owner, []).append(
            {"pod": p["metadata"]["name"], "node": p["spec"].get("nodeName")})
    # owner 是 ReplicaSet 名，回查 deployment
    rs = json.loads(kc("get", "rs", "-n", NS, "-o", "json"))["items"]
    rs2deploy = {r["metadata"]["name"]:
                 r["metadata"].get("ownerReferences", [{}])[0].get("name")
                 for r in rs}
    wl_pods = {}
    for owner, ps in placement.items():
        wl = rs2deploy.get(owner, owner)
        if wl:
            wl_pods.setdefault(wl, []).extend(ps)

    deps = json.loads(kc("get", "deploy", "-n", NS, "-o", "json"))["items"]
    stss = json.loads(kc("get", "sts", "-n", NS, "-o", "json"))["items"]
    instrumented = {}
    for w in deps + stss:
        name = w["metadata"]["name"]
        cs = w["spec"]["template"]["spec"]["containers"]
        env = {e["name"]: e.get("value", "") for c in cs
               for e in (c.get("env") or [])}
        instrumented[name] = ("javaagent" in env.get("JAVA_TOOL_OPTIONS", "")
                              or any(k.startswith("OTEL_") for k in env))

    red = {x["metric"]["service_name"] for x in requests.get(
        PROM + "/api/v1/query",
        params={"query": "count by (service_name) (traces_span_metrics_calls_total)"},
        timeout=30).json()["data"]["result"]}
    # infra 原生指标存在性佐证（任意序列，含非 RED）：仅记录事实供复核
    native = {}
    for svc in STATEFUL:
        q = f'count({{service_name="{svc}"}}) or count({{service="{svc}"}})'
        r = requests.get(PROM + "/api/v1/query", params={"query": q},
                         timeout=30).json()["data"]["result"]
        native[svc] = int(r[0]["value"][1]) if r else 0

    proposals = []

    def add(cid, target, state, rationale, evidence):
        proposals.append({"contract_id": cid, "target": target,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": evidence})

    # 1) ARCH-011 P0 共置子句：单副本 P0 服务与其他 P0 服务同节点 → V
    p0_nodes = {s: {p["node"] for p in wl_pods.get(s, [])} for s in P0}
    for svc in sorted(P0):
        pods_s = wl_pods.get(svc, [])
        if len(pods_s) >= MIN_REPLICAS:
            continue   # 多副本走副本集中子句（nacos 已在 v1 网格）
        nodes = {p["node"] for p in pods_s}
        peers = sorted(o for o in P0 if o != svc
                       and p0_nodes.get(o) & nodes)
        if peers:
            add("ARCH-011", svc, "VIOLATED",
                f"单副本 P0 服务与其他 P0 服务共置节点 {sorted(nodes)}"
                f"（P0 共置子句，与 boutique/otel GT 同语义）：peers={peers[:6]}",
                {"pods": pods_s, "p0_peers": peers})
        else:
            add("ARCH-011", svc, "EXCLUDE",
                "单副本且无其他 P0 共置，两子句均无判定前提", {"pods": pods_s})

    # 2) ARCH-011 副本集中子句扩覆盖：多副本 infra sts
    for svc in STATEFUL:
        pods_s = wl_pods.get(svc, [])
        if len(pods_s) < MIN_REPLICAS:
            continue
        cnt = Counter(p["node"] for p in pods_s)
        bad = [f"{c} replicas share node {n}" for n, c in cnt.items()
               if c >= MIN_REPLICAS]
        add("ARCH-011", svc, "VIOLATED" if bad else "COMPLIANT",
            "; ".join(bad) or "多副本分布达标", {"pods": pods_s})

    # 3) OBS-003 扩覆盖：stateful infra（与 ts-* 网格同一 RED 判据）
    for svc in STATEFUL:
        if svc in red:
            add("OBS-003", svc, "COMPLIANT",
                "RED 序列在位（Prometheus 独立查询）",
                {"red": True, "native_series": native.get(svc, 0)})
        elif instrumented.get(svc):
            add("OBS-003", svc, "EXCLUDE",
                "已插桩但无 RED 序列（零流量不可归因），缺测不定罪",
                {"red": False, "instrumented": True})
        else:
            add("OBS-003", svc, "VIOLATED",
                "无 RED 序列且无 OTel 插桩（javaagent/OTEL_ env 均无），"
                "指标覆盖实测缺失（与 ts-* 网格同判据）",
                {"red": False, "instrumented": False,
                 "native_series": native.get(svc, 0)})

    out = ROOT / "runs/gt-tt-v11-audit.json"
    out.write_text(json.dumps(
        {"date": "2026-12-19", "p0_services": sorted(P0),
         "red_services_count": len(red), "native_series": native,
         "proposals": proposals}, ensure_ascii=False, indent=1))
    print(f"written {out}")
    print(Counter((p["contract_id"], p["suggested_state"]) for p in proposals))
    for p in proposals:
        print(f'  {p["contract_id"]} {p["target"]} -> {p["suggested_state"]}')


if __name__ == "__main__":
    main()