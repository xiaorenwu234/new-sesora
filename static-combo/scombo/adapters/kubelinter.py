"""scombo/adapters/kubelinter.py：StackRox KubeLinter CLI 封装 + JSON 解析。

真实 JSON 结构（kube-linter lint --format json）：
{
  "Errors": [],
  "InvalidFiles": [],
  "Reports": [
    {
      "Object": {
        "FileName": "deployment.yaml",
        "K8sObject": {
          "metadata": {"name": "frontend", ...},
          "kind": "Deployment"
        }
      },
      "Results": [                        # 每个 Report 下的 violations
        {
          "Diagnostic": {
            "Code": "RLB002",
            "Message": "容器未配置 readinessProbe",
            "Type": "ReadinessProbeMissing"
          }
        }
      ],
      "Warnings": []
    }
  ],
  "Summary": {...}
}

⚠ 关键陷阱（对齐 history/pitfall）：
1. 报告名在 Reports[].Object.K8sObject.Name，**不是** Metadata.Name（大小写敏感），也不在顶层 Name；
2. 消息在 Diagnostic.Message，**不是** 顶层 Message；
3. KubeLinter JSON 输出**没有 Severity 字段**，需要按 Diagnostic.Type 自建映射；
4. KubeLinter 只报**违规项**（Results[] 中出现的都是失败），通过项不会列出，因此**不能像 Polaris
   那样原生给出 COMPLIANT**，只能提供 VIOLATED 证据。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..models import ToolResult, domain_of, STATUS_FAIL


# v0.8.3：Reports[].Check 为 kebab-case，直接映射到通用 rule_id
KUBELINTER_MAP: dict[str, str] = {
    "no-readiness-probe":             "missing_readiness_probe",
    "no-liveness-probe":              "missing_liveness_probe",
    "unset-cpu-requirements":         "missing_resource_requests",
    "unset-memory-requirements":      "missing_resource_requests",
    "minimum-replicas":               "single_replica_no_hpa",
    "minimum-three-replicas":         "single_replica_no_hpa",
    "dangling-horizontalpodautoscaler": "single_replica_no_hpa",
    "latest-tag":                     "unpinned_image_tag",
    "no-rolling-update-strategy":     "missing_rolling_update_params",
    "host-mounts":                    "hostpath_volume_mount",
}

# 旧版 Reports[].Results[].Diagnostic.Type (PascalCase) → rule_id 兼容兜底
KUBELINTER_TYPE_MAP: dict[str, str] = {
    "MinimumReplicasAvailable":  "single_replica_no_hpa",
    "MissingReplicas":           "single_replica_no_hpa",
    "ReadinessProbeMissing":     "missing_readiness_probe",
    "LivenessProbeMissing":      "missing_liveness_probe",
    "MissingMemoryLimits":       "missing_resource_limits",
    "MissingMemoryRequests":     "missing_resource_requests",
    "MissingCPURequests":        "missing_resource_requests",
    "MissingCPULimits":          "missing_resource_limits",
    "UntaggedImage":             "unpinned_image_tag",
    "ImageTagMissing":           "unpinned_image_tag",
    "ImagePullPolicyNotAlways":  "pull_policy_not_always",
    "DisallowEmptyDir":          "hostpath_volume_mount",
}

# 检查名（kebab 或 Pascal 均可）→ 严重度（KubeLinter 原生无 Severity）
KUBELINTER_SEVERITY: dict[str, str] = {
    "no-readiness-probe":       "high",
    "no-liveness-probe":        "medium",
    "unset-cpu-requirements":   "medium",
    "unset-memory-requirements": "medium",
    "minimum-replicas":         "medium",
    "minimum-three-replicas":   "medium",
    "latest-tag":               "high",
    "no-rolling-update-strategy": "low",
    "host-mounts":              "medium",
    "ReadinessProbeMissing":    "high",
    "LivenessProbeMissing":     "medium",
    "MissingMemoryLimits":      "high",
    "UntaggedImage":            "high",
    "ImagePullPolicyNotAlways": "medium",
}


def run_kubelinter(
    manifest_dir: str | Path,
    executable: str = "kube-linter",
    timeout_s: int = 120,
) -> ToolResult:
    result = ToolResult(tool="kubelinter")

    exe = shutil.which(executable)
    if not exe:
        # 部分发行版命名为 kubelinter（连写）
        exe = shutil.which("kubelinter")
    if not exe:
        result.ok = False
        result.error = f"kube-linter executable not found: {executable}"
        return result

    # --add-all-built-in 打开全部内置检查；v0.8.3 无 --exit-code，非零退出时 stdout 仍是有效 JSON
    cmd = [
        exe, "lint", str(manifest_dir),
        "--format", "json",
        "--add-all-built-in",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result.ok = False
        result.error = f"kube-linter timeout after {timeout_s}s"
        return result
    except Exception as e:
        result.ok = False
        result.error = f"kube-linter run error: {e}"
        return result

    raw = proc.stdout.strip()
    if not raw:
        # 允许"清单里没有任何对象"的情形（如纯 Helm chart 输入目录）作为空结果通过
        result.raw_json = {"Reports": []}
        result.findings = []
        return result
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        result.ok = False
        result.error = f"kube-linter JSON parse error: {e}"
        return result

    result.raw_json = data
    result.findings = _parse_reports(data)
    return result


def _parse_reports(data: dict) -> list[dict]:
    findings: list[dict] = []
    for rep in data.get("Reports", []) or []:
        obj = rep.get("Object") or {}
        k8s = obj.get("K8sObject") or {}
        # v0.8.3 报告名在 Object.K8sObject.Name；旧版在 metadata.name
        target = (
            k8s.get("Name")
            or (k8s.get("metadata") or {}).get("name")
            or "unknown"
        )
        # v0.8.3：每条 Report 直接就是一个 check（顶层 Check + Diagnostic.Message）
        check = rep.get("Check")
        if check:
            diag = rep.get("Diagnostic") or {}
            findings.append(_mk(check, target, diag.get("Message", check), kebab=True))
            continue
        # 旧版兼容：Results[] / Warnings[].Diagnostic.Type
        for section in ("Results", "Warnings"):
            for item in rep.get(section, []) or []:
                diag = item.get("Diagnostic") or {}
                dtype = diag.get("Type", "")
                findings.append(
                    _mk(dtype or diag.get("Code", ""), target, diag.get("Message", dtype), kebab=False)
                )
    return findings


def _mk(check_key: str, target: str, message: str, kebab: bool) -> dict:
    rule_id = (KUBELINTER_MAP if kebab else KUBELINTER_TYPE_MAP).get(check_key)
    return {
        "rule_id": rule_id,           # None 表示超规则范围，进 raw
        "domain": domain_of(rule_id) if rule_id else None,
        "target": target,
        "status": STATUS_FAIL,        # KubeLinter 只报违规，无原生 PASS 概念
        "severity": KUBELINTER_SEVERITY.get(check_key, "medium"),
        "source": "kubelinter",
        "message": message,
        "check_id": check_key,
    }
