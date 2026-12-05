from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig


@dataclass
class PatternFinding:
    app: str
    template: str
    first_seen: datetime
    count_10m: int
    baseline_10m: float
    flag: Literal["new", "surging"] | None = None


class PatternMiner:
    """Mines log templates per app using Drain3 and flags new or surging patterns."""

    def __init__(self) -> None:
        self._miners: dict[str, TemplateMiner] = {}
        self._first_seen: dict[tuple[str, str], datetime] = {}

    def _miner(self, app: str) -> TemplateMiner:
        if app not in self._miners:
            cfg = TemplateMinerConfig()
            cfg.profiling_enabled = False
            self._miners[app] = TemplateMiner(config=cfg)
        return self._miners[app]

    def mine(
        self,
        app: str,
        lines: list[str],
        now: datetime,
        baselines: dict[str, float] | None = None,
    ) -> list[PatternFinding]:
        miner = self._miner(app)
        cluster_counts: Counter[int] = Counter()
        for line in lines:
            res = miner.add_log_message(line)
            cluster_counts[res["cluster_id"]] += 1

        clusters_by_id = {c.cluster_id: c.get_template() for c in miner.drain.clusters}
        counts: Counter[str] = Counter()
        for cid, cnt in cluster_counts.items():
            counts[clusters_by_id.get(cid, "")] += cnt

        bmap = baselines or {}
        findings: list[PatternFinding] = []
        for tpl, cnt in counts.items():
            key = (app, tpl)
            if key not in self._first_seen:
                self._first_seen[key] = now
            fs = self._first_seen[key]
            base = float(bmap.get(tpl, 0.0))

            flag: Literal["new", "surging"] | None = None
            if (now - fs) <= timedelta(hours=1) and base == 0.0:
                flag = "new"
            elif cnt >= 20 and base > 0 and cnt >= 5.0 * base:
                flag = "surging"

            findings.append(
                PatternFinding(
                    app=app,
                    template=tpl,
                    first_seen=fs,
                    count_10m=cnt,
                    baseline_10m=base,
                    flag=flag,
                )
            )
        return findings
