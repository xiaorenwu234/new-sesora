"""Health Checks：Gremlin 语义的健康探针。

"如果测试导致任一 Health Check 变不健康，则该测试判 FAILED。"

支持三层健康信号（可组合）：
1) 主信号（通用）：workload readyReplicas>0 且 Service Endpoints 地址数>=1 且无 pod 处于
   CrashLoopBackOff/Error/ImagePullBackOff。readinessProbe 通过才 Ready，等价于"在提供服务"。
2) Per-service probe（对标 Gremlin Health Check）：suite 内为每个服务定义
   health_check: {type: http, url: ...} 或 {type: tcp, host: ..., port: ...}，
   注入期间同时检查业务层存活，提高依赖类测试敏感度。
3) 全局入口 HTTP 探测：若配了 http_probe_url 且服务未单独定义 health_check，
   当调用方指定 http_probe=True 时使用。用于前端等对外接口服务。

monitor() 在故障窗口内按 interval 采样，任一采样不健康即 all_healthy=False。
"""
from __future__ import annotations

import json
import socket
import time
import urllib.request
import urllib.error

UNHEALTHY_PHASES = {"CrashLoopBackOff", "Error", "ImagePullBackOff", "ErrImagePull"}


class HealthCheck:
    def __init__(self, kc, cfg: dict):
        self.kc = kc
        hc = cfg.get("healthcheck", {})
        self.interval_s = hc.get("interval_s", 2)
        self.timeout_s = hc.get("timeout_s", 3)
        self.http_path = hc.get("http_path", "/")
        self.http_probe_url = cfg.get("http_probe_url")   # 由 orchestrator 按系统注入

    # ---- 单次采样 ----
    def _tcp_signal(self, host: str, port: int) -> tuple[bool, str]:
        """TCP 连接检查：尝试建连并立即关闭，成功即视为在线。"""
        try:
            s = socket.create_connection((host, port), timeout=self.timeout_s)
            s.close()
            return True, f"TCP {host}:{port} reachable"
        except Exception as e:
            return False, f"TCP {host}:{port} failed: {e}"

    def _probe_signal(self, probe: dict) -> tuple[bool, str]:
        """根据 probe spec 分派检查。支持 {type: http, url: ...} 和 {type: tcp, host, port}。"""
        ptype = probe.get("type", "http")
        if ptype == "http":
            url = probe.get("url", "")
            if url:
                return self._http_signal(url)
            return True, "no http url configured, skip"
        elif ptype == "tcp":
            host = probe.get("host", "")
            port = int(probe.get("port", 0))
            if host and port:
                return self._tcp_signal(host, port)
            return True, "no tcp target, skip"
        return True, f"unknown probe type {ptype}, skip"

    def _readiness_signal(self, namespace: str, svc_name: str) -> tuple[bool, str]:
        w = self.kc._match_workload(namespace, svc_name)
        if not w:
            return False, "workload 不存在"
        obj = w["obj"]
        status = obj.get("status", {})
        ready = status.get("readyReplicas", 0) or 0
        want = obj["spec"].get("replicas", 1)
        # Endpoints
        ep = self.kc.get_json("endpoints", namespace, svc_name)
        addr = 0
        if ep:
            for sub in ep.get("subsets", []):
                addr += len(sub.get("addresses", []))
        # pod 异常相位
        sel = obj["spec"]["selector"]["matchLabels"]
        sel_str = ",".join(f"{k}={v}" for k, v in sel.items())
        bad = []
        pods = self.kc.get_json("pod", namespace, label_selector=sel_str) or []
        for p in pods:
            cs = p.get("status", {})
            phase = cs.get("phase")
            states = []
            for c in cs.get("containerStatuses", []) or []:
                w2 = c.get("state", {}).get("waiting", {})
                if w2.get("reason"):
                    states.append(w2["reason"])
            if phase in UNHEALTHY_PHASES or any(s in UNHEALTHY_PHASES for s in states):
                bad.append(f"{p['metadata']['name']}:{phase or states}")
        if bad:
            return False, f"异常 pod: {bad}"
        if ready < 1:
            return False, f"readyReplicas={ready}/{want}"
        if addr < 1:
            return False, f"Endpoints 为空(svc={svc_name})"
        return True, f"ready={ready}/{want}, endpoints={addr}"

    def _http_signal(self, url: str) -> tuple[bool, str]:
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                code = r.getcode()
                return (200 <= code < 400), f"HTTP {code}"
        except urllib.error.HTTPError as e:
            # 5xx 视为不健康，4xx 视为服务在线（能应答）
            return (e.code < 500), f"HTTP {e.code}"
        except Exception as e:
            return False, f"HTTP 探测失败: {e}"

    def sample(self, namespace: str, svc_name: str, http_probe: bool = False,
               probe: dict | None = None) -> tuple[bool, str]:
        """单次采样。

        probe: per-service 健康检查配置 {type: http, url: ...} 或 {type: tcp, host, port}。
        优先级: probe (per-service) > http_probe_url (legacy global) > readiness only.
        """
        ok, detail = self._readiness_signal(namespace, svc_name)
        if not ok:
            return False, detail
        # Per-service probe (new Gremlin-aligned model)
        if probe:
            pok, pdetail = self._probe_signal(probe)
            return (ok and pok), f"{detail}; {pdetail}"
        # Legacy global HTTP probe fallback
        if http_probe and self.http_probe_url:
            hok, hdetail = self._http_signal(self.http_probe_url)
            return (ok and hok), f"{detail}; {hdetail}"
        return ok, detail

    def monitor(self, namespace: str, svc_name: str, duration_s: float,
                http_probe: bool = False, probe: dict | None = None) -> dict:
        """在 duration_s 内按 interval 连续采样。返回聚合结果。"""
        samples = []
        end = time.time() + duration_s
        while time.time() < end:
            ok, detail = self.sample(namespace, svc_name, http_probe, probe)
            samples.append({"t": time.time(), "healthy": ok, "detail": detail})
            time.sleep(self.interval_s)
        if not samples:
            ok, detail = self.sample(namespace, svc_name, http_probe, probe)
            samples.append({"t": time.time(), "healthy": ok, "detail": detail})
        unhealthy = [s for s in samples if not s["healthy"]]
        return {
            "all_healthy": len(unhealthy) == 0,
            "samples": len(samples),
            "unhealthy_samples": len(unhealthy),
            "worst": (unhealthy[0]["detail"] if unhealthy else samples[0]["detail"]),
        }
