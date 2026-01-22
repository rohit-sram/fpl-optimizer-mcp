#!/usr/bin/env python3
from __future__ import annotations

import sys, os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, List
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Default storage locations (can be overridden in Claude MCP server env)
for _k, _rel in (("FPL_CACHE_DIR", "cache"), ("FPL_OUTPUT_DIR", "output"), ("FPL_MODEL_DIR", "models")):
    if not os.getenv(_k):
        os.environ[_k] = str(PROJECT_ROOT / _rel)

import fpl_optimizer_v3 as fpl
from fpl_player_team import FPLTeamClient


from fastmcp import FastMCP  

BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
FIXTURES_URL = "https://fantasy.premierleague.com/api/fixtures/"


@dataclass
class FPLCache:
    cache_dir: Path = Path(".cache_fpl")
    ttl_bootstrap_s: int = 10 * 60
    ttl_fixtures_s: int = 30 * 60

    bootstrap: Dict[str, Any] = field(default_factory=dict)
    fixtures_df: Optional[pd.DataFrame] = None
    team_strength: Optional[Dict[int, Dict[str, float]]] = None

    bootstrap_fetched_at: float = 0.0
    fixtures_fetched_at: float = 0.0

    # lazily built
    feature_engineer: Any = None
    predictor: Any = None
    
    pred_cache: Dict[int, pd.DataFrame] = field(default_factory=dict)
    pred_fetched_at: Dict[int, float] = field(default_factory=dict)
    ttl_pred_s: int = 30 * 60  # 30 minutes


    def _is_fresh(self, fetched_at: float, ttl_s: int) -> bool:
        return fetched_at > 0 and (time.time() - fetched_at) < ttl_s

    def refresh_bootstrap(self, force: bool = False) -> Dict[str, Any]:
        if (not force) and self._is_fresh(self.bootstrap_fetched_at, self.ttl_bootstrap_s):
            return self.bootstrap

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        data = fpl.http_get_json(BOOTSTRAP_URL)
        if not data:
            # keep last-good if exists
            return self.bootstrap

        self.bootstrap = data
        self.bootstrap_fetched_at = time.time()
        self.team_strength = fpl.calculate_team_strength(self.bootstrap)
        # invalidate dependent objects
        self.feature_engineer = None
        return self.bootstrap

    def refresh_fixtures(self, force: bool = False) -> pd.DataFrame:
        if (not force) and self._is_fresh(self.fixtures_fetched_at, self.ttl_fixtures_s) and self.fixtures_df is not None:
            return self.fixtures_df

        # Call load_all_fixtures() - hits the fixtures endpoint (internally)
        fx = fpl.load_all_fixtures()
        if fx is None or fx.empty:
            return self.fixtures_df if self.fixtures_df is not None else pd.DataFrame()

        self.fixtures_df = fx
        self.fixtures_fetched_at = time.time()
        # invalidate dependent objects
        self.feature_engineer = None
        return self.fixtures_df

    def get_feature_engineer(self) -> Any:
        if self.feature_engineer is not None:
            return self.feature_engineer

        if not self.bootstrap:
            self.refresh_bootstrap(force=False)
        if self.fixtures_df is None:
            self.refresh_fixtures(force=False)
        if self.team_strength is None and self.bootstrap:
            self.team_strength = fpl.calculate_team_strength(self.bootstrap)

        self.feature_engineer = fpl.AdvancedFeatureEngineer(
            bootstrap=self.bootstrap,
            fixtures=self.fixtures_df if self.fixtures_df is not None else pd.DataFrame(),
            team_strength=self.team_strength if self.team_strength is not None else {},
        )
        return self.feature_engineer

    def get_predictor(self, horizon: int = 6) -> Any:
        # Predictor is cheap to construct; keep one and reuse.
        if self.predictor is None or getattr(self.predictor, "horizon", None) != horizon:
            self.predictor = fpl.EnsemblePredictor(horizon=horizon)
        return self.predictor


