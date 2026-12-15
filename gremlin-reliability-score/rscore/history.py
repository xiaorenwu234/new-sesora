"""趋势存储：每次 run 追加一条快照到 runs/history.jsonl，支持随时间追踪 Reliability Score。

对应 Gremlin "tracks your reliability score over time"。
"""
from __future__ import annotations

import json
import time
from pathlib import Path


class HistoryStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()

    def append(self, snapshot: dict) -> None:
        snapshot.setdefault("ts", time.time())
        with self.path.open("a") as f:
            f.write(json.dumps(snapshot, ensure_ascii=False) + "\n")

    def load(self, system_id: str | None = None) -> list[dict]:
        out = []
        with self.path.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if system_id is None or rec.get("system_id") == system_id:
                    out.append(rec)
        return out

    def trend(self, system_id: str, service: str) -> list[dict]:
        """返回该服务历次 run 的 (ts, run_id, total_score) 升序序列。"""
        pts = []
        for rec in self.load(system_id):
            for s in rec.get("services", []):
                if s["service"] == service:
                    pts.append({"ts": rec["ts"], "run_id": rec.get("run_id"),
                                "total_score": s.get("total_score")})
        pts.sort(key=lambda x: x["ts"])
        return pts

    def passed_scenarios(self, system_id: str, service: str) -> list[dict]:
        """汇总该服务历史上通过的 extra scenarios（供 Extra Credit 去重/周过滤）。"""
        out = []
        for rec in self.load(system_id):
            for sc in rec.get("scenarios", []):
                if sc.get("service") == service:
                    out.append(sc)
        return out
