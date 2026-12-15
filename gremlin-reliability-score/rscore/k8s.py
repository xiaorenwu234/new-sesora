"""kubectl 封装：采集 Deployment/StatefulSet/Pod/Service/Endpoints/PDB/HPA 事实。

自包含：全部通过 subprocess 调用 kubectl，不引入 python kubernetes 客户端。
提供 inspect_service() 归一化视图供 detected_risks 与 injection 使用。
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field


class KubectlError(RuntimeError):
    pass


@dataclass
class ServiceFacts:
    """单个服务（workload + 对应 Service）的归一化事实。"""
    name: str
    namespace: str
    kind: str = "Deployment"
    replicas: int = 0
    ready_replicas: int = 0
    available_replicas: int = 0
    # 容器级
    containers: list[dict] = field(default_factory=list)   # {name, has_limits, has_requests, has_liveness, has_readiness, ports}
    has_resource_limits: bool = False
    has_resource_requests: bool = False
    has_liveness_probe: bool = False
    has_readiness_probe: bool = False
    # 拓扑
    nodes: list[str] = field(default_factory=list)         # pod 分布的节点
    zones: list[str] = field(default_factory=list)
    # Service / Endpoints
    service_port: int | None = None
    target_port: int | None = None
    endpoint_count: int = 0
    # 冗余/弹性
    has_pdb: bool = False
    has_hpa: bool = False
    hpa_min: int | None = None
    running: bool = False
    found: bool = False
    selector_labels: dict = field(default_factory=dict)   # workload matchLabels（注入匹配用）

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class Kubectl:
    def __init__(self, kubeconfig: str, kubectl_bin: str = "kubectl"):
        self.kubeconfig = kubeconfig
        self.kubectl_bin = kubectl_bin

    def _env(self) -> dict:
        env = dict(os.environ)
        if self.kubeconfig:
            env["KUBECONFIG"] = self.kubeconfig
        return env

    def run(self, args: list[str], check: bool = True) -> tuple[int, str, str]:
        cmd = [self.kubectl_bin] + args
        p = subprocess.run(cmd, env=self._env(), capture_output=True, text=True)
        if check and p.returncode != 0:
            # "not found" / "No resources found" 不算硬错误，交由调用方判断
            if "NotFound" in p.stderr or "not found" in p.stderr.lower():
                return p.returncode, p.stdout, p.stderr
            raise KubectlError(f"kubectl {' '.join(args)} failed: {p.stderr.strip()}")
        return p.returncode, p.stdout, p.stderr

    def get_json(self, resource: str, namespace: str, name: str | None = None,
                 label_selector: str | None = None) -> dict | list | None:
        args = ["get", resource]
        if name:
            args.append(name)
        args += ["-n", namespace, "-o", "json"]
        if label_selector:
            args += ["-l", label_selector]
        rc, out, err = self.run(args, check=False)
        if rc != 0 or not out.strip():
            return None
        data = json.loads(out)
        if data.get("kind") == "List":
            return data.get("items", [])
        return data

    # ---- 高层：服务事实归一化 ----
    def _match_workload(self, namespace: str, svc_name: str) -> dict | None:
        """按名称匹配 Deployment 或 StatefulSet（含常见前缀变体）。"""
        for kind in ("deployment", "statefulset"):
            items = self.get_json(kind, namespace) or []
            for it in items:
                n = it["metadata"]["name"]
                if n == svc_name or n.endswith(svc_name) or svc_name in n:
                    return {"kind": kind, "obj": it}
        return None

    def inspect_service(self, namespace: str, svc_name: str) -> ServiceFacts:
        f = ServiceFacts(name=svc_name, namespace=namespace)
        w = self._match_workload(namespace, svc_name)
        if not w:
            return f
        f.found = True
        obj = w["obj"]
        f.kind = {"deployment": "Deployment", "statefulset": "StatefulSet"}[w["kind"]]
        spec = obj["spec"]
        status = obj.get("status", {})
        f.replicas = spec.get("replicas", 1)
        f.ready_replicas = status.get("readyReplicas", 0)
        f.available_replicas = status.get("availableReplicas", 0)
        f.running = f.ready_replicas > 0

        pod_spec = spec["template"]["spec"]
        for c in pod_spec.get("containers", []):
            res = c.get("resources", {}) or {}
            lim = res.get("limits") or {}
            req = res.get("requests") or {}
            has_lim = bool(lim.get("cpu") or lim.get("memory"))
            has_req = bool(req.get("cpu") or req.get("memory"))
            has_live = bool(c.get("livenessProbe"))
            has_ready = bool(c.get("readinessProbe"))
            ports = [{"containerPort": p["containerPort"]} for p in c.get("ports", []) if "containerPort" in p]
            f.containers.append({
                "name": c["name"], "has_limits": has_lim, "has_requests": has_req,
                "has_liveness": has_live, "has_readiness": has_ready, "ports": ports,
            })
            if has_lim:
                f.has_resource_limits = True
            if has_req:
                f.has_resource_requests = True
            if has_live:
                f.has_liveness_probe = True
            if has_ready:
                f.has_readiness_probe = True

        # pod 分布节点 / zone
        sel = obj["spec"]["selector"]["matchLabels"]
        f.selector_labels = dict(sel)
        sel_str = ",".join(f"{k}={v}" for k, v in sel.items())
        pods = self.get_json("pod", namespace, label_selector=sel_str) or []
        nodes = set()
        for p in pods:
            if p.get("status", {}).get("phase") == "Running":
                n = p["spec"].get("nodeName")
                if n:
                    nodes.add(n)
        f.nodes = sorted(nodes)
        f.zones = sorted(self._node_zones(list(nodes)))

        # Service / Endpoints
        svc = self.get_json("service", namespace, svc_name)
        if svc:
            sp = (svc.get("spec", {}).get("ports") or [{}])[0]
            f.service_port = sp.get("port")
            tp = sp.get("targetPort")
            f.target_port = tp if isinstance(tp, int) else None
        ep = self.get_json("endpoints", namespace, svc_name)
        if ep:
            addrs = []
            for sub in ep.get("subsets", []):
                addrs += sub.get("addresses", [])
            f.endpoint_count = len(addrs)

        # PDB / HPA
        f.has_pdb = self._has_pdb(namespace, sel)
        hpa = self.get_json("horizontalpodautoscaler", namespace, svc_name)
        if not hpa:
            # 名称不同则按 label 扫
            for h in (self.get_json("horizontalpodautoscaler", namespace) or []):
                if h.get("spec", {}).get("scaleTargetRef", {}).get("name") in (svc_name, w["obj"]["metadata"]["name"]):
                    hpa = h
                    break
        if hpa:
            f.has_hpa = True
            f.hpa_min = hpa["spec"].get("minReplicas")
        return f

    def _node_zones(self, nodes: list[str]) -> set[str]:
        zones = set()
        for n in nodes:
            obj = self.get_json("node", "default", n)
            if not obj:
                # node 非 namespaced，get_json 传 -n 会失败；单独处理
                rc, out, err = self.run(["get", "node", n, "-o", "json"], check=False)
                obj = json.loads(out) if rc == 0 and out.strip() else None
            if obj:
                lbl = obj.get("metadata", {}).get("labels", {})
                z = lbl.get("topology.kubernetes.io/zone") or lbl.get("failure-domain.beta.kubernetes.io/zone")
                zones.add(z or f"node:{n}")   # 裸集群无 zone 标签时以节点名代替
        return zones

    def _has_pdb(self, namespace: str, match_labels: dict) -> bool:
        pdbs = self.get_json("poddisruptionbudget", namespace) or []
        sel = set(match_labels.items())
        for p in pdbs:
            ps = set((p.get("spec", {}).get("selector", {}).get("matchLabels") or {}).items())
            if ps and ps <= sel:
                return True
        return False

    def pods_of(self, namespace: str, svc_name: str) -> list[dict]:
        """返回该服务 Running pod 的 [{name,node}]（供 Redundancy PodFailure 选目标）。"""
        w = self._match_workload(namespace, svc_name)
        if not w:
            return []
        sel = w["obj"]["spec"]["selector"]["matchLabels"]
        sel_str = ",".join(f"{k}={v}" for k, v in sel.items())
        pods = self.get_json("pod", namespace, label_selector=sel_str) or []
        out = []
        for p in pods:
            if p.get("status", {}).get("phase") == "Running":
                out.append({"name": p["metadata"]["name"], "node": p["spec"].get("nodeName")})
        return out