mcp = FastMCP("FPL Optimizer MCP")
state = FPLCache()
team_client = FPLTeamClient()
ACTIVE_ENTRY_ID: Optional[int] = None

# Helper function - to get predictions of player(s)
def _get_predictions_df(horizon: int, force: bool = False) -> pd.DataFrame:
    horizon = int(horizon)

    if not state.bootstrap:
        state.refresh_bootstrap(force=False)
    if state.team_strength is None:
        state.team_strength = fpl.calculate_team_strength(state.bootstrap)

    if (not force) and horizon in state.pred_cache:
        t = state.pred_fetched_at.get(horizon, 0.0)
        if t and (time.time() - t) < state.ttl_pred_s:
            return state.pred_cache[horizon]

    players_df = fpl.prepare_players_enhanced(state.bootstrap, state.team_strength)
    fe = state.get_feature_engineer()
    pred_df = fpl.run_ml_prediction(players_df, fe, horizon=horizon, allow_train=False)

    if pred_df is None:
        pred_df = pd.DataFrame()

    state.pred_cache[horizon] = pred_df
    state.pred_fetched_at[horizon] = time.time()
    return pred_df


@mcp.tool
def refresh_fpl_data(force: bool = False) -> Dict[str, Any]:
    """
    Refresh core FPL dynamic data (bootstrap + fixtures). Use force=True to bypass TTL.
    Returns a small status payload (timestamps + record counts).
    """
    boot = state.refresh_bootstrap(force=force)
    fx = state.refresh_fixtures(force=force)

    return {
        "bootstrap_ok": bool(boot),
        "fixtures_rows": int(0 if fx is None else len(fx)),
        "bootstrap_fetched_at_epoch": state.bootstrap_fetched_at,
        "fixtures_fetched_at_epoch": state.fixtures_fetched_at,
        "force": force,
    }


## CHECK LATER - FOR SURELY ##
@mcp.tool
def team_set_entry(entry_id: int) -> Dict[str, Any]:
    """
    Set the active FPL entry_id of a FPL Manager for team-based tools.
    """
    global ACTIVE_ENTRY_ID
    ACTIVE_ENTRY_ID = int(entry_id)
    return {"ok": True, "active_entry_id": ACTIVE_ENTRY_ID}

@mcp.tool
def team_get_snapshot(gw: Optional[int] = None) -> Dict[str, Any]:
    """
    Fetch a compact snapshot of the user's team by entry_id.
    No login, no credentials. Returns only what the optimizer needs.
    """
    if ACTIVE_ENTRY_ID is None:
        return {"ok": False, "error": "No active entry_id. Call team_set_entry(entry_id) first."}

    try:
        snap = team_client.snapshot(ACTIVE_ENTRY_ID, gw=gw)
        return {
            "ok": True,
            "entry_id": snap.entry_id,
            "gw": snap.gw,
            "bank": snap.bank,
            "team_value": snap.team_value,
            "picks": snap.picks,  # List[int] length 15
        }
    except Exception as e:
        return {"ok": False, "error": f"Failed to fetch team snapshot: {e}"}

