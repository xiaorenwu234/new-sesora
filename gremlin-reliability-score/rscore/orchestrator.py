"""端到端编排：scan -> detected risks -> dynamic tests -> score -> persist -> report。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .k8s import Kubectl
from .injection import Injection
from .healthcheck import HealthCheck
from .tests import TestRunner
from .detected_risks import scan_service
from .scoring import compute_service_score, team_average
from .suite import Suite, plan_dynamic_tests
from .extra_credit import compute_extra_credit
from .history import HistoryStore
from .models import Category
from . import reporter


class Orchestrator:
    def __init__(self, cfg: dict, base_dir: Path):
        self.cfg = cfg
        self.base_dir = base_dir
        self.kc = Kubectl(cfg["kubeconfig"], cfg.get("kubectl_bin", "kubectl"))
        self.inj = Injection(self.kc, cfg)
        self.hc = HealthCheck(self.kc, cfg)
        self.runner = TestRunner(self.kc, self.inj, self.hc, cfg)
        self.cluster = cfg.get("cluster", {})

    def _dep_facts(self, namespace: str, deps: list[str]) -> dict:
        out = {}
        for d in deps:
            f = self.kc.inspect_service(namespace, d)
            out[d] = {
                "replicas": f.replicas, "running": f.running,
                "selector_labels": f.selector_labels,
                "target_port": f.target_port, "service_port": f.service_port,
            }
        return out

    def run_system(self, suite: Suite, do_dynamic: bool = True, run_id: str | None = None,
                   only_services: list[str] | None = None) -> dict:
        run_id = run_id or time.strftime("%Y%m%d-%H%M%S")
        ns = suite.namespace
        self.hc.http_probe_url = self.cfg.get("http_probe_url")
        plan = plan_dynamic_tests(suite)
        svc_list = suite.services
        if only_services:
            svc_list = [s for s in svc_list if s["name"] in only_services]

        service_scores = []
        all_scenarios = []
        for svc in svc_list:
            name = svc["name"]
            svc = dict(svc)
            svc.setdefault("namespace", ns)
            facts = self.kc.inspect_service(ns, name)
            # 依赖事实注入（供 SPOF 检测与依赖类测试选目标）
            if svc.get("dependencies"):
                svc["_dep_facts"] = self._dep_facts(ns, svc["dependencies"])

            tests = []
            # 1) Detected Risks（静态，恒定执行）
            tests += scan_service(facts, svc, self.cluster, suite.detected_risk_checks)

            # 2) 动态测试
            dyn_types = plan.get(name, [])
            if do_dynamic:
                for ttype in dyn_types:
                    try:
                        tests.append(self.runner.run(ttype, svc, facts))
                    except Exception as e:   # 注入异常不阻断整体，记 ATTEMPTED(不计分)
                        tests.append(self.runner._mk(name, ttype,
                                     status="ATTEMPTED", detail=f"执行异常: {e}"))
            else:
                # 静态模式：已规划但未跑 -> NOT_RUN(0)，忠实反映"未测试"
                from .tests import TEST_META
                for ttype in dyn_types:
                    tests.append(self.runner._mk(name, ttype, status="NOT_RUN",
                                 detail="静态模式未执行动态测试"))

            # 3) Extra Credit / Other category scenarios
            scenarios, other_tests = (self._run_scenarios(suite, name, ns)
                                      if do_dynamic else ([], []))
            all_scenarios += scenarios
            tests += other_tests   # as_test scenarios 归入 Other 类别计入分母
            ec = compute_extra_credit(
                scenarios + self._history_scenarios(suite.system_id, name),
                enabled=self.cfg.get("extra_credit_enabled", True))

            ss = compute_service_score(name, ns, tests, extra_credit=ec, run_id=run_id,
                                       ref_now=time.time())
            service_scores.append(ss)

        result = {
            "system_id": suite.system_id, "namespace": ns, "run_id": run_id,
            "services": [s.to_dict() for s in service_scores],
            "trends": {}, "run_dir": "",
            "_scenarios": all_scenarios,
        }
        return self._persist(suite, result, service_scores)

    def _run_scenarios(self, suite: Suite, svc_name: str, ns: str) -> tuple[list[dict], list]:
        """Run extra scenarios. Returns (bonus_scenarios, other_category_test_results).

        scenario fields:
          name, service, test (test_type), as_test (bool, default False)
        - as_test=True: 结果计入 Category.OTHER，参与主分母计算。
        - as_test=False: 仅作为 Extra Credit 加分依据。
        """
        bonus_out = []
        other_tests = []
        for sc in suite.extra_scenarios:
            if sc.get("service") != svc_name:
                continue
            ttype = sc.get("test", "pod_failure")
            facts = self.kc.inspect_service(ns, svc_name)
            svc_def = suite.svc_by_name().get(svc_name, {})
            svc = {"name": svc_name, "namespace": ns,
                   "dependencies": svc_def.get("dependencies", []),
                   "health_check": svc_def.get("health_check")}
            if svc["dependencies"]:
                svc["_dep_facts"] = self._dep_facts(ns, svc["dependencies"])
            r = self.runner.run(ttype, svc, facts)
            scenario_name = sc.get("name", f"{svc_name}:{ttype}")
            # 无论 as_test 与否都记入 bonus 统计（只要通过就 +1）
            bonus_out.append({"name": scenario_name, "service": svc_name,
                             "passed": r.status == "PASSED", "passed_at": time.time()})
            # as_test 则额外产出一条 Other 类别测试计入分母
            if sc.get("as_test"):
                r.category = Category.OTHER.value
                r.test_id = f"{svc_name}:other:{scenario_name}"
                other_tests.append(r)
        return bonus_out, other_tests

    def _history_scenarios(self, system_id: str, svc_name: str) -> list[dict]:
        try:
            hist = HistoryStore(self.base_dir / self.cfg.get("output_dir", "runs") / "history.jsonl")
            return hist.passed_scenarios(system_id, svc_name)
        except Exception:
            return []

    def _persist(self, suite: Suite, result: dict, service_scores) -> dict:
        out_dir = self.base_dir / self.cfg.get("output_dir", "runs") / f"{suite.system_id}-{result['run_id']}"
        out_dir.mkdir(parents=True, exist_ok=True)
        hist_path = self.base_dir / self.cfg.get("output_dir", "runs") / "history.jsonl"
        hist = HistoryStore(hist_path)
        # 趋势
        for s in service_scores:
            pts = hist.trend(suite.system_id, s.service)
            if pts:
                result["trends"][s.service] = pts
        result["run_dir"] = str(out_dir)

        report = reporter.generate(result)
        (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        (out_dir / "report.md").write_text(reporter.to_markdown(report))
        hist.append({"system_id": suite.system_id, "run_id": result["run_id"],
                     "ts": time.time(), "services": result["services"],
                     "scenarios": result.get("_scenarios", [])})
        report["_out_dir"] = str(out_dir)
        return report
