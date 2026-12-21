#!/usr/bin/env python3
"""online-boutique ARCH-002 全网格独立审计（GT v9 扩覆盖提议）。

背景：boutique GT v8 的 ARCH-002 仅有 namespace 级裁决（ResourceQuota），
无逐工作负载网格；tt/otel GT 均有 ARCH-002 全工作负载网格（覆盖缺口）。
CNAA live-agent-15 对 loadgenerator 产出 ARCH-002 V 声称，需按同一契约
语义独立补齐 boutique 网格。

独立采集（不 import CNAA 模块、不读 CNAA run 产物）：
  - kubectl deploy/sts 全容器探针/requests/limits/securityContext/hostPath
规则（与 audit_tt_static.py arch002 / audit_otel_static_v2.py 完全同语义）：
  - 探针/资源遍历全部容器（含 init/sidecar，K8s 配置标准对 init 同样要求
    声明式完备；tt/otel 冻结 GT 均按此口径）
  - securityContext 仅显式不安全值定罪（缺省 None 不定罪）
  - hostPath 卷 → issue；有 issue → V，无 issue → C
范围：全部工作负载（deploy+sts，含 loadgenerator/redis-cart，与 CNAA
评估范围同口径；boutique 画像无 infra 标记）。namespace 级已有裁决不重复审。
用法：python audit_boutique_arch002.py  # 产出 runs/gt-boutique-arch002-audit.json
"""
import json
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "runs/gt-boutique-arch002-audit.json"
NS = "online-boutique"


def kc(*args, timeout=90):
    return subprocess.run(["kubectl", *args], capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def containers_of(tpl):
    out = [(c, "app") for c in tpl.get("containers") or []]
    for c in tpl.get("initContainers") or []:
        out.append((c, "sidecar" if c.get("restartPolicy") == "Always" else "init"))
    return out


def collect_facts():
    facts = {}
    for kind in ("deploy", "sts"):
        d = json.loads(kc("-n", NS, "get", kind, "-o", "json"))
        for x in d["items"]:
            tpl = x["spec"]["template"]["spec"]
            pod_sec = tpl.get("securityContext") or {}
            cs = []
            for c, role in containers_of(tpl):
                res = c.get("resources") or {}
                cs.append({"container": c["name"], "role": role,
                           "readiness": bool(c.get("readinessProbe")),
                           "liveness": bool(c.get("livenessProbe")),
                           "requests": res.get("requests") or {},
                           "limits": res.get("limits") or {},
                           "security": {**pod_sec, **(c.get("securityContext") or {})}})
            facts[x["metadata"]["name"]] = {
                "host_path": any(v.get("hostPath") for v in tpl.get("volumes") or []),
                "containers": cs}
    return facts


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


def main():
    facts = collect_facts()
    proposals = []
    for name, f in sorted(facts.items()):
        issues = arch002(f)
        state = "VIOLATED" if issues else "COMPLIANT"
        rationale = (f"{len(issues)} 项问题: " + "; ".join(issues)) if issues \
            else "探针/requests/limits 完备，securityContext 无显式不安全值，无 hostPath"
        proposals.append({"contract_id": "ARCH-002", "target": name,
                          "suggested_state": state, "rationale": rationale,
                          "evidence": {"issues": issues}})
    out = {"date": "2026-12-20", "workloads": len(facts), "proposals": proposals}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print("states:", Counter(p["suggested_state"] for p in proposals))
    for p in proposals:
        print(f"  {p['target']}: {p['suggested_state']} | {p['rationale'][:110]}")
    print(f"written {OUT}")


if __name__ == "__main__":
    main()