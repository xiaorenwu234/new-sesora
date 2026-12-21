"""验证 Oracle Runner：独立于 Agent 的确定性判定（方案 §七 步骤 8）。

阈值只来自冻结 SLO 文件；严格区分：
- 注入未生效 / 观测不足 / 未复现故障  -> INCONCLUSIVE（不算反驳）
- 生效且充分观测下越过阈值            -> VIOLATED
- 生效且充分观测下满足阈值            -> COMPLIANT
"""
from __future__ import annotations

import time

from common.config import Config
from common.models import ContractState as CS
from collectors.runtime import jaeger_collector as jaeger

MIN_SAMPLES = 20          # 窗口内最少 Span 样本量
FAULT_REQUIRED_ORACLES = {"slo_violation", "business_invariant", "fault_localization",
                          "error_signal_presence", "scaling_target"}
# 契约指标名 -> 遥测窗口字段名
METRIC_ALIASES = {"p99_latency": "p99_latency_ms", "p50_latency": "p50_latency_ms"}


def _m(metrics: dict, name: str):
    if name in metrics:
        return metrics[name]
    return metrics.get(METRIC_ALIASES.get(name, ""))


def run_oracle(cfg: Config, contract, experiment: dict, obs: dict,
               slo: dict, graph) -> dict:
    """obs: {"baseline": Observation, "during": Observation, "recovery": Observation}"""
    otype = contract.oracle.get("type", "slo_violation")
    during = obs["during"].metrics if obs.get("during") else {}
    baseline = obs["baseline"].metrics if obs.get("baseline") else {}
    recovery = obs["recovery"].metrics if obs.get("recovery") else {}
    target = experiment["observe_target"]
    action = experiment["action_type"]

    reasons, comparisons = [], []
    sufficient = during.get("span_count", 0) >= MIN_SAMPLES or \
        during.get("request_count", 0) >= MIN_SAMPLES
    sample_gate_only = True   # 样本闸门是否为唯一不充分原因
    if not sufficient:
        reasons.append(f"insufficient samples in fault window "
                       f"(spans={during.get('span_count', 0)})")
    if action == "OBSERVATION_ONLY" and otype in FAULT_REQUIRED_ORACLES:
        sufficient = False
        sample_gate_only = False
        reasons.append("observation-only cannot confirm fault-dependent hypothesis")
    # error_signal_presence 语义：窗口内无任何错误样本时无法断言"吞异常"，
    # 需能产生错误的故障窗确认（只读深挖与注入实验同口径）
    if otype == "error_signal_presence" \
            and during.get("error_count", 0) == 0 \
            and during.get("error_log_line_count", 0) == 0:
        sufficient = False
        sample_gate_only = False
        reasons.append("no error samples in window; "
                       "fault injection needed to confirm")

    violated = False
    thresholds = contract.oracle_thresholds(slo)
    resolved = {}
    for metric, th in thresholds.items():
        key = th if not isinstance(th, dict) else th
        # slo_key 中 {target} 替换为观测对象
        resolved[metric] = _lookup(slo, contract, metric, target)

    if otype == "slo_violation":
        # oracle-aware 充分性：恢复窗指标（recovery_time_s）的测量不依赖
        # 故障窗 span 样本量——低流量服务故障窗 spans=0 但恢复时长已实测
        # 时，不得被一刀切样本闸门误杀为 INCONCLUSIVE。
        recovery_sourced, recovery_measured = bool(resolved), bool(resolved)
        for metric, th in resolved.items():
            if th is None:
                continue
            val = _m(during, metric)
            if metric == "recovery_time_s":
                val = recovery.get("recovery_time_s")
            else:
                recovery_sourced = False
            if metric == "restart_count":
                val = during.get("restart_delta", 0)
            if val is None:
                reasons.append(f"metric {metric} unavailable")
                sufficient = False
                sample_gate_only = False
                recovery_measured = False
                continue
            if metric != "recovery_time_s":
                recovery_measured = False
            bad = val > th
            base_val = _m(baseline, metric)
            comparisons.append({"metric": metric, "value": val, "threshold": th,
                                "exceeded": bad,
                                "baseline": base_val})
            if bad:
                violated = True
                if base_val is not None and base_val > th:
                    reasons.append(f"{metric} already violated at baseline "
                                   f"(pre-existing, attribution caution)")
        if recovery_sourced and recovery_measured and sample_gate_only \
                and not sufficient:
            sufficient = True
            reasons = [r for r in reasons
                       if not r.startswith("insufficient samples")]
            reasons.append("fault-window samples sparse but recovery-time "
                           "measurement is sample-independent (measured)")
    elif otype == "business_invariant":
        inv = during.get("invariant_violations")
        th = resolved.get("invariant_violations", 0)
        if inv is None:
            sufficient = False
            reasons.append("business invariant not measurable from current telemetry")
        else:
            comparisons.append({"metric": "invariant_violations", "value": inv,
                                "threshold": th, "exceeded": inv > th})
            violated = inv > th
        er_th = resolved.get("error_rate")
        if er_th is not None and during.get("error_rate") is not None:
            bad = during["error_rate"] > er_th
            comparisons.append({"metric": "error_rate", "value": during["error_rate"],
                                "threshold": er_th, "exceeded": bad})
            violated = violated or bad
    elif otype == "trace_continuity":
        ratio = during.get("broken_trace_ratio")
        th = resolved.get("broken_trace_ratio", 0.05)
        if ratio is None:
            sufficient = False
            reasons.append("trace continuity not measured")
        else:
            comparisons.append({"metric": "broken_trace_ratio", "value": ratio,
                                "threshold": th, "exceeded": ratio > th})
            violated = ratio > th
    elif otype == "error_signal_presence":
        required = resolved.get("error_signal_detected", True)
        err = during.get("error_count", 0)
        logs = during.get("error_log_line_count", during.get("error_log_count"))
        if logs is None:
            # 错误日志未测量时退回错误 span 代理（旧语义，不得据此定罪吞异常）
            detected = err > 0
        else:
            # 错误可观测性以错误日志为准：有错误 span 但零错误日志 = 吞异常
            detected = logs > 0
            if err > 0 and logs == 0:
                # 佐证门禁：吞异常定罪须伴随用户可见/业务级损害。
                # 优雅降级（静默兜底）同样产生错误 span 且不打错误日志，
                # 但用户无感，不得仅凭"span 有/日志无"定罪；
                # 无佐证时降为 INCONCLUSIVE（两种语义不可区分）
                lw = during.get("locust_window") or {}
                blw = baseline.get("locust_window") or {}
                loc_delta = (lw.get("error_rate") or 0) - \
                    (blw.get("error_rate") or 0)
                inv_delta = (during.get("invariant_violations") or 0) - \
                    (baseline.get("invariant_violations") or 0)
                if loc_delta > 0.02 or inv_delta > 0:
                    reasons.append("error spans present but zero error-level log "
                                   "lines (exceptions swallowed)")
                else:
                    sufficient = False
                    reasons.append("error spans without error logs but no "
                                   "user-visible harm; swallowing vs graceful "
                                   "degradation indistinguishable")
        comparisons.append({"metric": "error_signal_detected", "value": detected,
                            "threshold": required, "exceeded": required and not detected})
        violated = required and not detected
    elif otype == "metric_presence":
        if "metric_series_present" not in during:
            # 故障实验路径未测量指标存在性：缺测不等于缺失，不得定罪
            sufficient = False
            reasons.append("metric series presence not measured")
            present = False
        else:
            present = during.get("metric_series_present", False)
        required = resolved.get("metric_series_present", True)
        comparisons.append({"metric": "metric_series_present", "value": present,
                            "threshold": required, "exceeded": required and not present})
        violated = required and not present
        if "metric_series_present" in during:
            if present and during.get("metric_series_source") == "span_derived":
                # 防伪：span 派生 RED 只证明链路有流量，不能证明服务自身
                # 暴露 metrics 端点；"存在"不足以定合规，降为 INCONCLUSIVE。
                # 缺失定罪路径（有流量却无序列）不受影响
                sufficient = False
                reasons.append("RED series are span-derived (collector spanmetrics), "
                               "not proof the service exposes its own metrics endpoint")
            else:
                sufficient = True   # 存在性检查不需要大样本
    elif otype == "fault_localization":
        acc = during.get("localization_accuracy")
        th = resolved.get("localization_accuracy", 0.8)
        if acc is None:
            sufficient = False
            reasons.append("localization accuracy not measured")
        else:
            comparisons.append({"metric": "localization_accuracy", "value": acc,
                                "threshold": th, "exceeded": acc < th})
            violated = acc < th
    elif otype == "scaling_target":
        gain = during.get("throughput_gain_ratio")
        th = resolved.get("throughput_gain_ratio", 1.5)
        if gain is None:
            sufficient = False
            reasons.append("scaling gain not measured")
        else:
            comparisons.append({"metric": "throughput_gain_ratio", "value": gain,
                                "threshold": th, "exceeded": gain < th})
            violated = gain < th
    else:
        sufficient = False
        reasons.append(f"oracle type {otype} not executable dynamically")

    if not obs["during"].effect_verified and otype in FAULT_REQUIRED_ORACLES:
        state = CS.INCONCLUSIVE.value
        reasons.append("fault effect not verified")
    elif not sufficient:
        state = CS.INCONCLUSIVE.value
    elif violated:
        state = CS.VIOLATED.value
    else:
        state = CS.COMPLIANT.value

    return {"state": state, "violated": state == CS.VIOLATED.value,
            "sufficient": sufficient, "reasons": reasons,
            "comparisons": comparisons, "oracle_type": otype}


