#!/usr/bin/env python3
"""三系统静态契约网格审计（GT 审计-2/4：补缺 + 复核，独立采集证据）。

不 import CNAA 评估模块、不读 CNAA run 产物；判定语义与契约 static_check
定义及既有 GT 审计范式（audit_tt_static.py / audit_otel_static_v2.py）对齐：
  ARCH-001 依赖环：jaeger trace 推导服务级调用图，simple_cycles 检测
  ARCH-006 SPOF：dominator 加权份额>0.1 或画像 P0 critical，且 replicas<2 → V
  ARCH-011 故障域：多副本同节点 → V；单副本 P0 与其他 P0 共置 → V；
           非 P0 单副本 → EXCLUDE（无共置判定前提，与 tt v1.1 语义一致）
  DEP-001  滚动更新：任一 readiness → C，否则 V
  DEP-004  期望/观测一致：manifest vs live（limits 规范化，app 容器）
  OBS-003  指标覆盖：RED 在位→C；缺失+已插桩→EXCLUDE（零流量不定罪）；
           缺失+无插桩→V
  SCA-001  水平扩展：HPA 或 replicas>1 → C，否则 V（无状态 serving）
  SCA-002  资源声明：app 容器 requests+limits 齐全 → C，否则 V

范围 = serving 服务（infra/stateful 豁免，与 bo/otel GT 既有口径一致）。
产出 runs/gt-static-grid-3sys.json：逐对建议 + 与现 GT 差分
（NEW=缺口补全候选 / REVIEW=与现 GT 不一致须人工复核 / OK=一致 / EXCLUDE）。
"""
import json
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

import networkx as nx
import requests
import yaml

ROOT = Path(__file__).resolve().parents[3]
KUBECONFIG = "/home/xueht/new-sesora/kubeconfig"
PROM = "http://192.168.5.51:31091"
JAEGER = "http://192.168.5.51:31687/jaeger/ui"
CRITICALITY_SHARE = 0.1
MIN_REPLICAS = 2

SYSTEMS = {
    "boutique": dict(
        ns="online-boutique", profile="online_boutique.yaml",
        gt="boutique_ground_truth.yaml", entry="frontend",
        manifest_dir=Path("/home/xueht/new-sesora/example/microservices-demo/kubernetes-manifests"),
        manifest_style="boutique"),
    "otel": dict(
        ns="otel-demo-full", profile="otel_demo_full.yaml",
        gt="otel_demo_ground_truth.yaml", entry="frontend-proxy",
        manifest_dir=ROOT / "benchmarks/target_systems/otel_demo_full/manifests",
        manifest_style="otel"),
    "tt": dict(
        ns="train-ticket", profile="train_ticket.yaml",
        gt="train_ticket_ground_truth.yaml", entry="ts-gateway-service",
        manifest_dir=ROOT / "benchmarks/target_systems/train_ticket/manifests",
        manifest_style="tt"),
}


def kc(*args, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


def parse_q(v):
    if v is None:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([a-zA-Z]*)", str(v))
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2)
    if u == "m":
        return n / 1000
    mult = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3,
            "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "": 1}
    return n * mult.get(u, 1)


def containers_of(tpl):
    out = [(c, "app") for c in tpl.get("containers") or []]
    for c in tpl.get("initContainers") or []:
        out.append((c, "sidecar" if c.get("restartPolicy") == "Always" else "init"))
    return out


def collect_facts(ns):
    facts = {}
    for kind, arg in (("Deployment", "deploy"), ("DaemonSet", "ds"),
                      ("StatefulSet", "sts")):
        for d in json.loads(kc("-n", ns, "get", arg, "-o", "json"))["items"]:
            name = d["metadata"]["name"]
            spec, tpl = d["spec"], d["spec"]["template"]["spec"]
            cs = []
            for c, role in containers_of(tpl):
                res = c.get("resources") or {}
                envs = c.get("env") or []
                instrumented = any(
                    e.get("name", "").startswith("OTEL_") or
                    "-javaagent:" in (e.get("value") or "")
                    for e in envs)
                cs.append({"container": c["name"], "role": role,
                           "readiness": bool(c.get("readinessProbe")),
                           "requests": res.get("requests") or {},
                           "limits": res.get("limits") or {},
                           "instrumented": instrumented,
                           "image": c.get("image")})
            facts[name] = {"workload_kind": kind,
                           "replicas": spec.get("replicas"),
                           "containers": cs}
    hpas = {h["spec"]["scaleTargetRef"]["name"]
            for h in json.loads(kc("-n", ns, "get", "hpa", "-o", "json"))["items"]}
    pods = json.loads(kc("-n", ns, "get", "pods", "-o", "json"))["items"]
    placement = {}
    for p in pods:
        if p.get("status", {}).get("phase") != "Running":
            continue
        owner = (p["metadata"].get("ownerReferences") or [{}])[0].get("name", "")
        rs = owner.rsplit("-", 1)[0] if owner else ""
        placement.setdefault(rs, []).append(
            {"pod": p["metadata"]["name"], "node": p["spec"].get("nodeName")})
    return facts, hpas, placement


