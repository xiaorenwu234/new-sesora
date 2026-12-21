#!/usr/bin/env python3
"""分批拉起 train-ticket 剩余 ts-* 服务并监控就绪/CrashLoop/OOM。

每批 BATCH 个，scale 到 1 后等待最多 WAIT_S 秒就绪；
报告未就绪 pod 的退出原因（OOMKilled/Error），便于定位。
"""
import json
import subprocess
import time

NS = "train-ticket"
BATCH = 4
WAIT_S = 200
DONE = {"ts-verification-code-service", "ts-auth-service", "ts-user-service",
        "ts-contacts-service", "ts-config-service", "ts-gateway-service",
        "ts-basic-service", "ts-station-service"}


def kc(*a):
    return subprocess.run(["kubectl", *a], capture_output=True, text=True)


def pending():
    deps = json.loads(kc("get", "deploy", "-n", NS, "-o", "json").stdout)
    out = []
    for d in deps["items"]:
        n = d["metadata"]["name"]
        if n.startswith("ts-") and n not in DONE and d["spec"]["replicas"] == 0:
            out.append(n)
    return sorted(out)


def pod_health():
    pods = json.loads(kc("get", "pods", "-n", NS, "-o", "json").stdout)
    bad = {}
    ready = set()
    for p in pods["items"]:
        n = p["metadata"]["name"]
        if not n.startswith("ts-"):
            continue
        css = p["status"].get("containerStatuses", [])
        if css and all(c.get("ready") for c in css):
            ready.add(n.rsplit("-", 2)[0])
        for c in css:
            ls = c.get("lastState", {}).get("terminated")
            if ls and ls.get("exitCode") not in (0, None):
                bad[n] = f"{ls.get('reason')}/exit{ls.get('exitCode')}"
            if c.get("state", {}).get("waiting", {}).get("reason") == "CrashLoopBackOff":
                bad[n] = "CrashLoopBackOff"
    return ready, bad


def main():
    todo = pending()
    print(f"remaining {len(todo)} services", flush=True)
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        for s in batch:
            kc("scale", "deploy", s, "-n", NS, "--replicas=1")
        print(f"\n=== batch {i//BATCH+1}: {', '.join(batch)}", flush=True)
        t0 = time.time()
        while time.time() - t0 < WAIT_S:
            time.sleep(15)
            ready, bad = pod_health()
            not_ready = [s for s in batch if s not in ready]
            if not not_ready:
                break
        ready, bad = pod_health()
        ok = [s for s in batch if s in ready]
        nr = [s for s in batch if s not in ready]
        print(f"  ready {len(ok)}/{len(batch)}; not-ready: {nr}", flush=True)
        for s in nr:
            rel = [f"{n}={r}" for n, r in bad.items() if n.startswith(s)]
            if rel:
                print("   ", "; ".join(rel[:3]), flush=True)
    ready, bad = pod_health()
    print(f"\n=== FINAL: {len(ready)} ts services ready ===", flush=True)
    still = [s for s in pending()]
    print("still replicas=0:", still, flush=True)


if __name__ == "__main__":
    main()