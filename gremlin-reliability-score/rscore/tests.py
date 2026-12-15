"""可靠性测试定义：每类测试 = 注入动作 + 故障窗健康监控 + 状态判定。

Gremlin 语义：测试通过 = 故障注入全程 Health Check 未变红；变红 = FAILED(50)。
服务未运行/基线不健康 = NOT_RUN(0，计入分母，激励把测试跑起来)。
注入下发但未真正生效 / 执行中途异常 = ATTEMPTED(不计入分母)：这是测试基础设施
未能产出有效结果，而非服务本身不可靠，故不惩罚服务分（对齐官方 "attempted runs
don't count towards the score"）。
环境不支持该测试(单节点跨主机/无 HPA 自动扩缩) = NOT_APPLICABLE(剔除)。
"""
from __future__ import annotations

import time

from .models import Category, TestStatus, TestResult

# test_type -> (category, name)
TEST_META = {
    "pod_failure": (Category.REDUNDANCY, "Pod Failure"),
    "host_failure": (Category.REDUNDANCY, "Host Failure"),
    "zone_failure": (Category.REDUNDANCY, "Zone Failure"),
    "autoscaling": (Category.SCALABILITY, "CPU Autoscaling"),
    "cpu_pressure": (Category.SCALABILITY, "CPU Pressure Resilience"),
    "memory_pressure": (Category.SCALABILITY, "Memory Pressure Resilience"),
    "dependency_latency": (Category.DEPENDENCIES, "Dependency Latency"),
    "dependency_failure": (Category.DEPENDENCIES, "Dependency Failure"),
}


