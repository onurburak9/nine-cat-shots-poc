"""Live NBA tracking calls (stats.nba.com via sportsdataverse-py), with a disk cache.

Rules:
- one live call at a time (stats.nba.com throttles bursts)
- results are cached to disk; errors and empty results are never cached
- each live call gives up after LIVE_TIMEOUT seconds
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import date, datetime
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from pathlib import Path

import polars as pl
import sportsdataverse.nba.nba_stats as s

CACHE_DIR = Path(__file__).parent / "cache"
CACHE_DIR.mkdir(exist_ok=True)
LIVE_TIMEOUT = 30
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1)

# Bucket values stats.nba.com accepts (also used to label the UI).
BUCKETS = {
    "def": ["0-2 Feet - Very Tight", "2-4 Feet - Tight", "4-6 Feet - Open", "6+ Feet - Wide Open"],
    "dribble": ["0 Dribbles", "1 Dribble", "2 Dribbles", "3-6 Dribbles", "7+ Dribbles"],
    "clock": ["24-22", "22-18 Very Early", "18-15 Early", "15-7 Average", "7-4 Late", "4-0 Very Late"],
    "touch": ["Touch < 2 Seconds", "Touch 2-6 Seconds", "Touch 6+ Seconds"],
}
KEEP = ["fga_frequency", "fgm", "fga", "fg_pct", "efg_pct", "fg2_m", "fg2_a", "fg3_m", "fg3_a", "fg3_pct"]


class LiveError(Exception):
    pass


def _key(name: str, params: dict) -> Path:
    raw = json.dumps([name, params], sort_keys=True)
    return CACHE_DIR / f"{name}-{hashlib.sha1(raw.encode()).hexdigest()[:16]}.json"


OPEN_TTL = 3 * 3600  # seconds a still-growing range (current season / month) stays cached


def is_closed(params: dict) -> bool:
    """True when the requested range can't change any more (it ended before today)."""
    today = date.today()
    dt = params.get("date_to") or ""
    if dt:
        return datetime.strptime(dt, "%m/%d/%Y").date() < today
    end_year = int(params["season"][:4]) + 1  # "2025-26" -> 2026
    return today >= date(end_year, 7, 1)


def _cached(name: str, params: dict, fetch, refresh: bool = False) -> dict:
    path = _key(name, params)
    fresh = path.exists() and (is_closed(params) or time.time() - path.stat().st_mtime < OPEN_TTL)
    if fresh and not refresh:
        out = json.loads(path.read_text())
        out["cached"] = True
        return out
    with _lock:
        fut = _pool.submit(fetch)
        try:
            out = fut.result(timeout=LIVE_TIMEOUT)
        except FutTimeout:
            raise LiveError(f"stats.nba.com did not answer within {LIVE_TIMEOUT}s")
        except Exception as e:  # network, HTTP, parse
            raise LiveError(f"{type(e).__name__}: {str(e)[:200]}")
        time.sleep(0.4)  # be polite between live calls
    if not out or out.get("empty"):
        raise LiveError("stats.nba.com returned no rows for this request")
    out["fetched_at"] = time.strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(out))
    out["cached"] = False
    return out


def _rows(df: pl.DataFrame, label_col: str) -> list[dict]:
    cols = [label_col] + [c for c in KEEP if c in df.columns]
    return df.select(cols).rename({label_col: "label"}).to_dicts()


def tracking(kind: str, entity_id: str, season: str, date_from: str = "", date_to: str = "",
             refresh: bool = False) -> dict:
    """Shot dashboard splits for one player or team (season, month or one game via dates)."""
    params = dict(kind=kind, id=str(entity_id), season=season, date_from=date_from, date_to=date_to)

    def fetch():
        common = dict(season=season, date_from_nullable=date_from, date_to_nullable=date_to)
        if kind == "player":
            res = s.nba_stats_playerdashptshots(player_id=str(entity_id), team_id="0", **common)
        else:
            res = s.nba_stats_teamdashptshots(team_id=str(entity_id), **common)
        label = {"Overall": "shot_type", "GeneralShooting": "shot_type", "ShotClockShooting": "shot_clock_range",
                 "DribbleShooting": "dribble_range", "ClosestDefenderShooting": "close_def_dist_range",
                 "ClosestDefender10ftPlusShooting": "close_def_dist_range", "TouchTimeShooting": "touch_time_range"}
        tables = {k: _rows(df, label[k]) for k, df in res.items() if k in label and df.height}
        return {"tables": tables, "empty": not tables}

    return _team_overall(_cached("tracking", params, fetch, refresh))


def _team_overall(out: dict) -> dict:
    """Team dashboards have no Overall table; their GeneralShooting carries a 'Totals' row instead."""
    t = out.get("tables", {})
    g = t.get("GeneralShooting", [])
    tot = [r for r in g if r["label"] == "Totals"]
    if tot:
        t["Overall"] = [{**tot[0], "label": "Overall"}]
        t["GeneralShooting"] = [r for r in g if r["label"] != "Totals"]
    return out


def combo(kind: str, season: str, date_from: str = "", date_to: str = "", def_: str = "", dribble: str = "",
          clock: str = "", touch: str = "", refresh: bool = False) -> dict:
    """League-wide shooting for a combination of tracking filters: one row per player (or team)."""
    params = dict(kind=kind, season=season, date_from=date_from, date_to=date_to, d=def_, dr=dribble,
                  c=clock, t=touch)

    def fetch():
        common = dict(season=season, date_from_nullable=date_from, date_to_nullable=date_to,
                      close_def_dist_range_nullable=def_, dribble_range_nullable=dribble,
                      shot_clock_range_nullable=clock, touch_time_range_nullable=touch)
        if kind == "player":
            df = s.nba_stats_leaguedashplayerptshot(**common)
            idc = "player_id"
        else:
            df = s.nba_stats_leaguedashteamptshot(**common)
            idc = "team_id"
        if isinstance(df, dict):
            df = next(iter(df.values()))
        if df.height == 0:
            return {"empty": True}
        rows = {str(r[idc]): {k: r.get(k) for k in ["fgm", "fga", "fg_pct", "efg_pct", "fg3_m", "fg3_a"]}
                for r in df.to_dicts()}
        fga = int(df["fga"].sum()); fgm = int(df["fgm"].sum()); fg3m = int(df["fg3_m"].sum())
        league = {"fga": fga, "fgm": fgm, "fg_pct": fgm / fga if fga else None,
                  "efg_pct": (fgm + 0.5 * fg3m) / fga if fga else None, "n": df.height}
        return {"rows": rows, "league": league}

    return _cached("combo", params, fetch, refresh)
