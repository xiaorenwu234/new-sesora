"""scombo/manifest_index.py：递归解析 K8s YAML 清单，构建跨资源索引。

设计目的（对齐 plan.txt § 三.1）：
1. 解决旧版非递归漏扫子目录（如 helm 渲染产物、按服务分目录）的问题；
2. 规范化隐式默认值（如 spec.replicas 未写 → 视为 1，供 conftest 跨资源判断使用）；
3. 建立 Deployment ↔ HPA ↔ PDB 的关联映射，让 combo.rego 可以基于 --combine 输入做
   "无 HPA 且副本<2 → SCA-001 VIOLATED" 这类跨资源判断；
4. 输出结构化 dict，同时供各 adapter 复用（避免每个工具各扫各的）。

注意：本模块**只读取静态文件**，绝不连接集群。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml


# ──────────────────────────────────────────────
# 数据模型
# ──────────────────────────────────────────────

@dataclass
class WorkloadView:
    """单个 Pod 模板视角（Deployment/StatefulSet/DaemonSet 或 initContainer/sidecar 变体）。

    每个 Workload 可能产出多个 WorkloadView：主容器视图 + initContainer 视图 + sidecar 视图。
    role 字段用于 conftest 判断某探针缺失是否属于业务关键容器。
    """
    workload_name: str
    kind: str            # Deployment | StatefulSet | DaemonSet
    namespace: str | None
    role: str            # "main" | "init" | "sidecar"
    containers: list[dict] = field(default_factory=list)   # 原始 container spec
    replicas: int | None = None                            # DaemonSet 为 None
    labels: dict[str, str] = field(default_factory=dict)
    has_hpa: bool = False
    has_pdb: bool = False
    strategy: dict | None = None
    termination_grace_seconds: int | None = None
    has_pre_stop_hook: bool = False
    volumes: list[dict] = field(default_factory=list)
    source_file: str = ""


@dataclass
class ManifestIndex:
    """整个 manifest_dir 的解析结果。"""
    workloads: list[WorkloadView] = field(default_factory=list)
    hpas: list[dict] = field(default_factory=list)          # 原始 HPA spec
    pdbs: list[dict] = field(default_factory=list)          # 原始 PDB spec
    other_resources: list[dict] = field(default_factory=list)  # Service/ConfigMap 等（保留 raw）
    files_scanned: int = 0
    errors: list[str] = field(default_factory=list)

    # ── 便捷查询 ──
    def by_name(self, name: str) -> WorkloadView | None:
        for w in self.workloads:
            if w.workload_name == name:
                return w
        return None

    def to_combine_json(self) -> dict:
        """产出供 conftest --combine 使用的组合 JSON。

        结构：
        {
          "workloads": [ {metadata, spec, _hpa, _pdb, ...}, ... ],
          "hpas":      [ ... ],
          "pdbs":      [ ... ]
        }
        """
        return {
            "workloads": [
                {
                    "metadata": {"name": w.workload_name, "namespace": w.namespace, "labels": w.labels},
                    "kind": w.kind,
                    "spec": {
                        "replicas": w.replicas,
                        "strategy": w.strategy,
                        "terminationGracePeriodSeconds": w.termination_grace_seconds,
                        "hasPreStopHook": w.has_pre_stop_hook,
                    },
                    "containers": w.containers,
                    "volumes": w.volumes,
                    "role": w.role,
                    "hpa": w.has_hpa,
                    "pdb": w.has_pdb,
                    "source_file": w.source_file,
                }
                for w in self.workloads
            ],
            "hpas": self.hpas,
            "pdbs": self.pdbs,
        }


# ──────────────────────────────────────────────
# 核心解析函数
# ──────────────────────────────────────────────

def load_manifest_dir(manifest_dir: str | Path) -> ManifestIndex:
    """递归扫描目录，加载所有 K8s YAML，构建索引。

    支持多文档 YAML（用 `---` 分隔）。跳过非字典节点（如注释块）。
    """
    idx = ManifestIndex()
    pdir = Path(manifest_dir)
    if not pdir.exists():
        idx.errors.append(f"manifest_dir not found: {pdir}")
        return idx

    yaml_files: Iterable[Path] = list(pdir.rglob("*.yaml")) + list(pdir.rglob("*.yml"))
    for f in yaml_files:
        try:
            docs = list(yaml.safe_load_all(f.read_text(encoding="utf-8")))
        except Exception as e:
            idx.errors.append(f"parse error {f}: {e}")
            continue
        idx.files_scanned += 1
        for d in docs:
            if not isinstance(d, dict) or "kind" not in d:
                continue
            _dispatch_resource(d, idx, str(f))

    # 关联 HPA / PDB 到 workload
    _link_hpa_pdb(idx)
    return idx


def _dispatch_resource(doc: dict, idx: ManifestIndex, src: str) -> None:
    kind = doc.get("kind")
    if kind in ("Deployment", "StatefulSet", "DaemonSet"):
        _extract_workload(doc, idx, src)
    elif kind == "HorizontalPodAutoscaler":
        idx.hpas.append(doc)
    elif kind == "PodDisruptionBudget":
        idx.pdbs.append(doc)
    else:
        idx.other_resources.append({"kind": kind, "doc": doc, "source_file": src})


def _extract_workload(doc: dict, idx: ManifestIndex, src: str) -> None:
    meta = doc.get("metadata") or {}
    spec = doc.get("spec") or {}
    kind = doc.get("kind", "Workload")
    name = meta.get("name", "unknown")
    ns = meta.get("namespace")
    labels = meta.get("labels") or {}

    # replicas 归一化：Deployment/StatefulSet 未写 → 1；DaemonSet 保持 None
    raw_replicas = spec.get("replicas")
    if kind == "DaemonSet":
        replicas = None
    elif raw_replicas is None:
        replicas = 1
    else:
        replicas = int(raw_replicas)

    # 滚动更新策略
    strategy = (spec.get("strategy") or {}).get("rollingUpdate") if kind == "Deployment" else None

    # Pod 级字段
    pod_spec = (spec.get("template") or {}).get("spec") or {}
    termination_grace = pod_spec.get("terminationGracePeriodSeconds")
    volumes = pod_spec.get("volumes") or []
    main_containers = pod_spec.get("containers") or []
    init_containers = pod_spec.get("initContainers") or []

    # 判定 sidecar：K8s 1.28+ 引入 restartPolicy=Always 的 initContainer 视为 sidecar
    real_init, sidecars = [], []
    for c in init_containers:
        if c.get("restartPolicy") == "Always":
            sidecars.append(c)
        else:
            real_init.append(c)

    # 检查是否有 preStop hook
    has_pre_stop = any(
        ((c.get("lifecycle") or {}).get("preStop")) for c in main_containers
    )

    # 主容器视图
    idx.workloads.append(WorkloadView(
        workload_name=name,
        kind=kind,
        namespace=ns,
        role="main",
        containers=main_containers,
        replicas=replicas,
        labels=labels,
        strategy=strategy,
        termination_grace_seconds=termination_grace,
        has_pre_stop_hook=has_pre_stop,
        volumes=volumes,
        source_file=src,
    ))

    # initContainer 视图（仅在需要时导出，用于 role="init"）
    for c in real_init:
        idx.workloads.append(WorkloadView(
            workload_name=name,
            kind=kind,
            namespace=ns,
            role="init",
            containers=[c],
            replicas=replicas,
            labels=labels,
            source_file=src,
        ))

    # sidecar 视图
    for c in sidecars:
        idx.workloads.append(WorkloadView(
            workload_name=name,
            kind=kind,
            namespace=ns,
            role="sidecar",
            containers=[c],
            replicas=replicas,
            labels=labels,
            source_file=src,
        ))


def _link_hpa_pdb(idx: ManifestIndex) -> None:
    """把 HPA / PDB 关联回对应 workload（只处理 role=main 的主视图）。"""
    # HPA：按 spec.scaleTargetRef.name + kind 匹配
    hpa_targets: set[tuple[str, str]] = set()
    for h in idx.hpas:
        ref = (h.get("spec") or {}).get("scaleTargetRef") or {}
        if ref.get("name"):
            hpa_targets.add((ref["name"], ref.get("kind", "Deployment")))

    # PDB：按 spec.selector.matchLabels 子集匹配 workload labels
    pdb_selectors: list[dict[str, str]] = []
    for p in idx.pdbs:
        sel = ((p.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
        if sel:
            pdb_selectors.append(sel)

    for w in idx.workloads:
        if w.role != "main":
            continue
        if (w.workload_name, w.kind) in hpa_targets:
            w.has_hpa = True
        for sel in pdb_selectors:
            if all(w.labels.get(k) == v for k, v in sel.items()):
                w.has_pdb = True
                break


# ──────────────────────────────────────────────
# 导出工具（供 conftest --combine 使用）
# ──────────────────────────────────────────────

def dump_combine(idx: ManifestIndex, out_path: str | Path) -> Path:
    """把组合索引写入临时 JSON 文件，返回路径，供 conftest 读取。

    conftest --combine 接收的是 YAML/JSON 目录或文件；这里用 JSON 更方便。
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(idx.to_combine_json(), indent=2), encoding="utf-8")
    return out
