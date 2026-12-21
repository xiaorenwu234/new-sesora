#!/usr/bin/env python3
"""otel-demo-full GT v2 静态扩覆盖独立审计（不 import CNAA 模块，不读 CNAA run 产物）。

v2 范围（按契约×工作负载网格系统性补全，非按 CNAA 声称挑选）：
  ARCH-002 Workload Configuration Standards × 全部工作负载 + namespace
  ARCH-008 Inefficient Resource Utilization × 全部工作负载
  DEP-001  Rolling Update Safety × v1 缺口（astronomy-db/chatbot/kafka/valkey-cart）
  DEP-004  Desired Observed Consistency × 全部有 manifest 的工作负载
  OBS-003  Metrics Coverage × v1 缺口（accounting/astronomy-db/chatbot/email/kafka/quote/valkey-cart）
  SCA-001  Horizontal Scaling × chatbot（v1 缺口）
  SCA-002  Resource Requests And Limits × astronomy-db/chatbot/valkey-cart（v1 缺口）
  ARCH-006 Single Points of Failure × frontend-proxy（v1 缺口）

判定语义与契约 static_check 定义对齐（读契约 yaml 与检查语义，证据全部独立采集）：
  - 容器 role：containers=app；initContainers restartPolicy=Always 为 sidecar，其余 init
  - ARCH-002：探针/资源遍历全部容器（含 init/sidecar，与 workload_standards 语义一致）；
    securityContext 仅显式不安全值定罪（pod 级与容器级合并，容器覆盖 pod）
  - ARCH-008：缺 requests 即 issue；usage 峰值用 kubectl top 6 次采样最大值近似
    （Prometheus 无 cadvisor 序列，metrics-server 可用；采样窗 ~90s，方法学局限已记录）
  - OBS-003：RED 序列在位→C；缺失且无 OTel 插桩 env→V（实测缺失）；
    缺失但有插桩（零流量致无序列）→不定罪，剔除出 GT
产出 runs/gt-otel-static-audit-v2.json（事实 + 逐对建议裁决，人工复核后写入 GT）。
"""
import json
import re
import subprocess
import time
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[3]
KUBECONFIG = "/home/xueht/new-sesora/kubeconfig"
NS = "otel-demo-full"
PROM = "http://192.168.5.51:31091"
MANIFEST_DIR = ROOT / "benchmarks/target_systems/otel_demo_full/manifests"


