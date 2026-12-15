"""故障注入：kubectl(pod 删除) + ChaosBlade CR(网络/CPU/内存)。

自包含：通过 kubectl apply/delete 操作 cluster-scoped 的 chaosblades.chaosblade.io CR。
CR 结构对齐集群 ChaosBlade Operator（参考 chaosblade.io/v1alpha1）。

关键陷阱：网络类 local-port 必须匹配容器 targetPort（tc 作用于 pod netns），
Service port != targetPort 时规则会静默不命中，故调用方须传 target_port。
CR state=Success 仅代表规则下发成功，测试通过与否由 Health Check 判定（见 tests.py）。
"""
from __future__ import annotations

import json
import subprocess
import time
import uuid

GROUP, VERSION, PLURAL = "chaosblade.io", "v1alpha1", "chaosblades"
CRD_RESOURCE = f"{PLURAL}.{GROUP}"


class InjectionError(RuntimeError):
    pass


class Injection:
    def __init__(self, kc, cfg: dict):
        self.kc = kc
        inj = cfg.get("injection", {})
        self.prefix = inj.get("cr_prefix", "rs")
        self.max_duration = inj.get("max_fault_duration_s", 60)
        self.net = inj.get("network", {})
        self.delay_ms = self.net.get("delay_ms", 500)
        self.loss_percent = self.net.get("loss_percent", 60)

    # ---- CR 原语 ----
    def _name(self, tag: str) -> str:
        return f"{self.prefix}-{tag}-{uuid.uuid4().hex[:8]}"

    def _body(self, name: str, exps: list[dict]) -> dict:
        return {"apiVersion": f"{GROUP}/{VERSION}", "kind": "ChaosBlade",
                "metadata": {"name": name}, "spec": {"experiments": exps}}

    def _apply(self, manifest: dict) -> None:
        p = subprocess.run([self.kc.kubectl_bin, "apply", "-f", "-"],
                           input=json.dumps(manifest), capture_output=True, text=True,
                           env=self.kc._env())
        if p.returncode != 0:
            raise InjectionError(f"apply CR failed: {p.stderr.strip()}")

    def _base_matchers(self, namespace: str, labels: dict) -> list[dict]:
        return [{"name": "namespace", "value": [namespace]},
                {"name": "labels", "value": [f"{k}={v}" for k, v in labels.items()]}]

    def _wait_effective(self, name: str, timeout: float = 60) -> tuple[bool, str]:
        end = time.time() + timeout
        last = ""
        while time.time() < end:
            rc, out, err = self.kc.run(["get", CRD_RESOURCE, name, "-o", "json"], check=False)
            if rc == 0 and out.strip():
                cr = json.loads(out)
                sts = (cr.get("status") or {}).get("expStatuses") or []
                if sts:
                    st = sts[0]
                    last = f"state={st.get('state')} success={st.get('success')} err={st.get('error','')}"
                    if st.get("state") in ("Success", "Running") and st.get("success"):
                        return True, last
                    if st.get("state") == "Error":
                        return False, last
            time.sleep(2)
        return False, last or "timeout waiting expStatuses"

    # ---- 具体故障 ----
    def pod_delete(self, namespace: str, pod_name: str) -> str:
        """Redundancy: Pod Failure -> 直接删除一个 pod（可被 Deployment 重建）。"""
        self.kc.run(["delete", "pod", pod_name, "-n", namespace,
                     "--wait=false"], check=False)
        return f"pod:{pod_name}"

    def network_delay(self, namespace: str, labels: dict, target_port: int | None = None,
                      ms: int | None = None) -> str:
        m = self._base_matchers(namespace, labels) + [
            {"name": "interface", "value": ["eth0"]},
            {"name": "time", "value": [str(ms or self.delay_ms)]}]
        if target_port:
            m.append({"name": "local-port", "value": [str(target_port)]})
        exp = {"scope": "pod", "target": "network", "action": "delay",
               "desc": "rs network delay", "matchers": m}
        name = self._name("net-delay")
        self._apply(self._body(name, [exp]))
        return name

    def network_loss(self, namespace: str, labels: dict, target_port: int | None = None,
                     percent: int | None = None) -> str:
        m = self._base_matchers(namespace, labels) + [
            {"name": "interface", "value": ["eth0"]},
            {"name": "percent", "value": [str(percent or self.loss_percent)]}]
        if target_port:
            m.append({"name": "local-port", "value": [str(target_port)]})
        exp = {"scope": "pod", "target": "network", "action": "loss",
               "desc": "rs network loss", "matchers": m}
        name = self._name("net-loss")
        self._apply(self._body(name, [exp]))
        return name

    def cpu_fullload(self, namespace: str, labels: dict, percent: int = 90) -> str:
        m = self._base_matchers(namespace, labels) + [
            {"name": "cpu-percent", "value": [str(percent)]}]
        exp = {"scope": "pod", "target": "cpu", "action": "fullload",
               "desc": "rs cpu load", "matchers": m}
        name = self._name("cpu")
        self._apply(self._body(name, [exp]))
        return name

    def mem_load(self, namespace: str, labels: dict, percent: int = 80) -> str:
        m = self._base_matchers(namespace, labels) + [
            {"name": "mem-percent", "value": [str(percent)]}]
        exp = {"scope": "pod", "target": "mem", "action": "load",
               "desc": "rs mem load", "matchers": m}
        name = self._name("mem")
        self._apply(self._body(name, [exp]))
        return name

    def _force_gone(self, name: str) -> None:
        """确保 CR 真正消失：部分实验(如 mem)失败后卡在 Destroying，
        finalizer.chaosblade.io 不被摘除会令阻塞式 delete 永久挂起。
        先非阻塞删除，仍在则清空 finalizer 再删。"""
        self.kc.run(["delete", CRD_RESOURCE, name, "--ignore-not-found",
                     "--wait=false"], check=False)
        rc, out, _ = self.kc.run(["get", CRD_RESOURCE, name, "-o", "json"], check=False)
        if rc == 0 and out.strip():
            self.kc.run(["patch", CRD_RESOURCE, name, "--type=merge",
                         "-p", '{"metadata":{"finalizers":null}}'], check=False)
            self.kc.run(["delete", CRD_RESOURCE, name, "--ignore-not-found",
                         "--wait=false"], check=False)

    # ---- 回收 ----
    def revert(self, name: str, timeout: float = 60) -> bool:
        if name.startswith("pod:"):
            return True   # pod 删除由控制器自愈，无需显式 revert
        self._force_gone(name)
        end = time.time() + timeout
        while time.time() < end:
            rc, out, err = self.kc.run(["get", CRD_RESOURCE, name, "-o", "json"], check=False)
            if rc != 0 or not out.strip():
                return True
            time.sleep(2)
        return False

    def wait_effective(self, name: str, timeout: float = 60) -> tuple[bool, str]:
        if name.startswith("pod:"):
            return True, name
        return self._wait_effective(name, timeout)

    def cleanup_all(self) -> list[str]:
        """删除本项目创建的所有 rs- 前缀 CR。"""
        removed = []
        rc, out, err = self.kc.run(["get", CRD_RESOURCE, "-o", "json"], check=False)
        if rc != 0 or not out.strip():
            return removed
        for item in json.loads(out).get("items", []):
            n = item["metadata"]["name"]
            if n.startswith(f"{self.prefix}-"):
                self._force_gone(n)
                removed.append(n)
        return removed
