#!/usr/bin/env python3
"""online-boutique ARCH-008 全网格独立审计（GT v8 扩覆盖提议）。

背景：boutique GT v7 无 ARCH-008 裁决（覆盖缺口）；tt/otel GT 均有
ARCH-008 网格。修复 F（container_usage metrics-server 兜底）使 CNAA 首次
产出 ARCH-008 判定，需按同一契约语义独立补齐 boutique 网格。

独立采集（不 import CNAA 模块、不读 CNAA run 产物）：
  - kubectl deploy/sts 容器 requests/limits（OBSERVED 配置）
  - kubectl top pods --containers 6 轮×15s 峰值（与 tt 审计同口径；
    boutique loadgenerator 常驻流量保证非空闲窗）
规则（契约 check_params 唯一来源）：waste_ratio=0.3 / limit_ratio=0.7：
  - 缺 request → issue；peak < 0.3×request → 浪费 issue；
    peak >= 0.7×limit → 逼近上限 issue
  - 有 issue → V；无 issue 且全测 → C；usage 缺测且无其他 issue → EXCLUDE
范围：全部工作负载（deploy+sts，含 loadgenerator/redis-cart，与 CNAA
评估范围同口径；infra 豁免不适用于 boutique——画像无 infra 标记）。
用法：python audit_boutique_arch008.py  # 产出 runs/gt-boutique-arch008-audit.json
"""
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "runs/gt-boutique-arch008-audit.json"
NS = "online-boutique"
WASTE, LIMIT = 0.3, 0.7  # 契约 ARCH-008 check_params（冻结）


def kc(*args, timeout=90):
    return subprocess.run(["kubectl", *args], capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def parse_q(s):
    m = re.match(r"^(\d+(?:\.\d+)?)([a-zA-Z]*)$", str(s))
    if not m:
        return None
    v, u = float(m.group(1)), m.group(2)
    return v * {"": 1, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9,
                "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3}.get(u, 1)


def workloads():
    facts = {}
    for kind in ("deploy", "sts"):
        d = json.loads(kc("-n", NS, "get", kind, "-o", "json"))
        for x in d["items"]:
            name = x["metadata"]["name"]
            conts = []
            for c in x["spec"]["template"]["spec"]["containers"]:
                res = c.get("resources", {})
                conts.append({"container": c["name"],
                              "requests": res.get("requests", {}),
                              "limits": res.get("limits", {})})
            facts[name] = conts
    return facts


def pod_owners():
    """pod→工作负载归一（ownerReferences rs→deploy 去哈希后缀）。

    boutique 多服务容器同名 server，必须按 pod 归属聚合，
    不能按容器名跨服务取峰值。
    """
    owners = {}
    d = json.loads(kc("-n", NS, "get", "pods", "-o", "json"))
    for p in d["items"]:
        ref = (p["metadata"].get("ownerReferences") or [{}])[0]
        name = ref.get("name", "")
        if ref.get("kind") == "ReplicaSet":
            name = name.rsplit("-", 1)[0]
        owners[p["metadata"]["name"]] = name
    return owners


def sample_usage(owners, rounds=6, interval=15):
    peak = {}
    for i in range(rounds):
        out = kc("top", "pods", "-n", NS, "--containers", "--no-headers")
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) < 4:
                continue
            pod, cont, cpu, mem = parts[:4]
            wl = owners.get(pod)
            if not wl:
                continue
            c, m = parse_q(cpu) or 0, parse_q(mem) or 0
            slot = peak.setdefault((wl, cont), {"cpu": 0.0, "memory": 0.0})
            slot["cpu"] = max(slot["cpu"], c)
            slot["memory"] = max(slot["memory"], m)
        if i < rounds - 1:
            time.sleep(interval)
    return peak


def main():
    facts = workloads()
    usage = sample_usage(pod_owners())
    proposals = []
    for name, conts in sorted(facts.items()):
        issues, unmeasured = [], []
        for c in conts:
            sample = usage.get((name, c["container"]))
            for metric in ("cpu", "memory"):
                req = c["requests"].get(metric)
                lim = c["limits"].get(metric)
                if not req:
                    issues.append(f"{c['container']} has no {metric} request")
                if not sample:
                    if req or lim:
                        unmeasured.append(f"{c['container']}/{metric}")
                    continue
                peak = sample[metric]
                if req and peak < parse_q(req) * WASTE:
                    issues.append(f"{c['container']} peak {metric} below {WASTE:.0%} of request")
                if lim and peak >= parse_q(lim) * LIMIT:
                    issues.append(f"{c['container']} peak {metric} reaches {LIMIT:.0%} of limit")
        if issues:
            state = "VIOLATED"
            rationale = f"{len(issues)} 项问题: " + "; ".join(issues)
        elif unmeasured:
            state = "EXCLUDE"
            rationale = f"usage 缺测（{unmeasured}），缺测不定罪"
        else:
            state = "COMPLIANT"
            rationale = "requests/limits 在位且峰值利用率无浪费/逼近上限"
        proposals.append({"contract_id": "ARCH-008", "target": name,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": {"issues": issues, "unmeasured": unmeasured}})
    out = {"date": "2026-12-20", "workloads": len(facts), "proposals": proposals}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    from collections import Counter
    print("states:", Counter(p["suggested_state"] for p in proposals))
    for p in proposals:
        print(f"  {p['target']}: {p['suggested_state']} | {p['rationale'][:110]}")
    print(f"written {OUT}")


if __name__ == "__main__":
    main()