def trace_call_graph(entry, limit=800):
    edges = Counter()
    seen = set()
    r = requests.get(f"{JAEGER}/api/traces", params={
        "service": entry, "limit": limit, "lookback": "2h"}, timeout=90)
    for tr in r.json().get("data", []):
        tid = tr.get("traceID")
        if tid in seen:
            continue
        seen.add(tid)
        proc = {pid: p.get("serviceName", "?")
                for pid, p in tr.get("processes", {}).items()}
        spans = {sp["spanID"]: sp for sp in tr.get("spans", [])}
        for sp in tr.get("spans", []):
            svc = proc.get(sp.get("processID"))
            for ref in sp.get("references", []):
                if ref.get("refType") != "CHILD_OF":
                    continue
                parent = spans.get(ref.get("spanID"))
                if not parent:
                    continue
                psvc = proc.get(parent.get("processID"))
                if psvc and svc and psvc != svc:
                    edges[(psvc, svc)] += 1
    g = nx.DiGraph()
    for (a, b), n in edges.items():
        g.add_edge(a, b, calls=n)
    return g


def dominator_share(g):
    if not g:
        return {}
    roots = [n for n in g if g.in_degree(n) == 0]
    root = object()
    g.add_edges_from((root, n, {"calls": 0}) for n in roots)
    dom = nx.immediate_dominators(g, root)
    tree = nx.DiGraph((p, n) for n, p in dom.items() if n != p)
    weighted = {n: sum(d["calls"] for _, _, d in g.in_edges(n, data=True))
                for n in dom if n != root}
    total = sum(weighted.values())
    share = {}
    for n in weighted:
        if n in tree:
            sub = nx.descendants(tree, n) | {n}
            share[n] = sum(weighted[x] for x in sub) / total if total else 0
    g.remove_node(root)
    return share


def canon_limits(limits):
    return tuple(sorted((limits or {}).items()))


def dep004_diff(cfg, name, f):
    md = cfg["manifest_dir"]
    if cfg["manifest_style"] == "boutique":
        mf = md / f"{name}.yaml"
        if not mf.exists():
            return None
        m = next((d for d in yaml.safe_load_all(open(mf))
                  if d and d.get("kind") == f["workload_kind"]), None)
        if not m:
            return None
    else:
        mf = md / f"deployment-{name}.yaml"
        if not mf.exists():
            mf = md / f"{f['workload_kind'].lower()}-{name}.yaml"
        if not mf.exists():
            return None
        m = yaml.safe_load(open(mf))
    ms = m["spec"]
    live = json.loads(kc("-n", cfg["ns"], "get",
                         f["workload_kind"].lower(), name, "-o", "json"))
    ls = live["spec"]
    diffs = []
    dr, orr = ms.get("replicas"), ls.get("replicas")
    # manifest 未声明 replicas 时 k8s 默认 1，None 不判漂移（与冻结实现同语义）
    if dr is not None and orr is not None and dr != orr:
        diffs.append(f"replicas desired={dr} observed={orr}")
    mc = ms["template"]["spec"]["containers"][0]
    lc = ls["template"]["spec"]["containers"][0]
    if canon_limits(mc.get("resources", {}).get("limits")) != \
            canon_limits(lc.get("resources", {}).get("limits")):
        diffs.append("resource limits drift")
    if bool(mc.get("readinessProbe")) != bool(lc.get("readinessProbe")):
        diffs.append("readiness drift")
    # image 比对仓库名 + tag（kustomize 构建注入 tag：无 tag 一侧只比仓库名，
    # 与冻结 _desired_observed 同语义，避免部署适配的 registry 前缀假漂移）
    def _split(img):
        base = (img or "").split("/")[-1]
        n, _, t = base.partition(":")
        return n, t or None
    dn, dt = _split(mc.get("image"))
    on, ot = _split(lc.get("image"))
    if dn != on or (dt and ot and dt != ot):
        diffs.append(f"image drift desired={mc.get('image')} observed={lc.get('image')}")
    return diffs


