"""scombo/adapters/polaris.py：Fairwinds Polaris CLI 封装 + JSON 解析。

真实 JSON 结构（polaris audit --format json，v10.x）：
{
  "Score": 68,                       # 顶层 0-100 综合评分
  "Results": [
    {
      "Name": "frontend",
      "Kind": "Deployment",
      "Results": {...},              # 顶层 pod 级检查（deploymentMissingReplicas / missingPodDisruptionBudget）
      "PodResult": {
        "Results": {...},            # pod 级检查（hostPIDSet / hostPathSet ...）
        "ContainerResults": [        # 容器级检查（探针 / 资源 / 镜像 tag 全部在这里）
          {"Name": "server", "Results": {"readinessProbeMissing": {...}, ...}}
        ]
      }
    }
  ]
}

⚠ 关键 Bug 修复：v10.x 把探针/资源/镜像等容器级检查放在 ctrl["PodResult"]["ContainerResults"]，
而非顶层 ctrl["ContainerResults"]。旧代码只读顶层，导致漏掉全部探针/资源/镜像检查、PASS 恒为 0。
现同时兼容 ctrl["Results"]、ctrl["PodResult"]["Results"]、ctrl["PodResult"]["ContainerResults"]
以及旧版 ctrl["ContainerResults"]。

关键设计（双态映射）：
- Success=true  → 输出 status="PASS"（供 CNAA 映射层判定契约 COMPLIANT）
- Success=false → 输出 status="FAIL"
- 未知 checkID → rule_id=None，只写入 raw，不参与判定（避免误报）
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..models import ToolResult, domain_of, STATUS_FAIL, STATUS_PASS


# Polaris checkID → 通用 rule_id 显式常量表（超出范围的进 raw，rule_id=None）
# 值是通用静态规则 ID（不是 CNAA 契约），domain 由 models.RULE_DOMAIN 统一解析
POLARIS_MAP: dict[str, str] = {
    # 探针
    "readinessProbeMissing": "missing_readiness_probe",
    "livenessProbeMissing":  "missing_liveness_probe",
    # 资源 requests/limits
    "cpuRequestsMissing":    "missing_resource_requests",
    "memoryRequestsMissing": "missing_resource_requests",
    "cpuLimitsMissing":      "missing_resource_limits",
    "memoryLimitsMissing":   "missing_resource_limits",
    # 镜像 tag / 拉取策略
    "tagNotSpecified":       "unpinned_image_tag",
    "imageTagMissing":       "unpinned_image_tag",   # 部分版本命名差异
    "pullPolicyNotAlways":   "pull_policy_not_always",
    # 副本数（Polaris 无 HPA 视野，仅报副本缺失，与 kubelinter/conftest 同归一个 rule_id）
    "deploymentMissingReplicas": "single_replica_no_hpa",
    # PodDisruptionBudget（有价值但旧版未映射，现保留为通用规则，是否使用交 CNAA 映射层）
    "missingPodDisruptionBudget": "missing_pdb",
    # 严重度映射（Polaris 用 danger/warning/insight，统一映射到 critical/high/medium/low）
}

SEV_MAP: dict[str, str] = {
    "danger":   "critical",
    "critical": "critical",
    "warn":     "high",
    "warning":  "high",
    "insight":  "medium",
}


def run_polaris(
    manifest_dir: str | Path,
    executable: str = "polaris",
    timeout_s: int = 120,
) -> ToolResult:
    """执行 polaris audit 并解析为 ToolResult。"""
    result = ToolResult(tool="polaris")

    exe = shutil.which(executable)
    if not exe:
        result.ok = False
        result.error = f"polaris executable not found in PATH: {executable}"
        return result

    cmd = [exe, "audit", "--audit-path", str(manifest_dir), "--format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result.ok = False
        result.error = f"polaris timeout after {timeout_s}s"
        return result
    except Exception as e:
        result.ok = False
        result.error = f"polaris run error: {e}"
        return result

    # Polaris 退出码：0=success, 其他表示审计发现问题或有错误；stdout 依然是有效 JSON
    raw_text = proc.stdout.strip()
    if not raw_text:
        result.ok = False
        result.error = f"polaris empty stdout, rc={proc.returncode}, stderr={proc.stderr[:200]}"
        return result
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as e:
        result.ok = False
        result.error = f"polaris JSON parse error: {e}"
        return result

    result.raw_json = data
    result.polaris_score = data.get("Score")
    result.findings = _parse_results(data)
    return result


def _parse_results(data: dict) -> list[dict]:
    """从 Polaris JSON 抽取标准检查列表。

    每条 finding：
    {rule_id, domain, target, status, severity, source: "polaris", message, check_id}
    非规则项 check_id 会返回 rule_id=None，由 aggregator 过滤。
    """
    findings: list[dict] = []
    for ctrl in data.get("Results", []) or []:
        target = ctrl.get("Name", "unknown")
        pod_res = ctrl.get("PodResult") or {}
        # Pod 级检查：顶层 ctrl["Results"] 与 PodResult["Results"] 都要扫
        _consume_check_map(ctrl.get("Results") or {}, target, findings)
        _consume_check_map(pod_res.get("Results") or {}, target, findings)
        # 容器级检查：优先 PodResult["ContainerResults"]，兼容旧版顶层 ContainerResults
        container_results = pod_res.get("ContainerResults") or ctrl.get("ContainerResults") or []
        for cres in container_results:
            cname = cres.get("Name", target)
            _consume_check_map(cres.get("Results") or {}, target, findings, container=cname)
    return findings


def _consume_check_map(
    check_map: dict,
    target: str,
    out: list[dict],
    container: str | None = None,
) -> None:
    for check_id, chk in check_map.items():
        if not isinstance(chk, dict):
            continue
        success = bool(chk.get("Success", False))
        severity_raw = chk.get("Severity", "insight")
        descs = chk.get("Descriptions") or []
        message = "; ".join(descs) if descs else chk.get("Message", check_id)
        rule_id = POLARIS_MAP.get(check_id)
        entry = {
            "rule_id": rule_id,           # None 表示超规则范围
            "domain": domain_of(rule_id) if rule_id else None,
            "target": target,
            "status": STATUS_PASS if success else STATUS_FAIL,
            "severity": SEV_MAP.get(severity_raw, "medium"),
            "source": "polaris",
            "message": message,
            "check_id": check_id,
            "container": container,
        }
        out.append(entry)