@mcp.tool
def optimize_squad(
    horizon: int = 6,
    risk_factor: float = 0.3,
    max_transfers: int = 1,
    allow_train: bool = False,
    top_n_return: int = 15,
) -> Dict[str, Any]:
    """
    Optimize a squad specific to the user's current team using ENTRY_ID & max_transfers.
    Returns a token-efficient response: transfer suggestions + compact squad preview.
    """
    if ACTIVE_ENTRY_ID is None:
        return {"ok": False, "error": "No active entry_id. Call team_set_entry(entry_id) first."}

    # Snapshot
    snap_resp = team_get_snapshot(gw=None)
    if not snap_resp.get("ok"):
        return snap_resp

    existing_squad = snap_resp["picks"]  # 15 player_ids

    # Ensure core data present
    if not state.bootstrap:
        state.refresh_bootstrap(force=False)
    if state.team_strength is None:
        state.team_strength = fpl.calculate_team_strength(state.bootstrap)

    # Build players and predictions
    players_df = fpl.prepare_players_enhanced(state.bootstrap, state.team_strength)
    fe = state.get_feature_engineer()

    # If your v3 patch adds allow_train, use it; otherwise fall back.
    try:
        pred_df = fpl.run_ml_prediction(players_df, fe, horizon=horizon, allow_train=allow_train)
    except TypeError:
        pred_df = fpl.run_ml_prediction(players_df, fe, horizon=horizon)

    # Budget approximation: team_value + bank (both in millions)
    budget = float(snap_resp["team_value"]) + float(snap_resp["bank"])

    # 4) Optimize with transfer constraint
    opt = fpl.RiskAwareOptimizer(risk_factor=risk_factor)
    solution = opt.solve_optimal_squad(
        players=pred_df,
        budget=budget,
        existing_squad=existing_squad,
        max_transfers=int(max_transfers),
    )

    # 5) Compute transfer in/out lists
    picked = set(solution.get("picked", []))
    current = set(existing_squad)
    transfers_out = sorted(list(current - picked))
    transfers_in = sorted(list(picked - current))

    # 6) Format output (compact to control tokens)
    try:
        squad_df, summary = fpl.format_output_enhanced(pred_df, solution, horizon=horizon)

        keep_cols = [c for c in ["player_id", "display_name", "pos", "team_short", "cost_m", "proj_horizon", "proj_per_match"] if c in squad_df.columns]
        compact_squad = squad_df[keep_cols].head(int(top_n_return)).to_dict(orient="records")

        return {
            "ok": True,
            "entry_id": snap_resp["entry_id"],
            "gw": snap_resp["gw"],
            "budget": budget,
            "max_transfers": int(max_transfers),
            "transfers_out": transfers_out[: int(max_transfers)],
            "transfers_in": transfers_in[: int(max_transfers)],
            "summary": summary,
            "squad_preview": compact_squad,
        }
    except Exception as e:
        # Still return something useful
        return {
            "ok": True,
            "entry_id": snap_resp["entry_id"],
            "gw": snap_resp["gw"],
            "budget": budget,
            "max_transfers": int(max_transfers),
            "transfers_out": transfers_out[: int(max_transfers)],
            "transfers_in": transfers_in[: int(max_transfers)],
            "format_error": str(e),
            "raw_solution": solution,
        }

@mcp.tool
def prepare_players() -> Dict[str, Any]:
    """
    Builds the enhanced players dataframe (feature engineering inputs only; no ML prediction yet).
    """
    if not state.bootstrap:
        state.refresh_bootstrap(force=False)
    if state.fixtures_df is None:
        state.refresh_fixtures(force=False)
    if state.team_strength is None:
        state.team_strength = fpl.calculate_team_strength(state.bootstrap)

    players_df = fpl.prepare_players_enhanced(state.bootstrap, state.team_strength)
    return {
        "rows": int(len(players_df)),
        "cols": list(players_df.columns),
        "preview": players_df.head(20).to_dict(orient="records"),
    }


@mcp.tool
def predict_points(horizon: int = 6) -> Dict[str, Any]:
    """
    Runs ML prediction pipeline using your existing run_ml_prediction().
    Returns a compact shortlist: top predicted players by position.
    """
    if not state.bootstrap:
        state.refresh_bootstrap(force=False)
    if state.team_strength is None:
        state.team_strength = fpl.calculate_team_strength(state.bootstrap)

    players_df = fpl.prepare_players_enhanced(state.bootstrap, state.team_strength)
    fe = state.get_feature_engineer()

    pred_df = fpl.run_ml_prediction(players_df, fe, horizon=horizon, allow_train=False)

    # Return compact output for the LLM: top 10 per position if available
    out: Dict[str, Any] = {"horizon": horizon}
    if "position" in pred_df.columns:
        for pos in sorted(pred_df["position"].dropna().unique().tolist()):
            top = (
                pred_df[pred_df["position"] == pos]
                .sort_values(by=[c for c in ["predicted_points", "expected_points"] if c in pred_df.columns], ascending=False)
                .head(10)
            )
            out[str(pos)] = top.to_dict(orient="records")
    else:
        out["top"] = pred_df.sort_values(by=pred_df.columns[-1], ascending=False).head(20).to_dict(orient="records")

    return out