class TestRunner:
    def __init__(self, kc, inj, hc, cfg: dict):
        self.kc = kc
        self.inj = inj
        self.hc = hc
        self.cfg = cfg
        inj_cfg = cfg.get("injection", {})
        self.observe_window = inj_cfg.get("observe_window_s", 30)
        self.recovery_wait = inj_cfg.get("recovery_wait_s", 20)

    def _mk(self, svc_name: str, test_type: str, category: str | None = None, **kw) -> TestResult:
        cat, name = TEST_META[test_type]
        # category 覆写通道：suite 可把某个已有 test_type 归入自定义类别（如 Other）
        return TestResult(test_id=f"{svc_name}:{test_type}", name=name,
                          category=(category or cat.value), service=svc_name, **kw)

    # ---- Redundancy ----
    def pod_failure(self, svc, facts):
        ns, nm = svc['namespace'], svc['name']
        pods = self.kc.pods_of(ns, nm)
        if len(pods) < 1:
            return self._mk(nm, "pod_failure", status=TestStatus.NOT_RUN.value,
                            detail="服务无 Running pod，无法测试")
        base_ok, base_detail = self.hc.sample(ns, nm, probe=svc.get('health_check'))
        if not base_ok:
            return self._mk(nm, "pod_failure", status=TestStatus.NOT_RUN.value,
                            detail=f"基线不健康({base_detail})，跳过注入")
        handle = self.inj.pod_delete(ns, pods[0]['name'])
        m = self.hc.monitor(ns, nm, self.observe_window, probe=svc.get('health_check'))
        self.kc.run(["wait", "--for=condition=Available",
                     f"deployment/{nm}", "-n", ns, f"--timeout={self.recovery_wait}s"], check=False)
        st = TestStatus.PASSED if m["all_healthy"] else TestStatus.FAILED
        return self._mk(nm, "pod_failure", status=st.value, last_run_at=time.time(),
                        detail=f"删除 pod {pods[0]['name']}: {m['unhealthy_samples']}/{m['samples']} 采样不健康({m['worst']})")

    def host_failure(self, svc, facts):
        nm = svc['name']
        if len(self.cfg.get('cluster', {}).get('worker_nodes', [])) < 2:
            return self._mk(nm, "host_failure", status="NOT_APPLICABLE",
                            detail="集群仅单可调度节点，主机级冗余不适用", applicable=False, counted=False)
        # 多节点环境下：drain 一个节点成本过高，此处标记可运行但未实现完整驱逐
        return self._mk(nm, "host_failure", status=TestStatus.ATTEMPTED.value,
                        detail="多节点主机故障驱逐未启用", applicable=True, counted=False)

    def zone_failure(self, svc, facts):
        nm = svc['name']
        if len(self.cfg.get('cluster', {}).get('zones', [])) < 2:
            return self._mk(nm, "zone_failure", status="NOT_APPLICABLE",
                            detail="单 zone 集群，跨可用区冗余不适用", applicable=False, counted=False)
        return self._mk(nm, "zone_failure", status=TestStatus.ATTEMPTED.value,
                        detail="跨 zone 故障未启用", applicable=True, counted=False)

    # ---- Scalability ----
    def autoscaling(self, svc, facts):
        ns, nm = svc["namespace"], svc["name"]
        if not facts.has_hpa:
            return self._mk(nm, "autoscaling", status="NOT_APPLICABLE",
                            detail="无 HPA，自动扩缩测试不适用（由 Detected Risk autoscaling 承载信号）",
                            applicable=False, counted=False)
        base = facts.ready_replicas
        handle = self.inj.cpu_fullload(ns, facts.selector_labels, percent=90)
        eff, ed = self.inj.wait_effective(handle)
        if not eff:
            self.inj.revert(handle)
            return self._mk(nm, "autoscaling", status=TestStatus.ATTEMPTED.value, detail=f"注入未生效:{ed}")
        grew, peak = self._watch_scale(ns, nm, base, self.observe_window)
        self.inj.revert(handle)
        st = TestStatus.PASSED if grew else TestStatus.FAILED
        return self._mk(nm, "autoscaling", status=st.value, last_run_at=time.time(),
                        detail=f"CPU 压力下副本 {base}->{peak}，扩缩{'成功' if grew else '未触发'}")

    def _watch_scale(self, ns, nm, base, window):
        end = time.time() + window
        peak = base
        while time.time() < end:
            f = self.kc.inspect_service(ns, nm)
            peak = max(peak, f.ready_replicas)
            if peak > base:
                return True, peak
            time.sleep(3)
        return peak > base, peak

    def cpu_pressure(self, svc, facts):
        return self._pressure(svc, facts, "cpu_pressure")

    def memory_pressure(self, svc, facts):
        return self._pressure(svc, facts, "memory_pressure")

    def _pressure(self, svc, facts, ttype):
        ns, nm = svc['namespace'], svc['name']
        if not facts.running:
            return self._mk(nm, ttype, status=TestStatus.NOT_RUN.value, detail="服务未运行")
        if not facts.selector_labels:
            return self._mk(nm, ttype, status=TestStatus.NOT_RUN.value, detail="无 selector labels")
        if ttype == "cpu_pressure":
            handle = self.inj.cpu_fullload(ns, facts.selector_labels, percent=90)
        else:
            handle = self.inj.mem_load(ns, facts.selector_labels, percent=80)
        eff, ed = self.inj.wait_effective(handle)
        if not eff:
            self.inj.revert(handle)
            return self._mk(nm, ttype, status=TestStatus.ATTEMPTED.value, detail=f"注入未生效:{ed}")
        m = self.hc.monitor(ns, nm, self.observe_window, probe=svc.get('health_check'))
        self.inj.revert(handle)
        st = TestStatus.PASSED if m["all_healthy"] else TestStatus.FAILED
        return self._mk(nm, ttype, status=st.value, last_run_at=time.time(),
                        detail=f"{m['unhealthy_samples']}/{m['samples']} 采样不健康({m['worst']})")

    # ---- Dependencies ----
    def dependency_latency(self, svc, facts):
        return self._dependency(svc, facts, "dependency_latency")

    def dependency_failure(self, svc, facts):
        return self._dependency(svc, facts, "dependency_failure")

    def _dependency(self, svc, facts, ttype):
        ns, nm = svc['namespace'], svc['name']
        deps = svc.get('dependencies', [])
        dep_facts = svc.get('_dep_facts', {})
        # 选一个可注入且 Running 的依赖
        target = next((d for d in deps if dep_facts.get(d, {}).get('running')
                       and dep_facts.get(d, {}).get('selector_labels')), None)
        if not target:
            if not deps:
                return self._mk(nm, ttype, status="NOT_APPLICABLE",
                                detail="无依赖，依赖类测试不适用", applicable=False, counted=False)
            return self._mk(nm, ttype, status=TestStatus.NOT_RUN.value,
                            detail=f"依赖 {deps} 当前不可注入(未运行/无labels)")
        df = dep_facts[target]
        # 网络类必须用 targetPort（tc 作用 pod netns）；缺失回退 service_port
        port = df.get('target_port') or df.get('service_port')
        if ttype == "dependency_latency":
            handle = self.inj.network_delay(ns, df['selector_labels'], target_port=port)
        else:
            handle = self.inj.network_loss(ns, df['selector_labels'], target_port=port,
                                           percent=100)
        eff, ed = self.inj.wait_effective(handle)
        if not eff:
            self.inj.revert(handle)
            return self._mk(nm, ttype, status=TestStatus.ATTEMPTED.value, detail=f"注入未生效:{ed}")
        # 观测上游服务对象的健康（Gremlin: 依赖故障下上游服务是否仍可用）
        m = self.hc.monitor(ns, nm, self.observe_window, probe=svc.get('health_check'))
        self.inj.revert(handle)
        st = TestStatus.PASSED if m["all_healthy"] else TestStatus.FAILED
        return self._mk(nm, ttype, status=st.value, last_run_at=time.time(),
                        detail=f"对依赖 {target} 注入{('延迟' if ttype=='dependency_latency' else '不可达')}: "
                               f"{m['unhealthy_samples']}/{m['samples']} 采样不健康({m['worst']})")

    def run(self, test_type: str, svc: dict, facts) -> TestResult:
        fn = getattr(self, test_type, None)
        if fn is None:
            raise ValueError(f"unknown test type: {test_type}")
        return fn(svc, facts)
