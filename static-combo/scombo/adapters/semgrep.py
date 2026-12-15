"""scombo/adapters/semgrep.py：Semgrep 多语言扫描 + 路径归属到 service。

Semgrep JSON 输出（semgrep scan --json --quiet）：
{
  "results": [
    {
      "check_id": "rules.go.http-client-no-timeout",
      "path": "/abs/path/src/frontend/main.go",
      "start": {"line": 42, "col": 1},
      "end":   {"line": 42, "col": 30},
      "extra": {
        "message": "HTTP client without timeout",
        "severity": "WARNING",
        "metadata": {"contract": "RES-001", "language": "go"}
      }
    }
  ],
  "errors": [],
  "stats": {...}
}

路径归属：
1. Path(p).resolve().relative_to(Path(repo_path).resolve())  → 得 POSIX 相对路径；
2. 用最长前缀匹配 service_mapping[svc].source_dir → 得 service 名；
3. 未匹配到任何 service → 归到 "unmapped"，aggregator 会过滤掉。

契约映射：
- 从 rule extra.metadata.rule_id 读取通用规则 ID（如 http_no_timeout），domain 取 metadata.category；
- 若 metadata 缺失，回退到按 semgrep rule id 尾段关键字推断通用 rule_id。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..models import ToolResult, domain_of, STATUS_FAIL


# semgrep rule id 尾段关键字 → 通用 rule_id 回退表（当 yaml 未写 metadata.rule_id 时）
RULE_ID_FALLBACK: dict[str, str] = {
    "grpc-no-timeout":     "grpc_no_timeout",
    "grpc-no-deadline":    "grpc_no_timeout",
    "grpc-dial":           "grpc_no_timeout",
    "grpc-channel":        "grpc_no_timeout",
    "no-timeout":          "http_no_timeout",
    "swallow":             "swallowed_exception",
    "empty-catch":         "swallowed_exception",
    "catch-return":        "silent_error_return",
    "except-continue":     "silent_error_return",
    "unbounded-retry":     "unbounded_retry",
    "no-max-attempts":     "unbounded_retry",
    "while-true":          "unbounded_retry",
    "hardcoded-endpoint":  "hardcoded_endpoint",
    "hardcoded-url":       "hardcoded_endpoint",
}


def run_semgrep(
    repo_path: str | Path,
    rules_dir: str | Path,
    services: dict[str, object],
    executable: str = "semgrep",
    timeout_s: int = 300,
    max_memory_mb: int = 2048,
) -> ToolResult:
    result = ToolResult(tool="semgrep")

    exe = shutil.which(executable)
    if not exe:
        result.ok = False
        result.error = f"semgrep executable not found: {executable}"
        return result

    repo = Path(repo_path).resolve()
    rules = Path(rules_dir).resolve()
    if not rules.exists():
        result.ok = False
        result.error = f"semgrep rules_dir not found: {rules}"
        return result

    cmd = [
        exe, "scan",
        "--config", str(rules),
        "--json",
        "--quiet",
        "--metrics=off",
        "--disable-version-check",
        f"--max-memory={max_memory_mb * 1024 * 1024}",
        str(repo),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        result.ok = False
        result.error = f"semgrep timeout after {timeout_s}s"
        return result
    except Exception as e:
        result.ok = False
        result.error = f"semgrep run error: {e}"
        return result

    raw = proc.stdout.strip()
    if not raw:
        result.ok = False
        result.error = f"semgrep empty stdout rc={proc.returncode} stderr={proc.stderr[:200]}"
        return result
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        result.ok = False
        result.error = f"semgrep JSON parse error: {e}"
        return result

    result.raw_json = data
    result.findings = _parse_semgrep(data, repo, services)
    return result


# ──────────────────────────────────────────────
# 解析
# ──────────────────────────────────────────────

def _parse_semgrep(
    data: dict,
    repo_root: Path,
    services: dict[str, object],
) -> list[dict]:
    findings: list[dict] = []
    for r in data.get("results", []) or []:
        path = r.get("path", "")
        target = _map_path_to_service(path, repo_root, services)
        if not target:
            continue  # 未归属到任何 service 的结果丢弃
        extra = r.get("extra") or {}
        meta = extra.get("metadata") or {}
        rule_id = meta.get("rule_id") or _fallback_rule_id(r.get("check_id", ""))
        domain = meta.get("category") or (domain_of(rule_id) if rule_id else None)
        severity = _sev_from_semgrep(extra.get("severity", "WARNING"))
        findings.append({
            "rule_id": rule_id,
            "domain": domain,
            "target": target,
            "status": STATUS_FAIL,       # Semgrep 只报命中的问题，无法给出 PASS
            "severity": severity,
            "source": "semgrep",
            "message": extra.get("message", r.get("check_id", "")),
            "check_id": r.get("check_id", ""),
            "path": path,
            "line": (r.get("start") or {}).get("line"),
        })
    return findings


def _map_path_to_service(
    abs_path: str,
    repo_root: Path,
    services: dict[str, object],
) -> str | None:
    """把 Semgrep 报告的绝对路径归属到服务名。

    `services` 兼容两种形式：
      - 简洁形式：{svc_name: source_dir(str|None)}（suite 文件采用）；
      - 旧字典形式：{svc_name: {"source_dir": ...}}（CNAA profile 采用）。
    使用最长前缀匹配，兼容 "src/frontend" 与 "ts-order-service" 两种目录命名。
    """
    if not abs_path:
        return None
    try:
        p = Path(abs_path).resolve()
        rel = p.relative_to(repo_root)
    except Exception:
        # 有些 Semgrep 输出已经是相对路径；尝试直接处理
        rel = Path(abs_path)

    rel_posix = rel.as_posix().lstrip("./")
    best: str | None = None
    best_len = -1
    for svc, info in services.items():
        # 归一化 source_dir：兼容 value 直接为 str|None 或 {source_dir: ...}
        if isinstance(info, dict):
            src_dir = info.get("source_dir")
        else:
            src_dir = info
        if not src_dir:
            continue
        src_norm = str(src_dir).rstrip("/").lstrip("./")
        # 完全等于或以 src_dir/ 开头都算命中
        if rel_posix == src_norm or rel_posix.startswith(src_norm + "/"):
            if len(src_norm) > best_len:
                best = svc
                best_len = len(src_norm)
    return best


def _fallback_rule_id(check_id: str) -> str | None:
    """从 semgrep rule id 尾段关键字推断通用 rule_id（当 metadata.rule_id 缺失时）。"""
    cid = check_id.lower()
    # 先匹配更具体的 grpc 类，再匹配一般关键字
    for key, rule_id in RULE_ID_FALLBACK.items():
        if key in cid:
            return rule_id
    return None


def _sev_from_semgrep(sev: str) -> str:
    s = (sev or "").upper()
    if s == "ERROR":
        return "high"
    if s == "WARNING":
        return "medium"
    if s == "INFO":
        return "low"
    return "medium"
