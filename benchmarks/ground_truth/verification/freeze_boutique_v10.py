#!/usr/bin/env python3
"""online-boutique GT v10 冻结：OBS-002 recommendationservice 独立补验裁决。

输入（全部独立证据，不 import CNAA 模块、不读 CNAA run 产物）：
  - benchmarks/ground_truth/boutique_ground_truth.yaml（v9，115 条，原样保留）
  - runs/gt-verify-delay-productcatalogservice-3000/result.json（独立 harness
    verify_pending.py net-delay，2026-12-20 10:09-10:10 故障窗）
  - kubectl logs deploy/recommendationservice --since=3600s 全量复核（0 错误行）
  - example/microservices-demo/src/recommendationservice/recommendation_server.py
    L70-86 源码事实（ListProducts 调用无 try/except、无错误日志）
裁决：OBS-002 recommendationservice = VIOLATED（扩覆盖 ×1）。
  v7 "rec 缺测不补"针对 60% 丢包窗（gRPC 重试吸收，rec 自身 0 错误 span，
  缺测不定罪）；本 delay 窗是不同故障场景且证据充分：
  ① rec 自身出站客户端调用 73 条错误 span（hipstershop.ProductCatalogService/
     ListProducts，_InactiveRpcError UNAVAILABLE，jaeger 归因确证非客户端取消）；
  ② 故障窗 rec 错误日志 0 行（harness error_log_lines + kubectl --since=3600s
     全量 grep error/exception/traceback/unavailable = 0，仅 INFO Recv 日志）；
  ③ 用户可见损害：locust err 3.9%→68.0%（佐证门禁 >0.02 满足）；
  ④ 源码事实：异常直抛 gRPC 框架，应用层无日志无指标——错误对运维不可见。
  与 frontend OBS-002 V（v7）同口径：错误 span 在位但日志无信号即违约。
用法：python freeze_boutique_v10.py          # 只打印复核摘要
      python freeze_boutique_v10.py --confirm # 复核通过后写入 GT
"""
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "benchmarks/ground_truth/boutique_ground_truth.yaml"
RESULT = ROOT / "runs/gt-verify-delay-productcatalogservice-3000/result.json"
DATE = "2026-12-20"

HEADER = """# online-boutique 冻结 Ground Truth v10
# 冻结日期：2026-12-20（v9 115 条原样保留 + OBS-002 rec 独立补验裁决 1 条 = 116）
#
# v10 变更（独立 harness verify_pending.py net-delay，
# runs/gt-verify-delay-productcatalogservice-3000/result.json）：
#   OBS-002 recommendationservice = VIOLATED（扩覆盖 ×1）：productcatalog
#   3000ms delay 90s 窗，rec 自身出站 ListProducts 客户端调用 73 条错误 span
#   （_InactiveRpcError UNAVAILABLE，jaeger 归因确证）但错误日志 0 行
#   （harness + kubectl --since=3600s 全量复核），locust err 3.9%→68.0%
#   用户可见损害确证；源码 recommendation_server.py L70-86 无 try/except
#   无错误日志（异常直抛 gRPC 框架，应用层不可见）。与 frontend OBS-002 V
#   同口径。v7 "rec 缺测不补"针对丢包窗 0 错误 span（缺测不定罪），本 delay
#   窗证据充分属不同故障场景的合法补验，非选择性修正。既有 115 条一律不改。
#   下方 v9 头部与全部条目原样保留（历史记录）。
#
"""

RATIONALE = ("productcatalog delay 窗 rec 出站 ListProducts 73 条错误 span"
             "（_InactiveRpcError UNAVAILABLE）但错误日志 0 行（kubectl 全量复核），"
             "locust err 3.9%→68.0% 用户可见损害；源码无 try/except 无错误日志，"
             "异常对运维不可见（与 frontend OBS-002 V 同口径；v7 丢包窗 0 错误 span"
             "缺测不补，本 delay 窗证据充分）")
VERIF = ("独立 harness verify_pending.py net-delay --fault productcatalogservice "
         "--percent 3000 --observe recommendationservice,frontend, "
         "runs/gt-verify-delay-productcatalogservice-3000 + kubectl logs 全量复核 "
         "+ recommendation_server.py L70-86 源码事实, 2026-12-20")


def main():
    confirm = "--confirm" in sys.argv
    r = json.loads(RESULT.read_text())
    rec = r["during"]["recommendationservice"]
    logs = r["error_logs"]["recommendationservice"]["error_log_line_count"]
    loc_b = r["baseline_locust"]["error_rate"]
    loc_d = r["during_locust"]["error_rate"]
    assert rec["error_count"] > 0 and logs == 0 and loc_d - loc_b > 0.02, \
        (rec["error_count"], logs, loc_b, loc_d)
    v9_text = GT.read_text()
    v9 = yaml.safe_load(v9_text)
    key = ("OBS-002", "recommendationservice")
    assert key not in {(e["contract_id"], e["target"]) for e in v9}, "already in v9"
    line = (f'- {{contract_id: OBS-002, target: recommendationservice, '
            f'expected_state: VIOLATED, status: confirmed, '
            f'rationale: "{RATIONALE}", verification: "{VERIF}"}}')
    total = len(v9) + 1
    states = Counter(e["expected_state"] for e in v9)
    states["VIOLATED"] += 1
    print(f"v9 entries: {len(v9)}")
    print(f"evidence: err_spans={rec['error_count']} logs={logs} "
          f"locust {loc_b:.3f}->{loc_d:.3f}")
    print(f"to add: 1 OBS-002/recommendationservice VIOLATED")
    print(f"total: {total} states: {dict(states)}")
    if not confirm:
        print("dry-run（--confirm 写入）")
        return
    GT.write_text(HEADER + v9_text.rstrip() + "\n" + line + "\n")
    check = yaml.safe_load(GT.read_text())
    assert len(check) == total, (len(check), total)
    print(f"written {GT} ({total} entries, parse OK)")


if __name__ == "__main__":
    main()