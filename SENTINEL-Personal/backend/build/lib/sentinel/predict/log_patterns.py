from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
from typing import Literal

from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

_MAX_CLUSTERS = 2000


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
            cfg.drain_max_clusters = _MAX_CLUSTERS
            self._miners[app] = TemplateMiner(config=cfg)
        return self._miners[app]

    def dump_state(self) -> bytes:
        """Serialize first-seen timestamps and known templates (safe JSON, no pickle)."""
        first_seen_list = [
            [app, tpl, dt.isoformat()]
            for (app, tpl), dt in self._first_seen.items()
        ]
        templates_by_app = {
            app: [c.get_template() for c in list(m.drain.clusters)[:_MAX_CLUSTERS]]
            for app, m in self._miners.items()
        }
        return json.dumps({"first_seen": first_seen_list, "templates": templates_by_app}).encode("utf-8")

    def load_state(self, raw: bytes) -> None:
        """Restore first-seen timestamps and seed templates from dump_state() output."""
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        for item in data.get("first_seen") or []:
            if isinstance(item, list) and len(item) == 3:
                try:
                    self._first_seen[(str(item[0]), str(item[1]))] = datetime.fromisoformat(str(item[2]))
                except ValueError:
                    continue
        for app, tpls in (data.get("templates") or {}).items():
            if not isinstance(tpls, list):
                continue
            miner = self._miner(str(app))
            for tpl in tpls[:_MAX_CLUSTERS]:
                if isinstance(tpl, str) and tpl:
                    miner.add_log_message(tpl)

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
