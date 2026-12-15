"""scombo/adapters/conftest.py：OPA Conftest --combine 封装 + JSON 解析。

真实 JSON 结构（conftest test --combine --output json）：
[
  {
    "filename": "combined.json",
    "results": [
      {
        "successes": 0,
        "failures": [
          {
            "msg": "replicas=1 < 2 and no HPA targets frontend",   # ← 顶层字符串
            "metadata": {                                          # ← 其余键全部进 metadata
              "contract": "SCA-001",
              "target": "frontend",
              "severity": "medium"
              // ⚠ 注意 metadata 内 **没有** msg 键（Conftest 已提升到顶层）
            }
          }
        ],
        "warnings": [],
        "skipped": []
      }
    ]
  }
]

⚠ 陷阱（对齐 history/pitfall）：Rego 中 `violation contains {"msg": ..., "contract": ...}`
的 msg 键会被 Conftest 抽出到 failures[].msg，**metadata 里取不到 msg**——因此本项目内
所有约定字符串都必须显式写到 msg 键，其他结构化字段（contract/target/severity）才进 metadata。

命令：
    conftest test --combine --policy policies/combo.rego --output json <combined.json>
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..models import ToolResult, domain_of, STATUS_FAIL


def run_conftest(
    combine_json_path: str | Path,
    policy_path: str | Path,
    executable: str = "conftest",
    timeout_s: int = 60,
    combine: bool = True,
) -> ToolResult:
    result = ToolResult(tool="conftest")

    exe = shutil.which(executable)
    if not exe:
        result.ok = False
        result.error = f"conftest executable not found: {executable}"
        return result

    cmd = [exe, "test", "--output", "json", "--policy", str(policy_path)]
    if combine:
        cmd.append("--combine")
    cmd.append(str(combine_json_path))

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result.ok = False
        result.error = f"conftest timeout after {timeout_s}s"
        return result
    except Exception as e:
        result.ok = False
        result.error = f"conftest run error: {e}"
        return result

    # Conftest 在有 failure 时会以非零码退出（exit 1），但 stdout 依然是有效 JSON
    raw = proc.stdout.strip()
    if not raw:
        # 空 stdout 表示无 failure（也可能全 passed），此时是有效结果
        result.raw_json = []
        result.findings = []
        return result
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        result.ok = False
        result.error = f"conftest JSON parse error: {e}"
        return result

    result.raw_json = data
    result.findings = _parse_conftest(data)
    return result


def _parse_conftest(data: list | dict) -> list[dict]:
    """解析 Conftest JSON 输出为中间 finding 列表。

    Conftest 0.56+ 的真实结构：
        [ {"filename": ..., "namespace": ..., "successes": N, "failures": [ {msg, metadata} ] } ]
    旧版可能存在 file_entry["results"][i]["failures"]，两种都兼容。
    """
    findings: list[dict] = []
    if isinstance(data, dict):
        data = [data]
    for file_entry in data or []:
        if not isinstance(file_entry, dict):
            continue
        # 收集本 file_entry 下所有 failure（包括旧 results[] 包装）
        all_failures: list[dict] = list(file_entry.get("failures", []) or [])
        for r in file_entry.get("results", []) or []:
            if isinstance(r, dict):
                all_failures.extend(r.get("failures", []) or [])
        for f in all_failures:
            meta = f.get("metadata") or {}
            # msg 在顶层，**不在 metadata 内**
            msg = f.get("msg", "") or meta.get("message", "")
            rule_id = meta.get("rule_id")
            target = meta.get("target", "unknown")
            severity = meta.get("severity", "medium")
            findings.append({
                "rule_id": rule_id,           # None 表示超规则范围
                "domain": meta.get("domain") or (domain_of(rule_id) if rule_id else None),
                "target": target,
                "status": STATUS_FAIL,        # Conftest 只报 deny/violation，无 PASS 概念
                "severity": severity,
                "source": "conftest",
                "message": msg,
                "check_id": meta.get("check_id", "rego_violation"),
            })
        # successes / skipped 不产出 finding
    return findings
