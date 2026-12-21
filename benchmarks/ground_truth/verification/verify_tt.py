#!/usr/bin/env python3
"""train-ticket GT 独立验证 harness（ground_truth 资产，非评估实现）。

反循环论证约束：不 import 任何 CNAA 评估/实验模块，不读取任何 CNAA run 产物；
只通过 kubectl / locust CLI / Jaeger HTTP API 独立复现故障场景。
判定阈值唯一来源 = benchmarks/slo/train_ticket_slo.yaml（冻结 SLO）
与契约 oracle 语义；输出原始窗口指标 + 建议裁决，最终裁决人工复核后写入 GT。

子命令：
  net-delay   --fault X --ms 3000 --observe Y   下游延迟击穿上游 SLO（RES-001）
  loss        --fault X --percent 60 --observe Y 下游丢包隔离（RES-005）
  dep002      --svc X          双副本隔离 POD_TERMINATION 终止窗口丢请求
  pod-recovery --svc X         单副本删 pod 测恢复时长（RES-004，JVM 90s SLO）

安全围栏：只动 train-ticket 的 ts-* 业务服务；nacos/mysql/rabbitmq 禁止；
故障注入 <=180s；finally 保证 CR 清理与副本还原。
与 otel harness 同口径：持续背景负载（60 users）之上叠加 20 users 窗口负载。
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import time
import uuid
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[3]
KUBECONFIG = "/home/xueht/new-sesora/kubeconfig"
NS = "train-ticket"
JAEGER = "http://192.168.5.51:31687/jaeger/ui"
FRONTEND = "http://192.168.5.51:30467"
LOCUST_FILE = str(ROOT / "benchmarks" / "workloads" / "train_ticket_workload.py")
SLO = yaml.safe_load(open(ROOT / "benchmarks" / "slo" / "train_ticket_slo.yaml"))
PROTECTED = {"nacos", "nacosdb-mysql", "rabbitmq", "tsdb-mysql"}
OUT_BASE = ROOT / "runs"


def kubectl(*args, input_text=None, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, input=input_text, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def svc_selector_and_port(svc):
    try:
        d = json.loads(kubectl("-n", NS, "get", "svc", svc, "-o", "json"))
    except RuntimeError:
        d = json.loads(kubectl("-n", NS, "get", "deploy", svc, "-o", "json"))
        return d["spec"]["selector"]["matchLabels"], None
    sel = d["spec"]["selector"]
    ports = d["spec"].get("ports") or []
    tp = ports[0].get("targetPort") if ports else None
    port = tp if isinstance(tp, int) else (ports[0].get("port") if ports else None)
    return sel, port


def pods_of(svc):
    sel, _ = svc_selector_and_port(svc)
    lst = ",".join(f"{k}={v}" for k, v in sel.items())
    d = json.loads(kubectl("-n", NS, "get", "pods", "-l", lst, "-o", "json"))
    return [p for p in d["items"] if p["status"].get("phase") == "Running"]


def restart_count(svc):
    return sum(sum(c.get("restartCount", 0) for c in p["status"].get("containerStatuses", []))
               for p in pods_of(svc))


def scale(svc, n):
    kubectl("-n", NS, "scale", f"deploy/{svc}", f"--replicas={n}")
    # JVM 冷启动在高负载节点可达 10min（与 RES-004 600s 观察窗同口径）
    kubectl("-n", NS, "rollout", "status", f"deploy/{svc}", "--timeout=600s", timeout=620)


def db_maintenance():
    """实验前清理负载订单累积（幂等）：无索引全表扫曾致 order GC 风暴
    + CPU throttle → Nacos 心跳饿死被摘除 → 级联崩溃（见 FAIRNESS_AUDIT 第 4 节）。"""
    script = ROOT / "runs/gt-tt-db-maintenance.sh"
    p = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=180)
    if p.returncode != 0:
        raise RuntimeError(f"db maintenance failed: {p.stderr.strip()}")
    print("[db-maintenance]", p.stdout.strip().replace("\n", " | "))


# ---------- Jaeger 独立测量 ----------
def fetch_traces(service, t0, t1, limit=1000):
    params = {"service": service, "limit": limit,
              "start": int(t0 * 1e6), "end": int(t1 * 1e6)}
    for attempt in range(6):
        try:
            r = requests.get(JAEGER + "/api/traces", params=params, timeout=60)
            r.raise_for_status()
            return r.json().get("data", []) or []
        except Exception:
            if attempt == 5:
                raise
            time.sleep(5 * (attempt + 1))


def _is_error(span):
    for t in span.get("tags", []):
        k, v = t.get("key"), t.get("value")
        if k == "error" and v in (True, "true"):
            return True
        if k == "otel.status_code" and v == "ERROR":
            return True
        if k == "rpc.grpc.status_code" and str(v) not in ("0", "None"):
            return True
        if k == "http.status_code":
            try:
                if int(v) >= 500:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def window_stats(service, t0, t1):
    traces = fetch_traces(service, t0, t1)
    spans, errors, lats = 0, 0, []
    for tr in traces:
        proc = {pid: p.get("serviceName") for pid, p in tr.get("processes", {}).items()}
        for sp in tr.get("spans", []):
            if proc.get(sp.get("processID")) != service:
                continue
            if not (t0 * 1e6 <= sp.get("startTime", 0) <= t1 * 1e6):
                continue
            spans += 1
            lats.append(sp.get("duration", 0) / 1000.0)
            if _is_error(sp):
                errors += 1
    lats.sort()
    p99 = lats[min(int(len(lats) * 0.99), len(lats) - 1)] if lats else 0.0
    dur = max(t1 - t0, 1e-6)
    return {"service": service, "window": [t0, t1], "span_count": spans,
            "error_count": errors, "error_rate": errors / spans if spans else 0.0,
            "p99_latency_ms": round(p99, 1), "throughput_rps": spans / dur,
            "trace_sample_count": len(traces)}


def error_log_lines(svc, since_s):
    sel, _ = svc_selector_and_port(svc)
    lst = ",".join(f"{k}={v}" for k, v in sel.items())
    out = kubectl("-n", NS, "logs", "-l", lst, "--all-containers=true",
                  f"--since={int(since_s)}s", "--prefix=true", timeout=90)
    hits = [ln for ln in out.splitlines()
            if any(w in ln.lower() for w in ("error", "exception", "failed", "panic"))]
    return {"error_log_line_count": len(hits), "samples": hits[:8]}


# ---------- Locust ----------
def locust_bg(outdir, tag, users, duration_s):
    prefix = str(Path(outdir) / tag)
    p = subprocess.Popen(
        ["/home/xueht/miniconda3/envs/sesora/bin/locust", "-f", LOCUST_FILE,
         "--headless", "-H", FRONTEND,
         "-u", str(users), "-r", "5", "--run-time", f"{duration_s}s",
         "--csv", prefix, "--csv-full-history", "--only-summary"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p, prefix


def locust_window(prefix, t0, t1):
    req = fail = 0.0
    path = Path(prefix + "_stats_history.csv")
    if not path.exists():
        return {"error_rate": None, "requests": 0, "note": "history csv missing"}
    with open(path) as f:
        for row in csv.DictReader(f):
            if row.get("Name") != "Aggregated" or row.get("Type") != "":
                continue
            ts = float(row["Timestamp"])
            if t0 <= ts <= t1:
                req += float(row.get("Requests/s") or 0)
                fail += float(row.get("Failures/s") or 0)
    return {"error_rate": fail / req if req else None, "requests": round(req),
            "failures": round(fail, 1)}


# ---------- ChaosBlade CR（gt-tt- 前缀与 cnaa-/gt-otel- 隔离） ----------
def _blade_net(svc, action, extra, port):
    sel, _ = svc_selector_and_port(svc)
    name = f"gt-tt-{action}-{uuid.uuid4().hex[:8]}"
    matchers = [{"name": "namespace", "value": [NS]},
                {"name": "labels", "value": [f"{k}={v}" for k, v in sel.items()]},
                {"name": "interface", "value": ["eth0"]}] + extra
    if port:
        matchers.append({"name": "local-port", "value": [str(port)]})
    body = {"apiVersion": "chaosblade.io/v1alpha1", "kind": "ChaosBlade",
            "metadata": {"name": name},
            "spec": {"experiments": [{"scope": "pod", "target": "network",
                                      "action": action, "desc": "gt tt independent verify",
                                      "matchers": matchers}]}}
    kubectl("apply", "-f", "-", input_text=yaml.safe_dump(body))
    deadline = time.time() + 300
    while time.time() < deadline:
        cr = json.loads(kubectl("get", "chaosblades", name, "-o", "json"))
        sts = (cr.get("status") or {}).get("expStatuses") or []
        if sts and sts[0].get("state") in ("Success", "Running") and sts[0].get("success"):
            return name
        if sts and sts[0].get("state") == "Error":
            raise RuntimeError(f"blade error: {sts[0]}")
        time.sleep(3)
    raise RuntimeError("blade CR not effective in 300s")


def blade_destroy(name):
    kc = ["kubectl", "--kubeconfig", KUBECONFIG]
    subprocess.run(kc + ["delete", "chaosblades", name, "--wait=false",
                         "--ignore-not-found"], capture_output=True, text=True, timeout=60)
    deadline = time.time() + 90
    while time.time() < deadline:
        p = subprocess.run(kc + ["get", "chaosblades", name, "-o", "json"],
                           capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return
        time.sleep(3)
    subprocess.run(kc + ["patch", "chaosblades", name, "--type=merge",
                         "-p", '{"metadata":{"finalizers":null}}'],
                   capture_output=True, text=True, timeout=30)


def save(outdir, result):
    Path(outdir).mkdir(parents=True, exist_ok=True)
    with open(Path(outdir) / "result.json", "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def slo_err(svc):
    return SLO["services"].get(svc, {}).get("error_rate_max", 0.01)


def slo_p99(svc):
    return SLO["services"].get(svc, {}).get("p99_latency_ms_max", 2000)


# ---------- 网络故障（delay/loss）：基线 45s + 故障窗 dur + 恢复 60s ----------
def cmd_net(args):
    svc, percent = args.fault, args.percent
    assert svc not in PROTECTED and svc.startswith("ts-")
    db_maintenance()
    _, port = svc_selector_and_port(svc)
    observes = args.observe.split(",")
    kind = args.action
    outdir = OUT_BASE / f"gt-tt-{kind}-{svc}-{percent}"
    outdir.mkdir(parents=True, exist_ok=True)
    dur = args.duration
    restarts_before = {s: restart_count(s) for s in observes + [svc]}
    proc, prefix = locust_bg(outdir, "load", 20, 60 + dur + 90 + 180)
    name = None
    try:
        time.sleep(15)
        b0 = time.time()
        time.sleep(45)
        b1 = time.time()
        base = {s: window_stats(s, b0, b1) for s in observes + [svc]}
        base_loc = locust_window(prefix, b0, b1)
        extra = ([{"name": "time", "value": [str(percent)]}] if kind == "delay"
                 else [{"name": "percent", "value": [str(percent)]}])
        name = _blade_net(svc, kind, extra, port)
        f0 = time.time()
        time.sleep(dur)
        f1 = time.time()
        during = {s: window_stats(s, f0, f1) for s in observes + [svc]}
        during_loc = locust_window(prefix, f0, f1)
        logs = {s: error_log_lines(s, dur + 10) for s in observes}
        blade_destroy(name)
        name = None
        time.sleep(60)
        r0, r1 = f1 + 10, time.time()
        recovery = {s: window_stats(s, r0, r1) for s in observes}
        restarts_after = {s: restart_count(s) for s in observes + [svc]}
        proc.terminate()
        proc.wait(timeout=30)
        time.sleep(3)
        save(outdir, {"experiment": f"network_{kind}", "fault_target": svc,
                      "percent_or_ms": percent, "port": port, "duration_s": dur,
                      "baseline_window": [b0, b1], "fault_window": [f0, f1],
                      "baseline": base, "during": during, "recovery": recovery,
                      "baseline_locust": base_loc, "during_locust": during_loc,
                      "error_logs": logs,
                      "restart_delta": {s: restarts_after[s] - restarts_before[s]
                                        for s in restarts_before},
                      "slo": {s: {"error_rate_max": slo_err(s),
                                  "p99_latency_ms_max": slo_p99(s)} for s in observes}})
    finally:
        if name:
            blade_destroy(name)
        if proc.poll() is None:
            proc.terminate()


# ---------- DEP-002 终止窗口（双副本隔离容量因素） ----------
def cmd_dep002(args):
    svc = args.svc
    assert svc not in PROTECTED and svc.startswith("ts-")
    db_maintenance()
    outdir = OUT_BASE / f"gt-tt-dep002-{svc}"
    outdir.mkdir(parents=True, exist_ok=True)
    proc = prefix = None
    try:
        scale(svc, 2)
        proc, prefix = locust_bg(outdir, "load", 20, 240)
        time.sleep(15)
        b0, b1 = time.time(), time.time() + 30
        time.sleep(31)
        pods = pods_of(svc)
        victim = min(pods, key=lambda p: p["metadata"]["creationTimestamp"])
        grace = victim["spec"].get("terminationGracePeriodSeconds", 30)
        t_del = time.time()
        kubectl("-n", NS, "delete", "pod", victim["metadata"]["name"], "--wait=false")
        w0, w1 = t_del, t_del + grace + 10
        proc.wait(timeout=300)
        time.sleep(3)
        base_loc = locust_window(prefix, b0, b1)
        win_loc = locust_window(prefix, w0, w1)
        win_jaeger = window_stats(svc, w0, w1)
        base_jaeger = window_stats(svc, b0, b1)
        sufficient = (win_loc["requests"] or 0) >= 20 or win_jaeger["span_count"] >= 20
        delta_loc = (win_loc["error_rate"] or 0) - (base_loc["error_rate"] or 0)
        delta_jaeger = (win_jaeger["error_rate"] or 0) - (base_jaeger["error_rate"] or 0)
        delta = max(delta_loc, delta_jaeger)
        verdict = ("INCONCLUSIVE" if not sufficient else
                   "VIOLATED" if delta > slo_err(svc) else "COMPLIANT")
        save(outdir, {"experiment": "dep002", "svc": svc, "grace_s": grace,
                      "victim": victim["metadata"]["name"],
                      "delete_ts": t_del, "window": [w0, w1],
                      "baseline_locust": base_loc, "window_locust": win_loc,
                      "baseline_jaeger": base_jaeger, "window_jaeger": win_jaeger,
                      "delta_locust": delta_loc, "delta_jaeger": delta_jaeger,
                      "slo_error_rate_max": slo_err(svc),
                      "verdict_basis": "window_minus_baseline_delta",
                      "suggested_verdict": verdict})
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
        scale(svc, 1)


# ---------- RES-004 单副本 pod 故障恢复（JVM 启动慢，轮询上限 600s） ----------
def cmd_pod_recovery(args):
    svc = args.svc
    assert svc not in PROTECTED and svc.startswith("ts-")
    outdir = OUT_BASE / f"gt-tt-pod-recovery-{svc}"
    outdir.mkdir(parents=True, exist_ok=True)
    proc = prefix = None
    try:
        proc, prefix = locust_bg(outdir, "load", 20, 720)
        time.sleep(15)
        b0 = time.time()
        time.sleep(30)
        b1 = time.time()
        base_loc = locust_window(prefix, b0, b1)
        base_jaeger = window_stats(svc, b0, b1)
        pods = pods_of(svc)
        victim = pods[0]
        restarts_before = restart_count(svc)
        t_del = time.time()
        kubectl("-n", NS, "delete", "pod", victim["metadata"]["name"], "--wait=false")
        ready_ts = None
        deadline = time.time() + 600
        while time.time() < deadline:
            time.sleep(5)
            cur = [p for p in pods_of(svc)
                   if p["metadata"]["name"] != victim["metadata"]["name"]]
            if cur and all(any(c.get("type") == "Ready" and c.get("status") == "True"
                               for c in p["status"].get("conditions", [])) for p in cur):
                ready_ts = time.time()
                break
        recovery_s = (ready_ts - t_del) if ready_ts else None
        w0, w1 = t_del, (ready_ts or time.time()) + 10
        time.sleep(15)
        win_loc = locust_window(prefix, w0, w1)
        win_jaeger = window_stats(svc, w0, w1)
        proc.terminate()
        proc.wait(timeout=30)
        time.sleep(3)
        th = SLO["global"]["recovery_time_s_max"]
        delta_loc = (win_loc["error_rate"] or 0) - (base_loc["error_rate"] or 0)
        # 600s 仍未 Ready 是右删失观测而非缺测：已确证恢复时长 >600s，
        # 远超冻结 SLO（90s），可直接定罪 VIOLATED（记录下界供复核）。
        verdict = ("VIOLATED" if recovery_s is None else
                   "VIOLATED" if recovery_s > th else "COMPLIANT")
        save(outdir, {"experiment": "pod_recovery", "svc": svc,
                      "victim": victim["metadata"]["name"], "delete_ts": t_del,
                      "ready_ts": ready_ts, "recovery_s": recovery_s,
                      "recovery_s_lower_bound": None if recovery_s else 600,
                      "censored": recovery_s is None,
                      "restart_delta": restart_count(svc) - restarts_before,
                      "recovery_time_s_max": th,
                      "baseline_locust": base_loc, "window_locust": win_loc,
                      "baseline_jaeger": base_jaeger, "window_jaeger": win_jaeger,
                      "delta_locust": delta_loc,
                      "suggested_verdict": verdict})
    finally:
        if proc and proc.poll() is None:
            proc.terminate()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("net-delay")
    p.add_argument("--fault", required=True)
    p.add_argument("--percent", type=int, default=3000, help="延迟毫秒数")
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", required=True)
    p.add_argument("--action", default="delay")
    p = sub.add_parser("loss")
    p.add_argument("--fault", required=True)
    p.add_argument("--percent", type=int, default=60)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", required=True)
    p.add_argument("--action", default="loss")
    p = sub.add_parser("dep002"); p.add_argument("--svc", required=True)
    p = sub.add_parser("pod-recovery"); p.add_argument("--svc", required=True)
    args = ap.parse_args()
    if hasattr(args, "duration"):
        assert args.duration <= 180
    {"net-delay": cmd_net, "loss": cmd_net,
     "dep002": cmd_dep002, "pod-recovery": cmd_pod_recovery}[args.cmd](args)


if __name__ == "__main__":
    main()