@mcp.tool
def captaincy_picks(limit: int = 4) -> Dict[str, Any]:
    """
    Top captain candidates for the next gameweek.
    Uses horizon=1 projection and returns top N overall.
    """
    horizon = 1
    pred_df = _get_predictions_df(horizon=horizon, force=False)
    if pred_df is None or pred_df.empty:
        return {"ok": False, "error": "Prediction dataframe unavailable/empty"}

    df = pred_df.copy()

    # Determine projection column
    proj_col = None
    for c in ["proj_horizon", "predicted_points", "expected_points"]:
        if c in df.columns:
            proj_col = c
            break
    if proj_col is None and "proj_per_match" in df.columns:
        df["proj_horizon_tmp"] = pd.to_numeric(df["proj_per_match"], errors="coerce").fillna(0.0)
        proj_col = "proj_horizon_tmp"

    if proj_col is None:
        return {"ok": False, "error": "No projection column found in predictions output"}

    # Prefer available players
    if "status" in df.columns:
        df = df[df["status"].astype(str).isin(["a"])].copy()

    df[proj_col] = pd.to_numeric(df[proj_col], errors="coerce").fillna(0.0)
    df = df.sort_values(by=proj_col, ascending=False)

    out_cols_pref = [
        "player_id", "display_name", "team_name", "position", "cost_m",
        "selected_by_percent", proj_col, "proj_std", "form", "points_per_game"
    ]
    out_cols = [c for c in out_cols_pref if c in df.columns]

    limit = max(1, min(int(limit), 10))
    rows = df.head(limit)[out_cols].to_dict(orient="records")

    return {
        "ok": True,
        "gameweek_mode": "immediate",
        "horizon": 1,
        "projection_column": proj_col,
        "captaincy_candidates": rows,
    }

# Compare 2 players

# Differential picks for (horizon) gameweeks


## DEFUNCT - MCP tool(s)
# @mcp.tool
def team_optimize(
    horizon: int = 6,
    risk_factor: float = 0.3,
    budget: float = 100.0,
    max_from_team: int = 3,
) -> Dict[str, Any]:
    """
    Produces an optimized squad using RiskAwareOptimizer on predicted players.
    """
    if not state.bootstrap:
        state.refresh_bootstrap(force=False)
    if state.team_strength is None:
        state.team_strength = fpl.calculate_team_strength(state.bootstrap)

    players_df = fpl.prepare_players_enhanced(state.bootstrap, state.team_strength)
    fe = state.get_feature_engineer()
    pred_df = fpl.run_ml_prediction(players_df, fe, horizon=horizon, allow_train=False)

    opt = fpl.RiskAwareOptimizer(risk_factor=risk_factor)
    solution = opt.solve_optimal_squad(
        players=pred_df,
        budget=budget,
        max_from_team=max_from_team,
        locked_ids=None,
        max_transfers=20,
    )

    # Format if your formatter matches solution schema
    try:
        squad_df, summary = fpl.format_output_enhanced(pred_df, solution, horizon=horizon)
        return {
            "summary": summary,
            "squad": squad_df.to_dict(orient="records"),
            "raw_solution_keys": list(solution.keys()),
        }
    except Exception as e:
        # Still return something tangible
        return {"raw_solution": solution, "format_error": str(e)}


def main() -> None:
    # stdio transport is the most common local dev flow
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
