from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional
import requests

FPL_BASE = "https://fantasy.premierleague.com/api"


@dataclass
class TeamSnapshot:
    entry_id: int
    gw: int
    bank: float
    team_value: float
    picks: List[int]  # 15 player_ids


class FPLTeamClient:
    """
    Phase 1: Read-only team fetch by entry_id.
    No username/password. No tokens/cookies stored.
    """

    def __init__(self, timeout_s: int = 20):
        self.timeout_s = timeout_s
        self.s = requests.Session()

    def _get(self, path: str) -> Dict[str, Any]:
        r = self.s.get(f"{FPL_BASE}{path}", timeout=self.timeout_s)
        r.raise_for_status()
        return r.json()

    def current_gw(self) -> int:
        data = self._get("/bootstrap-static/")
        events = data.get("events", [])
        for ev in events:
            if ev.get("is_current"):
                return int(ev["id"])
        for ev in events:
            if ev.get("is_next"):
                return int(ev["id"])
        return int(events[0]["id"]) if events else 1

    def snapshot(self, entry_id: int, gw: Optional[int] = None) -> TeamSnapshot:
        gw = int(gw or self.current_gw())
        data = self._get(f"/entry/{int(entry_id)}/event/{gw}/picks/")

        picks = [int(p["element"]) for p in (data.get("picks") or [])]
        entry_history = data.get("entry_history") or {}

        bank = float(entry_history.get("bank", 0)) / 10.0
        team_value = float(entry_history.get("value", 0)) / 10.0

        if len(picks) != 15:
            raise ValueError(f"Expected 15 picks, got {len(picks)}")

        return TeamSnapshot(entry_id=int(entry_id), gw=gw, bank=bank, team_value=team_value, picks=picks)
