#!/usr/bin/env python3
"""GT pending_review 对的独立验证 harness（ground_truth 资产，非评估实现）。

反循环论证约束：本脚本不 import 任何 CNAA 评估/实验模块，只通过
kubectl / locust CLI / Jaeger HTTP API 独立复现 GT 条目 verification 字段
描述的实验。判定阈值唯一来源 = benchmarks/slo/boutique_slo.yaml（冻结 SLO）
与契约 oracle 语义；输出原始窗口指标 + 建议裁决，最终裁决人工复核后写入 GT。

子命令：
  dep002      --svc X          双副本隔离 POD_TERMINATION 终止窗口丢请求
  dep-unavail --duration 120   productcatalog 100% loss，观测 frontend/checkout/rec
  pay-loss    --duration 120   paymentservice 60% loss + 重复扣款不变量
  scale-gain  --svc X          副本 1->2、负载 20->60 用户测吞吐增益
  scm006                       OBSERVED 镜像 tag <-> git 追溯静态核查

安全围栏：只动 online-boutique 业务服务；redis-cart/loadgenerator 禁止；
故障注入 <=180s；finally 保证 CR 清理与副本还原。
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
NS = "online-boutique"
# boutique 与 tt/otel 同口径接入 otel-demo-full 共享栈（frontend COLLECTOR_SERVICE_ADDR
# 指向 otel-collector.otel-demo-full），旧 otel-demo 栈 31686 已无 boutique trace。
JAEGER = "http://192.168.5.51:31687/jaeger/ui"
FRONTEND = "http://192.168.5.51:31216"
LOCUST_FILE = str(ROOT / "benchmarks" / "workloads" / "boutique_workload.py")
SLO = yaml.safe_load(open(ROOT / "benchmarks" / "slo" / "boutique_slo.yaml"))
PROTECTED = {"redis-cart", "loadgenerator"}
OUT_BASE = ROOT / "runs"


def kubectl(*args, input_text=None, timeout=120):
    p = subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, *args],
                       capture_output=True, text=True, input=input_text, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def svc_selector_and_port(svc):
    d = json.loads(kubectl("-n", NS, "get", "svc", svc, "-o", "json"))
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
    kubectl("-n", NS, "rollout", "status", f"deploy/{svc}", "--timeout=300s", timeout=320)


# ---------- Jaeger 独立测量（口径与契约 oracle 定义一致，实现独立） ----------
def fetch_traces(service, t0, t1, limit=1000):
    params = {"service": service, "limit": limit,
              "start": int(t0 * 1e6), "end": int(t1 * 1e6)}
    for attempt in range(3):
        try:
            r = requests.get(JAEGER + "/api/traces", params=params, timeout=60)
            r.raise_for_status()
            return r.json().get("data", []) or []
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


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
    """窗口内 service 进程 span 的错误率/吞吐/p99（span startTime 过滤）。"""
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


def localization(service, fault_svc, t0, t1):
    """observe=service 的 Trace 中，错误 Span 归因到 fault_svc 的比例。"""
    total, target = 0, 0
    for tr in fetch_traces(service, t0, t1):
        proc = {pid: p.get("serviceName") for pid, p in tr.get("processes", {}).items()}
        for sp in tr.get("spans", []):
            if _is_error(sp):
                total += 1
                if proc.get(sp.get("processID")) == fault_svc:
                    target += 1
    return {"localization_accuracy": target / total if total else None,
            "error_spans": total, "target_error_spans": target}


def invariants(t0, t1):
    """一次 PlaceOrder Trace 内 paymentservice 服务端 Charge Span >1 => 重复扣款。

    只数服务端 span：客户端+服务端各一条 Charge 是一次正常扣款的固有形态。"""
    violations, checked = [], 0
    for tr in fetch_traces("checkoutservice", t0, t1):
        proc = {pid: p.get("serviceName") for pid, p in tr.get("processes", {}).items()}
        ops = [(proc.get(sp.get("processID")), sp.get("operationName", ""))
               for sp in tr.get("spans", [])]
        if not any(s == "checkoutservice" and "PlaceOrder" in op for s, op in ops):
            continue
        checked += 1
        charges = [op for s, op in ops if s == "paymentservice" and "Charge" in op]
        if len(charges) > 1:
            violations.append({"trace_id": tr.get("traceID"), "charge_count": len(charges)})
    return {"invariant_violations": len(violations), "orders_checked": checked,
            "details": violations[:10]}


def error_log_lines(svc, since_s):
    sel, _ = svc_selector_and_port(svc)
    lst = ",".join(f"{k}={v}" for k, v in sel.items())
    out = kubectl("-n", NS, "logs", "-l", lst, "--all-containers=true",
                  f"--since={int(since_s)}s", "--prefix=true", timeout=60)
    hits = [ln for ln in out.splitlines()
            if any(w in ln.lower() for w in ("error", "exception", "failed", "panic"))]
    return {"error_log_line_count": len(hits), "samples": hits[:8]}


# ---------- Locust ----------
def locust_bg(outdir, tag, users, duration_s):
    prefix = str(Path(outdir) / tag)
    p = subprocess.Popen(
        ["locust", "-f", LOCUST_FILE, "--headless", "-H", FRONTEND,
         "-u", str(users), "-r", "5", "--run-time", f"{duration_s}s",
         "--csv", prefix, "--csv-full-history", "--only-summary"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p, prefix


def locust_window(prefix, t0, t1):
    """stats_history 聚合行切片：窗口失败率（Timestamp 为 unix 秒）。"""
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


# ---------- ChaosBlade CR（独立 kubectl apply，gt- 前缀与 cnaa- 隔离） ----------
def blade_loss(svc, percent, port):
    return _blade_net(svc, "loss", [{"name": "percent", "value": [str(percent)]}], port)


def blade_delay(svc, time_ms, port):
    return _blade_net(svc, "delay", [{"name": "time", "value": [str(time_ms)]}], port)


def _blade_net(svc, action, extra, port):
    sel, _ = svc_selector_and_port(svc)
    name = f"gt-verify-{action}-{uuid.uuid4().hex[:8]}"
    matchers = [{"name": "namespace", "value": [NS]},
                {"name": "labels", "value": [f"{k}={v}" for k, v in sel.items()]},
                {"name": "interface", "value": ["eth0"]}] + extra
    if port:
        matchers.append({"name": "local-port", "value": [str(port)]})
    body = {"apiVersion": "chaosblade.io/v1alpha1", "kind": "ChaosBlade",
            "metadata": {"name": name},
            "spec": {"experiments": [{"scope": "pod", "target": "network",
                                      "action": action, "desc": "gt independent verify",
                                      "matchers": matchers}]}}
    kubectl("apply", "-f", "-", input_text=yaml.safe_dump(body))
    deadline = time.time() + 90
    while time.time() < deadline:
        cr = json.loads(kubectl("get", "chaosblades", name, "-o", "json"))
        sts = (cr.get("status") or {}).get("expStatuses") or []
        if sts and sts[0].get("state") in ("Success", "Running") and sts[0].get("success"):
            return name
        if sts and sts[0].get("state") == "Error":
            raise RuntimeError(f"blade error: {sts[0]}")
        time.sleep(3)
    raise RuntimeError("blade CR not effective in 90s")


def blade_destroy(name):
    # 非阻塞删除 + finalizer 兜底：operator 卡 Destroying 时阻塞式 delete 会永久挂起
    kc = ["kubectl", "--kubeconfig", KUBECONFIG]
    subprocess.run(kc + ["delete", "chaosblades", name, "--wait=false",
                         "--ignore-not-found"], capture_output=True, text=True, timeout=60)
    deadline = time.time() + 30
    while time.time() < deadline:
        p = subprocess.run(kc + ["get", "chaosblades", name, "-o", "json"],
                           capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return
        cr = json.loads(p.stdout)
        if cr.get("metadata", {}).get("deletionTimestamp"):
            subprocess.run(kc + ["patch", "chaosblades", name, "--type=merge",
                                 "-p", '{"metadata":{"finalizers":null}}'],
                           capture_output=True, text=True, timeout=30)
        time.sleep(3)


def save(outdir, result):
    Path(outdir).mkdir(parents=True, exist_ok=True)
    with open(Path(outdir) / "result.json", "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def slo_err(svc):
    return SLO["services"].get(svc, {}).get("error_rate_max", 0.01)


# ---------- 实验 1：DEP-002 终止窗口（双副本隔离容量因素） ----------
def cmd_dep002(args):
    svc = args.svc
    assert svc not in PROTECTED
    outdir = OUT_BASE / f"gt-verify-dep002-{svc}"
    outdir.mkdir(parents=True, exist_ok=True)
    proc = prefix = None
    try:
        scale(svc, 2)
        proc, prefix = locust_bg(outdir, "load", 20, 180)
        time.sleep(15)
        b0, b1 = time.time(), time.time() + 30
        time.sleep(31)
        pods = pods_of(svc)
        victim = min(pods, key=lambda p: p["metadata"]["creationTimestamp"])
        grace = victim["spec"].get("terminationGracePeriodSeconds", 30)
        t_del = time.time()
        kubectl("-n", NS, "delete", "pod", victim["metadata"]["name"], "--wait=false")
        w0, w1 = t_del, t_del + grace + 10
        proc.wait(timeout=240)
        time.sleep(3)
        base_loc = locust_window(prefix, b0, b1)
        win_loc = locust_window(prefix, w0, w1)
        win_jaeger = window_stats(svc, w0, w1)
        base_jaeger = window_stats(svc, b0, b1)
        sufficient = (win_loc["requests"] or 0) >= 20 or win_jaeger["span_count"] >= 20
        # delta 归因：workload 固有失败（如 checkout 422 ~5.5%）贯穿基线与窗口，
        # 绝对阈值会把固有失败误判为终止窗口缺陷；只有窗口相对基线的增量才算。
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


# ---------- 实验 2/3：网络丢包（依赖不可达 / 支付部分丢包） ----------
def cmd_loss(args):
    svc, percent = args.fault, args.percent
    assert svc not in PROTECTED
    _, port = svc_selector_and_port(svc)
    observes = args.observe.split(",")
    kind = getattr(args, "action", "loss")
    outdir = OUT_BASE / f"gt-verify-{kind}-{svc}-{percent}"
    outdir.mkdir(parents=True, exist_ok=True)
    dur = args.duration
    restarts_before = {s: restart_count(s) for s in observes + [svc]}
    proc, prefix = locust_bg(outdir, "load", 20, 60 + dur + 90)
    name = None
    try:
        time.sleep(15)
        b0 = time.time()
        time.sleep(45)
        b1 = time.time()
        base = {s: window_stats(s, b0, b1) for s in observes + [svc]}
        base_loc = locust_window(prefix, b0, b1)
        base_inv = invariants(b0, b1)
        name = (blade_delay(svc, percent, port) if kind == "delay"
                else blade_loss(svc, percent, port))
        f0 = time.time()
        time.sleep(dur)
        f1 = time.time()
        during = {s: window_stats(s, f0, f1) for s in observes + [svc]}
        during_loc = locust_window(prefix, f0, f1)
        during_inv = invariants(f0, f1)
        loc_acc = {s: localization(s, svc, f0, f1) for s in observes}
        logs = {s: error_log_lines(s, dur + 10) for s in observes}
        blade_destroy(name)
        name = None
        time.sleep(60)
        r0, r1 = f1 + 10, time.time()
        recovery = {s: window_stats(s, r0, r1) for s in observes}
        restarts_after = {s: restart_count(s) for s in observes + [svc]}
        proc.wait(timeout=120)
        time.sleep(3)
        amp = (during[svc]["throughput_rps"] / base[svc]["throughput_rps"]
               if base[svc]["throughput_rps"] > 1e-6 else None)
        save(outdir, {"experiment": f"network_{kind}", "fault_target": svc,
                      "percent_or_ms": percent, "port": port, "duration_s": dur,
                      "baseline_window": [b0, b1], "fault_window": [f0, f1],
                      "baseline": base, "during": during, "recovery": recovery,
                      "baseline_locust": base_loc, "during_locust": during_loc,
                      "baseline_invariants": base_inv, "during_invariants": during_inv,
                      "localization": loc_acc, "error_logs": logs,
                      "request_amplification_fault_side": amp,
                      "restart_delta": {s: restarts_after[s] - restarts_before[s]
                                        for s in restarts_before},
                      "slo": {s: slo_err(s) for s in observes}})
    finally:
        if name:
            blade_destroy(name)
        if proc.poll() is None:
            proc.terminate()


# ---------- 实验 4：SCA-004 扩容吞吐增益 ----------
def cmd_scale_gain(args):
    svc = args.svc
    assert svc not in PROTECTED
    outdir = OUT_BASE / f"gt-verify-scale-{svc}"
    outdir.mkdir(parents=True, exist_ok=True)
    p1 = pre1 = None
    try:
        p1, pre1 = locust_bg(outdir, "base20", 20, 100)
        time.sleep(40)
        b0 = time.time()
        time.sleep(55)
        b1 = time.time()
        time.sleep(20)  # 等 Jaeger 索引追上窗口末端（高吞吐服务立即查会丢尾部 trace）
        base = window_stats(svc, b0, b1)
        if base["span_count"] == 0:
            time.sleep(30)
            base = window_stats(svc, b0, b1)
        p1.wait(timeout=120)
        scale(svc, 2)
        p2, pre2 = locust_bg(outdir, "high60", 60, 150)
        time.sleep(45)
        f0 = time.time()
        time.sleep(95)
        f1 = time.time()
        during = window_stats(svc, f0, f1)
        p2.wait(timeout=180)
        gain = during["throughput_rps"] / base["throughput_rps"] \
            if base["throughput_rps"] > 1e-6 else None
        th = SLO["global"]["scaling_gain_min"]
        verdict = ("INCONCLUSIVE" if gain is None else
                   "VIOLATED" if gain < th else "COMPLIANT")
        save(outdir, {"experiment": "scale_gain", "svc": svc,
                      "baseline": base, "during": during,
                      "throughput_gain_ratio": round(gain, 3) if gain else None,
                      "scaling_gain_min": th, "suggested_verdict": verdict})
    finally:
        if p1 and p1.poll() is None:
            p1.terminate()
        scale(svc, 1)


# ---------- 实验 5：SCM-006 镜像追溯静态核查 ----------
def cmd_scm006(args):
    deps = json.loads(kubectl("-n", NS, "get", "deploy", "-o", "json"))["items"]
    repo = "/home/xueht/new-sesora/example/microservices-demo"
    tags = subprocess.run(["git", "-C", repo, "tag"], capture_output=True,
                          text=True).stdout.split()
    head = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    rows = []
    for d in deps:
        name = d["metadata"]["name"]
        for c in d["spec"]["template"]["spec"]["containers"]:
            img = c["image"]
            tag = img.rsplit(":", 1)[-1] if ":" in img.rsplit("/", 1)[-1] else None
            rows.append({"deployment": name, "image": img, "tag": tag,
                         "tag_in_repo": tag in tags if tag else False,
                         "floating": tag in (None, "latest")})
    save(OUT_BASE / "gt-verify-scm006",
         {"experiment": "scm006", "repo_head": head, "repo_tags": tags,
          "observed_images": rows})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("dep002"); p.add_argument("--svc", required=True)
    p = sub.add_parser("dep-unavail")
    p.add_argument("--fault", default="productcatalogservice")
    p.add_argument("--percent", type=int, default=100)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", default="frontend,checkoutservice,recommendationservice")
    p = sub.add_parser("pay-loss")
    p.add_argument("--fault", default="paymentservice")
    p.add_argument("--percent", type=int, default=60)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", default="checkoutservice,paymentservice")
    p = sub.add_parser("email-loss")
    p.add_argument("--fault", default="emailservice")
    p.add_argument("--percent", type=int, default=60)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", default="checkoutservice,emailservice")
    p.add_argument("--action", default="loss")
    p = sub.add_parser("net-delay")
    p.add_argument("--fault", default="paymentservice")
    p.add_argument("--percent", type=int, default=3000, help="延迟毫秒数")
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--observe", default="checkoutservice,paymentservice")
    p.add_argument("--action", default="delay")
    p = sub.add_parser("scale-gain"); p.add_argument("--svc", required=True)
    sub.add_parser("scm006")
    args = ap.parse_args()
    assert args.duration <= 180 if hasattr(args, "duration") else True
    {"dep002": cmd_dep002, "dep-unavail": cmd_loss, "pay-loss": cmd_loss,
     "email-loss": cmd_loss, "net-delay": cmd_loss,
     "scale-gain": cmd_scale_gain, "scm006": cmd_scm006}[args.cmd](args)


if __name__ == "__main__":
    main()