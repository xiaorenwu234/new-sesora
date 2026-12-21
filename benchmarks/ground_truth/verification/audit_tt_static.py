#!/usr/bin/env python3
"""train-ticket GT v1 静态独立审计（不 import CNAA 模块，不读 CNAA run 产物）。

范围（按契约×工作负载网格系统性覆盖，非按 CNAA 声称挑选）：
  ARCH-002 Workload Configuration Standards × 全部工作负载 + namespace
  ARCH-008 Inefficient Resource Utilization × 全部工作负载
  ARCH-006 Single Points of Failure × 全部 serving 服务（trace 推导调用图 + dominator）
  ARCH-011 Physical Failure Domain Isolation × 全部服务（事实记录）
  DEP-001  Rolling Update Safety × 全部工作负载
  DEP-004  Desired Observed Consistency × 全部有 manifest 的工作负载
  OBS-003  Metrics Coverage × 全部服务
  SCA-001  Horizontal Scaling Capability × 全部无状态服务
  SCA-002  Resource Requests And Limits × 全部工作负载

判定语义与契约 static_check 定义对齐（证据全部独立采集）：
  - 容器 role：containers=app；initContainers restartPolicy=Always 为 sidecar，其余 init
  - ARCH-002：探针/资源遍历全部容器（含 init/sidecar）；securityContext 仅显式不安全值定罪
  - ARCH-008：缺 requests 即 issue；usage 峰值用 kubectl top 6 次采样最大值近似
  - ARCH-006：jaeger trace 推导服务级调用图（调用次数加权），虚拟根 + immediate
    dominators，支配子树加权份额 > criticality_share(0.1) 判关键；关键且 replicas<2 → V。
    流量源/infra（画像 infra_services）不在 serving 范围（与契约 requires 门禁同口径）
  - DEP-004：limits 规范化（{} 与 None 等价）后比较 app 容器；replicas/readiness/image
  - OBS-003：RED 在位→C；缺失且无插桩→V；缺失但有插桩（零流量）→不定罪剔除
  - SCA-001：HPA 或 replicas>1→C，否则 V（有状态 infra 不适用）
  - SCM 维度：example/train-ticket 为 tarball 解压非 git 仓库，repo 证据不可得，
    整维度无法独立裁决，不入 GT（方法学局限记录于审计文档）

产出 runs/gt-tt-static-audit.json（事实 + 逐对建议裁决，人工复核后写入 GT）。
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
NS = "train-ticket"
PROM = "http://192.168.5.51:31091"
JAEGER = "http://192.168.5.51:31687/jaeger/ui"
MANIFEST_DIR = ROOT / "benchmarks/target_systems/train_ticket/manifests"
PROFILE = yaml.safe_load(open(ROOT / "benchmarks/systems/train_ticket.yaml"))
INFRA = set(PROFILE.get("infra_services") or []) | {
    "nacos", "nacosdb-mysql", "rabbitmq", "tsdb-mysql"}
STATEFUL = set(PROFILE.get("stateful_services") or []) | INFRA
CRITICALITY_SHARE = 0.1   # 契约 check_params 定义值，非调参
MIN_REPLICAS = 2          # 契约 check_params 定义值


def kc(*args, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


def parse_q(v):
    if v is None:
        return None
    v = str(v)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([a-zA-Z]*)", v)
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2)
    if u == "m":
        return n / 1000
    mult = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
            "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "": 1}
    return n * mult.get(u, 1)


def containers_of(tpl):
    out = [(c, "app") for c in tpl.get("containers") or []]
    for c in tpl.get("initContainers") or []:
        out.append((c, "sidecar" if c.get("restartPolicy") == "Always" else "init"))
    return out


def collect_facts():
    facts = {}
    for kind, arg in (("Deployment", "deploy"), ("DaemonSet", "ds"), ("StatefulSet", "sts")):
        for d in json.loads(kc("-n", NS, "get", arg, "-o", "json"))["items"]:
            name = d["metadata"]["name"]
            spec, tpl = d["spec"], d["spec"]["template"]["spec"]
            cs = []
            pod_sec = tpl.get("securityContext") or {}
            for c, role in containers_of(tpl):
                sec = {**pod_sec, **(c.get("securityContext") or {})}
                res = c.get("resources") or {}
                envs = c.get("env") or []
                instrumented = any(
                    e.get("name", "").startswith("OTEL_") or
                    "-javaagent:" in (e.get("value") or "")
                    for e in envs)
                cs.append({
                    "container": c["name"], "role": role,
                    "readiness": bool(c.get("readinessProbe")),
                    "liveness": bool(c.get("livenessProbe")),
                    "requests": res.get("requests") or {},
                    "limits": res.get("limits") or {},
                    "security": sec,
                    "instrumented": instrumented,
                    "image": c.get("image"),
                })
            facts[name] = {
                "workload_kind": kind,
                "replicas": spec.get("replicas"),
                "ready": d.get("status", {}).get("readyReplicas"),
                "strategy": (spec.get("strategy") or spec.get("updateStrategy") or {}).get("type"),
                "host_path": any(v.get("hostPath") for v in tpl.get("volumes") or []),
                "containers": cs,
            }
    quotas = json.loads(kc("-n", NS, "get", "resourcequota", "-o", "json"))["items"]
    hpas = {h["spec"]["scaleTargetRef"]["name"]
            for h in json.loads(kc("-n", NS, "get", "hpa", "-o", "json"))["items"]}
    pods = json.loads(kc("-n", NS, "get", "pods", "-o", "json"))["items"]
    placement = {}
    for p in pods:
        if p.get("status", {}).get("phase") != "Running":
            continue
        owner = (p["metadata"].get("ownerReferences") or [{}])[0].get("name", "")
        rs = owner.rsplit("-", 1)[0] if owner else ""
        placement.setdefault(rs, []).append({
            "pod": p["metadata"]["name"],
            "node": p["spec"].get("nodeName"),
            "zone": (p["metadata"].get("labels") or {}).get(
                "topology.kubernetes.io/zone"),
        })
    return facts, quotas, hpas, placement


def sample_usage(rounds=6, interval=15):
    peak = {}
    for i in range(rounds):
        out = kc("top", "pods", "-n", NS, "--containers", "--no-headers", timeout=60)
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) < 4:
                continue
            pod, cont, cpu, mem = parts[0], parts[1], parts[2], parts[3]
            c, m = parse_q(cpu) or 0, parse_q(mem) or 0
            if cont not in peak:
                peak[cont] = {"cpu": c, "memory": m}
            peak[cont]["cpu"] = max(peak[cont]["cpu"], c)
            peak[cont]["memory"] = max(peak[cont]["memory"], m)
        if i < rounds - 1:
            time.sleep(interval)
    return peak


def arch002(f):
    issues = []
    for c in f["containers"]:
        for p in ("readiness", "liveness"):
            if not c[p]:
                issues.append(f"{c['container']} missing {p} probe")
        for field in ("requests", "limits"):
            missing = {"cpu", "memory"} - c[field].keys()
            if missing:
                issues.append(f"{c['container']} missing {field}: {', '.join(sorted(missing))}")
        sec, caps = c["security"], c["security"].get("capabilities") or {}
        for cond, msg in (
            (sec.get("runAsUser") == 0 or sec.get("runAsNonRoot") is False, "allows running as root"),
            (sec.get("privileged") is True, "runs privileged"),
            (sec.get("allowPrivilegeEscalation") is True, "allows privilege escalation"),
            (sec.get("readOnlyRootFilesystem") is False, "has a writable root filesystem"),
            ("ALL" in (caps.get("add") or []), "adds all capabilities"),
            (bool(caps.get("add")) and "ALL" not in (caps.get("drop") or []),
             "adds capabilities without dropping ALL"),
        ):
            if cond:
                issues.append(f"{c['container']} {msg}")
    if f["host_path"]:
        issues.append("workload uses a hostPath volume")
    return issues


def arch008(f, usage):
    issues, unmeasured = [], []
    for c in f["containers"]:
        sample = usage.get(c["container"])
        for metric in ("cpu", "memory"):
            req, lim = c["requests"].get(metric), c["limits"].get(metric)
            if not req:
                issues.append(f"{c['container']} has no {metric} request")
            if not sample:
                if req or lim:
                    unmeasured.append(f"{c['container']}/{metric}")
                continue
            peak = sample[metric]
            if req and peak < parse_q(req) * 0.3:
                issues.append(f"{c['container']} peak {metric} below 30% of request")
            if lim and peak >= parse_q(lim) * 0.7:
                issues.append(f"{c['container']} peak {metric} reaches 70% of limit")
    return issues, unmeasured


def canon_limits(limits):
    return tuple(sorted((limits or {}).items()))


def dep004_drift(name, f):
    mf = MANIFEST_DIR / f"deployment-{name}.yaml"
    if not mf.exists():
        mf = MANIFEST_DIR / f"{f['workload_kind'].lower()}-{name}.yaml"
    if not mf.exists():
        return None
    m = yaml.safe_load(open(mf))
    ms = m["spec"]
    live = json.loads(kc("-n", NS, "get", f["workload_kind"].lower(), name, "-o", "json"))
    ls = live["spec"]
    diffs = []
    if ms.get("replicas") != ls.get("replicas"):
        diffs.append(f"replicas desired={ms.get('replicas')} observed={ls.get('replicas')}")
    mc = ms["template"]["spec"]["containers"][0]
    lc = ls["template"]["spec"]["containers"][0]
    if canon_limits(mc.get("resources", {}).get("limits")) != \
            canon_limits(lc.get("resources", {}).get("limits")):
        diffs.append("resource limits drift")
    if bool(mc.get("readinessProbe")) != bool(lc.get("readinessProbe")):
        diffs.append("readiness drift")
    if mc.get("image") != lc.get("image"):
        diffs.append("image drift")
    return diffs


def trace_call_graph(limit=800):
    """jaeger trace 推导服务级调用图（CHILD_OF 跨服务边，调用次数加权）。"""
    edges = Counter()
    seen = set()
    entry = "ts-gateway-service"
    r = requests.get(f"{JAEGER}/api/traces", params={
        "service": entry, "limit": limit, "lookback": "2h"}, timeout=60)
    for tr in r.json().get("data", []):
        tid = tr.get("traceID")
        if tid in seen:
            continue
        seen.add(tid)
        proc_svc = {pid: p.get("serviceName", "?")
                    for pid, p in tr.get("processes", {}).items()}
        spans = {sp["spanID"]: sp for sp in tr.get("spans", [])}
        for sp in tr.get("spans", []):
            svc = proc_svc.get(sp.get("processID"))
            for ref in sp.get("references", []):
                if ref.get("refType") != "CHILD_OF":
                    continue
                parent = spans.get(ref.get("spanID"))
                if not parent:
                    continue
                psvc = proc_svc.get(parent.get("processID"))
                if psvc and svc and psvc != svc:
                    edges[(psvc, svc)] += 1
    g = nx.DiGraph()
    for (a, b), n in edges.items():
        g.add_edge(a, b, calls=n)
    return g


def arch006_critical(g):
    """dominator 加权份额判关键（与契约 single_point 同一定义，独立实现）。"""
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


def main():
    facts, quotas, hpas, placement = collect_facts()
    red = {x["metric"]["service_name"] for x in requests.get(
        PROM + "/api/v1/query",
        params={"query": "count by (service_name) (traces_span_metrics_calls_total)"},
        timeout=30).json()["data"]["result"]}
    usage = sample_usage()
    call_graph = trace_call_graph()
    share = arch006_critical(call_graph)
    proposals = []

    def add(cid, target, state, rationale, evidence):
        proposals.append({"contract_id": cid, "target": target,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": evidence})

    # ARCH-002：全部工作负载 + namespace
    for name, f in sorted(facts.items()):
        issues = arch002(f)
        add("ARCH-002", name, "VIOLATED" if issues else "COMPLIANT",
            "; ".join(issues[:6]) or "探针/资源/安全上下文/hostPath 全部达标",
            {"issues_count": len(issues), "issues": issues})
    add("ARCH-002", f"namespace/{NS}",
        "VIOLATED" if not quotas else "COMPLIANT",
        "namespace 无 ResourceQuota" if not quotas else "存在 ResourceQuota",
        {"quota_count": len(quotas)})

    # ARCH-008：全部工作负载
    for name, f in sorted(facts.items()):
        issues, unmeasured = arch008(f, usage)
        if issues:
            add("ARCH-008", name, "VIOLATED", "; ".join(issues[:6]),
                {"issues": issues, "unmeasured": unmeasured})
        elif unmeasured:
            add("ARCH-008", name, "EXCLUDE", f"usage 缺测（{unmeasured}），缺测不定罪",
                {"unmeasured": unmeasured})
        else:
            add("ARCH-008", name, "COMPLIANT", "requests 齐全且峰值利用率在合理区间",
                {"usage": {c["container"]: usage.get(c["container"]) for c in f["containers"]}})

    # ARCH-006：serving 服务（infra/流量源豁免），关键且单副本 → V
    for name, f in sorted(facts.items()):
        if name in INFRA or not name.startswith("ts-"):
            continue
        s = share.get(name, 0)
        critical = s > CRITICALITY_SHARE
        reps = f["replicas"] or 0
        if critical and reps < MIN_REPLICAS:
            add("ARCH-006", name, "VIOLATED",
                f"关键依赖（dominator 加权份额 {s:.2%}）单副本 replicas={reps}",
                {"share": round(s, 4), "replicas": reps})
        else:
            add("ARCH-006", name, "COMPLIANT",
                f"份额 {s:.2%} 未达关键阈值或副本数达标",
                {"share": round(s, 4), "replicas": reps})

    # ARCH-011：事实记录（单副本服务按契约语义无共置 issue；zone 缺测→不完备）
    nodes = Counter()
    for name, pods in placement.items():
        for p in pods:
            nodes[p["node"]] += 1
    for name, f in sorted(facts.items()):
        pods = placement.get(name, [])
        if len(pods) >= MIN_REPLICAS:
            cnt = Counter(p["node"] for p in pods)
            bad = [f"{c} replicas share node {n}" for n, c in cnt.items() if c >= MIN_REPLICAS]
            add("ARCH-011", name, "VIOLATED" if bad else "COMPLIANT",
                "; ".join(bad) or "多副本分布达标", {"pods": pods})
        else:
            add("ARCH-011", name, "EXCLUDE",
                "单副本无共置判定前提；zone 标签缺失不完备（契约 complete 语义）",
                {"pods": pods})

    # DEP-001：全部工作负载（任一 readiness 即 C）
    for name, f in sorted(facts.items()):
        has_r = any(c["readiness"] for c in f["containers"])
        add("DEP-001", name, "COMPLIANT" if has_r else "VIOLATED",
            "readiness 探针在位，滚动更新有就绪门禁" if has_r
            else f"无任何 readiness 探针（strategy={f['strategy']}），滚动更新无就绪门禁",
            {"probes": {c["container"]: c["readiness"] for c in f["containers"]}})

    # DEP-004：全部有 manifest 的工作负载（limits 规范化比对）
    for name, f in sorted(facts.items()):
        diffs = dep004_drift(name, f)
        if diffs is None:
            continue
        add("DEP-004", name, "VIOLATED" if diffs else "COMPLIANT",
            "; ".join(diffs) or "manifest 与 live 关键字段一致（replicas/limits/readiness/image）",
            {"diffs": diffs})

    # OBS-003：全部服务。RED 在位→C；缺失且无插桩→V；缺失但有插桩→剔除
    for name, f in sorted(facts.items()):
        if not name.startswith("ts-"):
            continue
        instrumented = any(c["instrumented"] for c in f["containers"])
        if name in red:
            add("OBS-003", name, "COMPLIANT", "RED 序列在位（Prometheus 独立查询）",
                {"red": True})
        elif instrumented:
            add("OBS-003", name, "EXCLUDE",
                "已插桩但无 RED 序列（零流量不可归因），缺测不定罪",
                {"red": False, "instrumented": True})
        else:
            add("OBS-003", name, "VIOLATED",
                "无 RED 序列且无 OTel 插桩（javaagent/OTEL_ env 均无），指标覆盖实测缺失",
                {"red": False, "instrumented": False})

    # SCA-001：无状态服务（有状态 infra 不适用）
    for name, f in sorted(facts.items()):
        if name in STATEFUL or not name.startswith("ts-"):
            continue
        ok = name in hpas or (f["replicas"] or 0) > 1
        add("SCA-001", name, "COMPLIANT" if ok else "VIOLATED",
            "HPA 在位或多副本" if ok else f"单副本 replicas={f['replicas']} 且无 HPA",
            {"hpa": name in hpas, "replicas": f["replicas"]})

    # SCA-002：全部工作负载（app 容器 requests+limits 齐全即 C）
    for name, f in sorted(facts.items()):
        missing = []
        for c in f["containers"]:
            if c["role"] != "app":
                continue
            for field in ("requests", "limits"):
                gap = {"cpu", "memory"} - c[field].keys()
                if gap:
                    missing.append(f"{c['container']} {field}: {','.join(sorted(gap))}")
        add("SCA-002", name, "VIOLATED" if missing else "COMPLIANT",
            "; ".join(missing) or "app 容器 requests/limits 齐全",
            {"missing": missing})

    out = {"namespace": NS, "collected_at": time.time(),
           "facts": facts, "usage_peak": usage,
           "call_graph_edges": [{"src": a, "dst": b, "calls": n}
                                for a, b, n in sorted(call_graph.edges(data="calls"))],
           "dominator_share": {k: round(v, 4) for k, v in sorted(share.items())},
           "red_services": sorted(red), "proposals": proposals}
    dst = ROOT / "runs/gt-tt-static-audit.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    stats = Counter((p["contract_id"], p["suggested_state"]) for p in proposals)
    print(f"审计完成: {len(proposals)} 条建议 -> {dst}")
    for (cid, st), n in sorted(stats.items()):
        print(f"  {cid} {st}: {n}")


if __name__ == "__main__":
    main()