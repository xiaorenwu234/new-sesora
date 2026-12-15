"""scombo/models.py：核心数据模型（**完全独立于 CNAA 契约/画像**）。

本套件只产出中立的静态检查结果：每条是一个通用 `rule_id`（如
`missing_readiness_probe` / `single_replica_no_hpa` / `http_no_timeout`），
状态为 `FAIL`（发现违规）或 `PASS`（该工具原生确认通过）。
是否把某个 rule_id 解释成 CNAA 契约、是否允许 PASS→COMPLIANT，全部交给
CNAA 侧的映射适配器（evaluation/baselines/static_combo_adapter.py）决定。

数据结构不再出现 contract_id / compliance_findings / baseline_supported 等 CNAA 术语。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ──────────────────────────────────────────────
# 通用静态规则词表：rule_id → domain
# 所有适配器与策略都产出这套中立 rule_id，不绑定任何评估框架
# ──────────────────────────────────────────────

RULE_DOMAIN: dict[str, str] = {
    # K8s 清单层
    "single_replica_no_hpa":        "scalability",
    "missing_readiness_probe":      "resilience",
    "missing_liveness_probe":       "resilience",
    "missing_resource_requests":    "scalability",
    "missing_resource_limits":      "scalability",
    "unpinned_image_tag":           "deployability",
    "pull_policy_not_always":       "deployability",
    "missing_rolling_update_params": "deployability",
    "hostpath_volume_mount":        "scalability",
    "no_prestop_short_grace":       "deployability",
    "missing_pdb":                  "resilience",
    # 源码层
    "http_no_timeout":              "resilience",
    "grpc_no_timeout":              "resilience",
    "swallowed_exception":          "resilience",
    "silent_error_return":          "observability",
    "unbounded_retry":              "resilience",
    "hardcoded_endpoint":           "deployability",
}


def domain_of(rule_id: str) -> str:
    """返回规则所属领域；未知规则归入 general（不猜测）。"""
    return RULE_DOMAIN.get(rule_id, "general")


# 检查状态词表（中立，不出现 VIOLATED/COMPLIANT 等评估术语）
STATUS_FAIL = "FAIL"
STATUS_PASS = "PASS"

# 严重度排序（用于融合时保留最高）
SEVERITY_ORDER: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}


# ──────────────────────────────────────────────
# 数据模型
# ──────────────────────────────────────────────

@dataclass
class ToolResult:
    """单个工具运行后的原始结果。

    Attributes:
        tool:        工具名，如 "polaris"/"kubelinter"/"conftest"/"semgrep"
        ok:          是否正常退出（False 表示超时/可执行缺失等）
        error:       异常信息（ok=False 时填写）
        findings:    解析后的中间检查列表，每条为 dict：
                     {rule_id, domain, target, status, severity, source, message, ...}
                     rule_id=None 表示超出规则词表，仅保留在 raw。
        raw_json:    工具原生 JSON 输出（写入 static_report.json 的 raw 字段）
        polaris_score: 仅 Polaris 使用，0-100 整数
    """
    tool: str
    ok: bool = True
    error: str | None = None
    findings: list[dict] = field(default_factory=list)
    raw_json: Any = None
    polaris_score: int | None = None


@dataclass
class CheckFinding:
    """融合后的单条通用静态检查判定（某 rule_id 在某 target 上的最终状态）。

    Attributes:
        rule_id:  通用规则 ID，如 "single_replica_no_hpa"
        domain:   规则领域，如 "scalability"
        target:   目标服务/工作负载名
        status:   "FAIL" | "PASS"
        severity: "critical" | "high" | "medium" | "low"
        sources:  命中该条的工具名列表，如 ["polaris", "conftest"]
        message:  人类可读描述
    """
    rule_id: str
    target: str
    status: str         # "FAIL" | "PASS"
    domain: str = ""
    severity: str = "medium"
    sources: list[str] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "domain": self.domain,
            "target": self.target,
            "status": self.status,
            "severity": self.severity,
            "sources": self.sources,
            "message": self.message,
        }


@dataclass
class StaticReport:
    """Static-Combo 原生报告，对应 runs/<system>-<run-id>/static_report.json。

    只描述"静态工具扫到了什么"，不含任何 CNAA 契约语义。CNAA 侧适配器读取本结构
    （尤其是 `checks` 列表 + `tools_enabled`）再解释成契约。
    """
    run_id: str
    system_id: str
    tools_enabled: list[str]
    tools_available: dict[str, bool]
    elapsed_s: float = 0.0
    tool_summaries: dict = field(default_factory=dict)
    checks: list[dict] = field(default_factory=list)   # CheckFinding.to_dict()
    raw: dict = field(default_factory=dict)
    raw_counts: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "method": "static_combo",
            "system_id": self.system_id,
            "tools_enabled": self.tools_enabled,
            "tools_available": self.tools_available,
            "elapsed_s": self.elapsed_s,
            "tool_summaries": self.tool_summaries,
            "checks": self.checks,
            "raw": self.raw,
            "raw_counts": self.raw_counts,
        }


# ──────────────────────────────────────────────
# 目录结构工具
# ──────────────────────────────────────────────

def ensure_run_dir(base_dir: str | Path, system_id: str, run_id: str) -> Path:
    """创建并返回 runs/<system_id>-<run_id>/ 路径。"""
    d = Path(base_dir) / f"{system_id}-{run_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d