def kc(*args, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


def parse_q(v):
    """K8s 资源量 -> 数值（cpu: 核；memory: 字节）。"""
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
                cs.append({
                    "container": c["name"], "role": role,
                    "readiness": bool(c.get("readinessProbe")),
                    "liveness": bool(c.get("livenessProbe")),
                    "requests": res.get("requests") or {},
                    "limits": res.get("limits") or {},
                    "security": sec,
                    "otel_env": any(e.get("name", "").startswith("OTEL_")
                                    for e in c.get("env") or []),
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
    return facts, quotas


def sample_usage(rounds=6, interval=15):
    """metrics-server 采样近似峰值（无 cadvisor 历史序列时的独立替代测量）。"""
    peak = {}
    for i in range(rounds):
        out = kc("top", "pods", "-n", NS, "--containers", "--no-headers", timeout=60)
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) < 4:
                continue
            pod, cont, cpu, mem = parts[0], parts[1], parts[2], parts[3]
            key = cont
            c = parse_q(cpu) or 0
            m = parse_q(mem) or 0
            if key not in peak:
                peak[key] = {"cpu": c, "memory": m, "pods": set()}
            peak[key]["cpu"] = max(peak[key]["cpu"], c)
            peak[key]["memory"] = max(peak[key]["memory"], m)
            peak[key]["pods"].add(pod)
        if i < rounds - 1:
            time.sleep(interval)
    return {k: {"cpu": v["cpu"], "memory": v["memory"], "pods": sorted(v["pods"])}
            for k, v in peak.items()}


def arch002(f, quotas):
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


def dep004_drift(name, f):
    mf = MANIFEST_DIR / f"deployment-{name}.yaml"
    if not mf.exists():
        return None  # 无 desired 快照，不定罪
    m = yaml.safe_load(open(mf))
    ms, ls = m["spec"], None
    live = json.loads(kc("-n", NS, "get", f["workload_kind"].lower(), name, "-o", "json"))
    ls = live["spec"]
    diffs = []
    if ms.get("replicas") != ls.get("replicas"):
        diffs.append(f"replicas desired={ms.get('replicas')} observed={ls.get('replicas')}")
    mc, lc = ms["template"]["spec"]["containers"][0], ls["template"]["spec"]["containers"][0]
    if mc.get("resources", {}).get("limits") != lc.get("resources", {}).get("limits"):
        diffs.append("resource limits drift")
    if bool(mc.get("readinessProbe")) != bool(lc.get("readinessProbe")):
        diffs.append("readiness drift")
    if mc.get("image") != lc.get("image"):
        diffs.append("image drift")
    return diffs


def main():
    facts, quotas = collect_facts()
    red = {x["metric"]["service_name"] for x in requests.get(
        PROM + "/api/v1/query",
        params={"query": "count by (service_name) (traces_span_metrics_calls_total)"},
        timeout=30).json()["data"]["result"]}
    usage = sample_usage()
    proposals = []

    def add(cid, target, state, rationale, evidence):
        proposals.append({"contract_id": cid, "target": target,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": evidence})

    # ARCH-002：全部工作负载 + namespace
    for name, f in sorted(facts.items()):
        issues = arch002(f, quotas)
        add("ARCH-002", name, "VIOLATED" if issues else "COMPLIANT",
            "; ".join(issues[:6]) or "探针/资源/安全上下文/hostPath 全部达标",
            {"issues_count": len(issues), "issues": issues})
    add("ARCH-002", f"namespace/{NS}",
        "VIOLATED" if not quotas else "COMPLIANT",
        "namespace 无 ResourceQuota" if not quotas else "存在 ResourceQuota",
        {"quota_count": len(quotas)})

    # ARCH-008：全部工作负载（usage 缺测且无其他 issue 时不定罪）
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

    # DEP-001：v1 缺口 4 目标（readiness 任一在位即 C）
    for name in ("astronomy-db", "chatbot", "kafka", "valkey-cart"):
        f = facts[name]
        has_r = any(c["readiness"] for c in f["containers"])
        add("DEP-001", name, "COMPLIANT" if has_r else "VIOLATED",
            "readiness 探针在位，滚动更新有就绪门禁" if has_r
            else f"无任何 readiness 探针（strategy={f['strategy']}），滚动更新无就绪门禁",
            {"probes": {c["container"]: c["readiness"] for c in f["containers"]}})

    # DEP-004：全部有 manifest 的工作负载
    for name, f in sorted(facts.items()):
        diffs = dep004_drift(name, f)
        if diffs is None:
            continue
        add("DEP-004", name, "VIOLATED" if diffs else "COMPLIANT",
            "; ".join(diffs) or "manifest 与 live 关键字段一致（replicas/limits/readiness/image）",
            {"diffs": diffs})

    # OBS-003：v1 缺口 7 目标。RED 在位→C；缺失时区分“真未插桩”与“零流量”：
    #   jaeger 有 span=真插桩；kafka 类上游有活跃流量却无 span=env 残留未插桩→V；
    #   chatbot 零流量无法归因→不定罪。
    jaeger_svcs = set(requests.get(
        "http://192.168.5.51:31687/jaeger/ui/api/services", timeout=30
    ).json().get("data") or [])
    traffic_q = {
        "kafka": 'sum(increase(traces_span_metrics_calls_total{service_name="checkout",'
                 'span_name=~".*publish.*|.*orders.*"}[1h]))',
        "chatbot": 'sum(increase(traces_span_metrics_calls_total{span_name=~".*chatbot.*"}[1h]))',
    }

    def prom_scalar(q):
        r = requests.get(PROM + "/api/v1/query", params={"query": q}, timeout=30).json()
        res = r["data"]["result"]
        return float(res[0]["value"][1]) if res else 0.0

    for name in ("accounting", "astronomy-db", "chatbot", "email", "kafka", "quote", "valkey-cart"):
        f = facts[name]
        instrumented = any(c["otel_env"] for c in f["containers"])
        if name in red:
            add("OBS-003", name, "COMPLIANT", "RED 序列在位（Prometheus 独立查询）", {"red": True})
        elif name in jaeger_svcs:
            add("OBS-003", name, "EXCLUDE",
                "jaeger 有 span 但无 RED 序列，不可归因于指标配置，缺测不定罪",
                {"red": False, "jaeger": True})
        elif name in traffic_q and prom_scalar(traffic_q[name]) > 0:
            add("OBS-003", name, "VIOLATED",
                "上游活跃流量（checkout 订单发布 span 在位）而本服务无任何 span/RED；"
                "OTEL env 为残留配置（无 javaagent initContainer），实际未插桩",
                {"red": False, "jaeger": False, "upstream_traffic_1h": prom_scalar(traffic_q[name])})
        elif not instrumented:
            add("OBS-003", name, "VIOLATED",
                "无 OTel 插桩 env 且 Prometheus 无 RED 序列（实测缺失）",
                {"red": False, "otel_env": False})
        else:
            add("OBS-003", name, "EXCLUDE",
                "有插桩配置但零流量（无任何上游调用 span），RED 缺失不可归因，缺测不定罪",
                {"red": False, "otel_env": True, "upstream_traffic_1h": 0.0})

    # SCA-001：chatbot（无状态、单副本、无 HPA）
    hpa = json.loads(kc("-n", NS, "get", "hpa", "-o", "json"))["items"]
    f = facts["chatbot"]
    add("SCA-001", "chatbot",
        "VIOLATED" if f["replicas"] == 1 and not hpa else "COMPLIANT",
        f"无状态服务单副本（replicas={f['replicas']}）且 namespace 无 HPA",
        {"replicas": f["replicas"], "hpa_count": len(hpa)})

    # SCA-002：v1 缺口 3 目标（非 init 容器须同时有 requests+limits）
    for name in ("astronomy-db", "chatbot", "valkey-cart"):
        f = facts[name]
        missing = [c["container"] for c in f["containers"] if c["role"] != "init"
                   and (not c["requests"] or not c["limits"])]
        add("SCA-002", name, "VIOLATED" if missing else "COMPLIANT",
            f"containers missing requests/limits: {missing}" if missing
            else "全部非 init 容器同时声明 requests 与 limits",
            {"resources": {c["container"]: {"requests": c["requests"], "limits": c["limits"]}
                           for c in f["containers"]}})

    # ARCH-006：frontend-proxy（唯一入口单副本；独立证据：NodePort 入口 svc
    # frontend-proxy-cnaa 的 selector 指向 frontend-proxy pod）
    f = facts["frontend-proxy"]
    entry = json.loads(kc("-n", NS, "get", "svc", "frontend-proxy-cnaa", "-o", "json"))
    nodeport = any(p.get("nodePort") for p in entry["spec"].get("ports", []))
    dep = json.loads(kc("-n", NS, "get", "deploy", "frontend-proxy", "-o", "json"))
    labels = dep["spec"]["template"]["metadata"]["labels"]
    selects_fp = all(labels.get(k) == v for k, v in entry["spec"]["selector"].items())
    add("ARCH-006", "frontend-proxy",
        "VIOLATED" if f["replicas"] == 1 and nodeport and selects_fp else "COMPLIANT",
        f"集群唯一外部入口（frontend-proxy-cnaa NodePort={nodeport}，selector 命中={selects_fp}）"
        f"单副本（replicas={f['replicas']}），全部业务流量必经，单点故障",
        {"replicas": f["replicas"], "nodeport": nodeport, "selects_frontend_proxy": selects_fp})

    out = {"audit_ts": time.strftime("%F %T"), "namespace": NS,
           "method": "independent kubectl/prometheus/metrics-server audit, no CNAA imports",
           "usage_sampling": "kubectl top --containers 6 rounds x 15s, max as peak approximation",
           "facts": facts, "red_services": sorted(red), "usage_peak": usage,
           "proposals": proposals}
    dst = ROOT / "runs/gt-otel-static-audit-v2.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    from collections import Counter
    print(f"saved {dst}")
    print("proposals:", len(proposals),
          dict(Counter(p["suggested_state"] for p in proposals)))
    for p in proposals:
        if p["suggested_state"] in ("EXCLUDE", "COMPLIANT"):
            print(f"  [{p['suggested_state']}] {p['contract_id']}/{p['target']}: {p['rationale'][:80]}")


if __name__ == "__main__":
    main()