def _lookup(slo: dict, contract, metric: str, target: str):
    spec = contract.oracle.get("metrics", {}).get(metric)
    key = spec.get("slo_key") if isinstance(spec, dict) else spec
    if not key:
        return None
    key = str(key).replace("{target}", target)
    node = slo
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            return None
    return node


def measure_invariants(cfg: Config, start_s: float, end_s: float) -> dict:
    """业务不变量（Trace 推导）：一次成功下单必须恰好一次成功扣款。

    检查 PlaceOrder Trace 内 paymentservice 服务端 Charge Span 数：
    >1 => 重复扣款。只数服务端 span：客户端+服务端各一条 Charge 是
    一次正常扣款的固有形态，混计会把每个正常订单误判为违例。
    """
    traces = jaeger.fetch_traces(cfg, "checkoutservice", start_s, end_s, limit=500)
    violations, checked = [], 0
    for tr in traces:
        proc_svc = {pid: p.get("serviceName", "?")
                    for pid, p in tr.get("processes", {}).items()}
        ops = [(proc_svc.get(sp.get("processID")), sp.get("operationName", ""))
               for sp in tr.get("spans", [])]
        has_order = any("PlaceOrder" in op for _, op in ops)
        if not has_order:
            continue
        checked += 1
        charges = [op for svc, op in ops if svc == "paymentservice" and "Charge" in op]
        if len(charges) > 1:
            violations.append({"trace_id": tr.get("traceID"),
                               "charge_count": len(charges),
                               "invariant": "one_charge_per_order"})
    return {"invariant_violations": len(violations), "orders_checked": checked,
            "details": violations[:10]}