def audit_system(name, cfg):
    ns = cfg["ns"]
    profile = yaml.safe_load(open(ROOT / f"benchmarks/systems/{cfg['profile']}"))
    infra = set(profile.get("infra_services") or [])
    stateful = set(profile.get("stateful_services") or []) | infra
    if name == "tt":
        infra |= {"nacos", "nacosdb-mysql", "rabbitmq", "tsdb-mysql"}
        stateful |= infra
    if name == "otel":
        # otel-collector-agent 是 DaemonSet 采集器（infra），非业务 serving，
        # 且 DaemonSet 随节点扩展不适用 HPA/副本语义
        infra |= {"otel-collector-agent"}
        stateful |= infra
    critical = set(profile.get("critical_services") or [])
    facts, hpas, placement = collect_facts(ns)
    serving = sorted(n for n in facts if n not in infra | stateful)
    red = {x["metric"]["service_name"] for x in requests.get(
        PROM + "/api/v1/query",
        params={"query": "count by (service_name) (traces_span_metrics_calls_total)"},
        timeout=30).json()["data"]["result"]}
    g = trace_call_graph(cfg["entry"])
    share = dominator_share(g)
    cycles = list(nx.simple_cycles(g))
    on_cycle = {n for c in cycles for n in c}
    # P0 共置：单副本 P0 所在节点上的其他 P0
    p0_nodes = {}
    for n in critical:
        for p in placement.get(n, []):
            p0_nodes.setdefault(p["node"], set()).add(n)
    proposals = []

    def add(cid, target, state, rationale, evidence):
        proposals.append({"contract_id": cid, "target": target,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": evidence})

    for n in serving:
        f = facts[n]
        reps = f["replicas"] or 0
        # ARCH-001 依赖环（调用图空=证据不足，不定罪，标 PENDING 待有流量重审）
        if len(g.edges) == 0:
            add("ARCH-001", n, "PENDING",
                "调用图无边（空闲采集无跨服务 trace），环检测证据不足", {"graph_edges": 0})
        else:
            add("ARCH-001", n, "VIOLATED" if n in on_cycle else "COMPLIANT",
                "处于服务依赖环" if n in on_cycle else "调用图无经过该服务的环",
                {"cycles": [c for c in cycles if n in c], "graph_edges": len(g.edges)})
        # ARCH-006 SPOF（critical or dominating 语义，tt v1.2 对齐）
        s = share.get(n, 0)
        crit = n in critical or s > CRITICALITY_SHARE
        if crit and reps < MIN_REPLICAS:
            add("ARCH-006", n, "VIOLATED",
                f"关键服务（P0={n in critical}, dominator份额{s:.2%}）单副本",
                {"share": round(s, 4), "p0": n in critical, "replicas": reps})
        elif not crit and len(g.edges) == 0:
            add("ARCH-006", n, "PENDING",
                "非 P0 且调用图空，dominator 份额不可测，关键性证据不足",
                {"share": None, "p0": False, "replicas": reps})
        else:
            add("ARCH-006", n, "COMPLIANT",
                f"非关键（份额{s:.2%}）或副本数达标 replicas={reps}",
                {"share": round(s, 4), "p0": n in critical, "replicas": reps})
        # ARCH-011 故障域
        pods = placement.get(n, [])
        if len(pods) >= MIN_REPLICAS:
            cnt = Counter(p["node"] for p in pods)
            bad = [f"{c} replicas share node {nd}" for nd, c in cnt.items()
                   if c >= MIN_REPLICAS]
            add("ARCH-011", n, "VIOLATED" if bad else "COMPLIANT",
                "; ".join(bad) or "多副本分布达标", {"pods": pods})
        elif n in critical:
            peers = set()
            for p in pods:
                peers |= p0_nodes.get(p["node"], set())
            peers.discard(n)
            add("ARCH-011", n, "VIOLATED" if peers else "COMPLIANT",
                f"单副本 P0 与其他 P0 共置: {sorted(peers)}" if peers
                else "单副本 P0 无其他 P0 共置", {"pods": pods, "peers": sorted(peers)})
        else:
            add("ARCH-011", n, "EXCLUDE",
                "非 P0 单副本无共置判定前提（与 tt v1.1 语义一致）", {"pods": pods})
        # DEP-001 滚动更新
        has_r = any(c["readiness"] for c in f["containers"])
        add("DEP-001", n, "COMPLIANT" if has_r else "VIOLATED",
            "readiness 探针在位" if has_r else "无任何 readiness 探针",
            {"probes": {c["container"]: c["readiness"] for c in f["containers"]}})
        # DEP-004 期望/观测一致
        diffs = dep004_diff(cfg, n, f)
        if diffs is not None:
            add("DEP-004", n, "VIOLATED" if diffs else "COMPLIANT",
                "; ".join(diffs) or "manifest 与 live 关键字段一致",
                {"diffs": diffs})
        # OBS-003 指标覆盖
        instrumented = any(c["instrumented"] for c in f["containers"])
        if n in red:
            add("OBS-003", n, "COMPLIANT", "RED 序列在位（Prometheus 独立查询）",
                {"red": True})
        elif instrumented:
            add("OBS-003", n, "EXCLUDE",
                "已插桩但无 RED 序列（零流量不可归因），缺测不定罪",
                {"red": False, "instrumented": True})
        else:
            add("OBS-003", n, "VIOLATED",
                "无 RED 序列且无 OTel 插桩，指标覆盖实测缺失",
                {"red": False, "instrumented": False})
        # SCA-001 / SCA-002（无状态 serving）
        if n not in stateful:
            ok = n in hpas or reps > 1
            add("SCA-001", n, "COMPLIANT" if ok else "VIOLATED",
                "HPA 在位或多副本" if ok else f"单副本 replicas={reps} 且无 HPA",
                {"hpa": n in hpas, "replicas": reps})
        # SCA-002：requests 与 limits 均声明即 C（三系统冻结一致语义；
        # otel 普遍缺 cpu requests 属部分声明，该语义下不计缺失，边界已披露）
        missing = []
        for c in f["containers"]:
            if c["role"] != "app":
                continue
            if not c["requests"] or not c["limits"]:
                missing.append(f"{c['container']} requests/limits 未声明")
        add("SCA-002", n, "VIOLATED" if missing else "COMPLIANT",
            "; ".join(missing) or "app 容器 requests/limits 均已声明",
            {"missing": missing})

    # 与现 GT 差分
    gt = yaml.safe_load(open(ROOT / f"benchmarks/ground_truth/{cfg['gt']}"))
    gt_map = {(e["contract_id"], e["target"]): e["expected_state"] for e in gt}
    diff = {"NEW": [], "REVIEW": [], "OK": 0, "EXCLUDE": []}
    for p in proposals:
        key = (p["contract_id"], p["target"])
        if p["suggested_state"] in ("EXCLUDE", "PENDING"):
            diff["EXCLUDE"].append(p)
        elif key not in gt_map:
            diff["NEW"].append(p)
        elif gt_map[key] != p["suggested_state"]:
            p["gt_state"] = gt_map[key]
            diff["REVIEW"].append(p)
        else:
            diff["OK"] += 1
    return {"namespace": ns, "serving_count": len(serving),
            "graph_edges": len(g.edges), "cycles": cycles,
            "proposals": proposals, "diff": diff}


def main():
    # 可选系统过滤（如 `python audit_static_grid_3sys.py tt`）：仅审计指定系统
    # 并合并入现有 grid JSON（保留其余系统上次填充图的结果，避免空闲回归 PENDING）。
    import sys
    sel = [a for a in sys.argv[1:] if a in SYSTEMS]
    targets = {k: v for k, v in SYSTEMS.items() if not sel or k in sel}
    dst = ROOT / "runs/gt-static-grid-3sys.json"
    if sel and dst.exists():
        out = json.loads(dst.read_text())
        out.setdefault("systems", {})
        out["collected_at"] = time.time()
    else:
        out = {"collected_at": time.time(), "systems": {}}
    for name, cfg in targets.items():
        print(f"==== {name} ({cfg['ns']}) ====")
        r = audit_system(name, cfg)
        out["systems"][name] = r
        d = r["diff"]
        print(f"  serving={r['serving_count']} edges={r['graph_edges']} "
              f"cycles={len(r['cycles'])}")
        print(f"  OK={d['OK']} NEW={len(d['NEW'])} REVIEW={len(d['REVIEW'])} "
              f"EXCLUDE={len(d['EXCLUDE'])}")
        for p in d["REVIEW"]:
            print(f"  REVIEW {p['contract_id']} {p['target']}: "
                  f"GT={p['gt_state']} vs 审计={p['suggested_state']} — {p['rationale'][:80]}")
        nc = Counter((p["contract_id"], p["suggested_state"]) for p in d["NEW"])
        for (cid, st), n in sorted(nc.items()):
            print(f"  NEW {cid} {st}: {n}")
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"\n-> {dst}")


if __name__ == "__main__":
    main()