def measure_trace_continuity(cfg: Config, start_s: float, end_s: float) -> dict:
    """断链率：Trace 中存在引用了缺失 Span 的 CHILD_OF（上下文传播断裂）。"""
    services = jaeger.list_services(cfg)
    seen, broken = set(), 0
    for svc in services[:12]:
        for tr in jaeger.fetch_traces(cfg, svc, start_s, end_s, limit=100):
            tid = tr.get("traceID")
            if tid in seen:
                continue
            seen.add(tid)
            ids = {sp["spanID"] for sp in tr.get("spans", [])}
            for sp in tr.get("spans", []):
                for ref in sp.get("references", []):
                    if ref.get("refType") == "CHILD_OF" and ref.get("spanID") not in ids:
                        broken += 1
                        break
                else:
                    continue
                break
    return {"broken_trace_ratio": broken / len(seen) if seen else 0.0,
            "traces_checked": len(seen)}


def measure_error_logs(cfg: Config, graph, svc: str, start_s: float) -> int | None:
    """窗口内目标服务错误级日志行数（OBS-002 判据，与独立 harness 同口径）。

    error/exception/failed/panic 大小写不敏感子串命中；汇总全部 Running pod。
    采集失败返回 None（未测量 ≠ 零，Oracle 不得据此定罪）。
    """
    try:
        from collectors.deployment.k8s_collector import load_apis
        core, _, _, _ = load_apis(cfg)
        lab = graph.latest_evidence(svc, "labels_annotations", view="OBSERVED_CONFIG")
        labels = (lab or {}).get("attrs", {}).get("pod_labels") or {"app": svc}
        sel = ",".join(f"{k}={v}" for k, v in labels.items())
        ns = cfg.kubernetes.namespace
        since = max(int(time.time() - start_s), 1)
        total = 0
        for pod in core.list_namespaced_pod(ns, label_selector=sel).items:
            if (pod.status.phase or "") != "Running":
                continue
            raw = core.read_namespaced_pod_log(
                pod.metadata.name, ns, since_seconds=since) or ""
            total += sum(1 for ln in raw.splitlines()
                         if any(w in ln.lower() for w in
                                ("error", "exception", "failed", "panic")))
        return total
    except Exception:
        return None


def measure_localization(cfg: Config, fault_target: str, start_s: float,
                         end_s: float) -> dict:
    """错误 Span 归因率：故障窗口内错误 Span 属于故障服务的比例。"""
    total_err, target_err = 0, 0
    for svc in jaeger.list_services(cfg)[:12]:
        traces = jaeger.fetch_traces(cfg, svc, start_s, end_s, limit=200)
        for tr in traces:
            proc_svc = {pid: p.get("serviceName", "?")
                        for pid, p in tr.get("processes", {}).items()}
            for sp in tr.get("spans", []):
                if jaeger._is_error_span(sp):
                    total_err += 1
                    if proc_svc.get(sp.get("processID")) == fault_target:
                        target_err += 1
    return {"localization_accuracy": target_err / total_err if total_err else None,
            "error_spans": total_err, "target_error_spans": target_err}