"""Build static shot data for the Shots POC.

Writes web/data/index.json plus one columnar file per team-season
(web/data/shots_<season>_<TRI>.json), same spirit as Nine Cat Lab's data/*.json.

Usage:  .venv/bin/python build_data.py [--no-prewarm]
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

import polars as pl
import sportsdataverse.nba as nba
import sportsdataverse.nba.nba_stats as s

import nba_live

OUT = Path(__file__).parent / "web" / "data"
OUT.mkdir(parents=True, exist_ok=True)

# start year -> label. load_nba_stats_shots wants the START year; live endpoints want "YYYY-YY".
SEASONS = {2026: "2026-27", 2025: "2025-26"}

ZONES = ["Restricted Area", "In The Paint (Non-RA)", "Mid-Range", "Corner 3", "Above the Break 3", "Backcourt"]
RANGES = ["Less Than 8 ft.", "8-16 ft.", "16-24 ft.", "24+ ft.", "Back Court Shot"]
FAMILIES = ["Dunk", "Tip / Putback", "Layup", "Hook", "Floater", "Step Back", "Pull-up", "Fadeaway / Turnaround",
            "Jump Shot"]

# Hot-zone grid: pointy-top hexagons in court units (tenths of a foot). 25 = 2.5 ft from centre to corner,
# so a hex is about 4.3 ft wide: big enough that most of one player's attempts land in hexes with 5+ shots
# two months into a season. web/index.html has the same hexOf(); keep the two in step.
HEX_R = 25
SQ3 = math.sqrt(3)


def hex_of(x: float, y: float, r: float = HEX_R) -> tuple[int, int]:
    """Axial (q, r) of the hexagon holding court point (x, y), by cube rounding."""
    fq = (SQ3 / 3 * x - y / 3) / r
    fr = (2 / 3 * y) / r
    fs = -fq - fr
    q, rr, s_ = round(fq), round(fr), round(fs)
    dq, dr, ds = abs(q - fq), abs(rr - fr), abs(s_ - fs)
    if dq > dr and dq > ds:
        q = -rr - s_
    elif dr > ds:
        rr = -q - s_
    return int(q), int(rr)


DEMO_PLAYERS = {"1629029": "LAL", "1641705": "SAS", "203999": "DEN", "1628983": "OKC"}  # Doncic, Wemby, Jokic, SGA


def family(sub: str) -> int:
    t = (sub or "").lower()
    for i, keys in enumerate([("dunk",), ("tip", "putback"), ("layup",), ("hook",), ("floating",),
                              ("step back",), ("pullup", "pull-up"), ("fadeaway", "turnaround")]):
        if any(k in t for k in keys):
            return i
    return len(FAMILIES) - 1


def zone(x: int, y: int, value: int) -> int:
    """NBA SHOT_ZONE_BASIC from legacy coords (tenths of feet, hoop at 0,0)."""
    if y > 422:
        return 5
    if value == 3:
        return 3 if y <= 92 else 4
    if math.hypot(x, y) <= 40:
        return 0
    if abs(x) <= 80 and y <= 142:
        return 1
    return 2


def shot_range(d: int, y: int, value: int) -> int:
    """NBA SHOT_ZONE_RANGE. NBA files every 3PA under 24+ ft, even 22 ft corner threes."""
    if y > 422:
        return 4
    if value == 3:
        return 3
    return 0 if d < 8 else 1 if d < 16 else 2 if d < 24 else 3


def clock_secs(c: str) -> int:
    # "PT11M32.00S"
    m = c[2:].split("M")
    return int(m[0]) * 60 + int(float(m[1].rstrip("S")))


def build_season(start: int, label: str) -> dict:
    print(f"\n== {label}")
    sh = nba.load_nba_stats_shots(seasons=[start]).filter(pl.col("season_type_id") == "2")
    print("  regular-season shots:", sh.height)

    # Game dates + opponents (one live call). game_id stays a zero-padded string on both sides.
    gl = s.nba_stats_leaguegamelog(season=label, player_or_team_abbreviation="T")
    gl = next(iter(gl.values())) if isinstance(gl, dict) else gl
    gl = gl.with_columns(pl.col("game_id").cast(pl.Utf8).str.zfill(10))
    games = {}
    for r in gl.iter_rows(named=True):
        g = games.setdefault(r["game_id"], {"id": r["game_id"], "date": str(r["game_date"])[:10]})
        if " vs. " in r["matchup"]:
            g["home"], g["away"] = r["matchup"].split(" vs. ")
            g["hs"] = r["pts"]  # final score, home
        else:
            g["as"] = r["pts"]  # final score, away
    missing = set(sh["game_id"].unique()) - set(games)
    print(f"  games in log: {len(games)} | shot games missing from log: {len(missing)}")
    sh = sh.filter(pl.col("game_id").is_in(list(games)))
    game_list = sorted(games.values(), key=lambda g: (g["date"], g["id"]))
    gidx = {g["id"]: i for i, g in enumerate(game_list)}

    # Full player names (release file has last names only): one live call.
    names = {}
    try:
        lp = s.nba_stats_leaguedashplayerptshot(season=label)
        lp = next(iter(lp.values())) if isinstance(lp, dict) else lp
        names = {int(r["player_id"]): r["player_name"] for r in lp.iter_rows(named=True)}
    except Exception as e:  # fall back to last names
        print("  name lookup failed, using last names:", e)

    sh = sh.with_columns(
        pl.struct(["x_legacy", "y_legacy", "shot_value"]).map_elements(
            lambda r: zone(r["x_legacy"], r["y_legacy"], r["shot_value"]), return_dtype=pl.Int8).alias("z"),
        pl.struct(["shot_distance", "y_legacy", "shot_value"]).map_elements(
            lambda r: shot_range(r["shot_distance"], r["y_legacy"], r["shot_value"]), return_dtype=pl.Int8).alias("r"),
        pl.col("sub_type").map_elements(family, return_dtype=pl.Int8).alias("f"),
        pl.col("clock").map_elements(clock_secs, return_dtype=pl.Int16).alias("t"),
        (pl.col("shot_result") == "Made").cast(pl.Int8).alias("m"),
        pl.col("game_id").replace_strict(gidx, return_dtype=pl.Int32).alias("g"),
    )

    # League baselines by zone and range (for "vs league" columns).
    def agg(col, n):
        a = sh.group_by(col).agg(pl.len().alias("fga"), pl.col("m").sum().alias("fgm")).sort(col)
        out = [[0, 0] for _ in range(n)]
        for r in a.iter_rows(named=True):
            out[r[col]] = [r["fga"], r["fgm"]]
        return out

    # League FGA/FGM per hexagon, front court only. Plain counts from the shot feed, no smoothing.
    cells: dict[tuple[int, int], list[int]] = {}
    for x, y, m in sh.filter(pl.col("y_legacy") <= 422).select("x_legacy", "y_legacy", "m").iter_rows():
        c = cells.setdefault(hex_of(x, y), [0, 0])
        c[0] += 1
        c[1] += m
    hexes = {"r": HEX_R, "cells": [[q, r, n, k] for (q, r), (n, k) in sorted(cells.items())]}

    league = {"zone": agg("z", len(ZONES)), "range": agg("r", len(RANGES)), "family": agg("f", len(FAMILIES)),
              "all": [sh.height, int(sh["m"].sum())],
              "fg3": [int((sh["shot_value"] == 3).sum()), int(sh.filter(pl.col("shot_value") == 3)["m"].sum())],
              "hex": hexes}

    # Game flow: the official score after every made field goal, both teams (NBA play-by-play values).
    # Free throws have no row in the shot feed, so they show up in the score at the next basket.
    mk = sh.filter((pl.col("m") == 1) & (pl.col("score_home") != "")).with_columns(
        pl.when(pl.col("period") <= 4)
        .then((pl.col("period") - 1) * 720 + 720 - pl.col("t").cast(pl.Int32))
        .otherwise(2880 + (pl.col("period") - 5) * 300 + 300 - pl.col("t").cast(pl.Int32)).alias("e"),
        pl.col("score_home").cast(pl.Int32).alias("h"), pl.col("score_away").cast(pl.Int32).alias("a"),
    ).sort(["g", "e", "h", "a"])
    flows = {g[0]: [v for row in part.select("e", "h", "a").iter_rows() for v in row]
             for g, part in mk.group_by("g", maintain_order=True)}

    teams, players = [], {}
    for tri, part in sh.sort(["g", "period", "t"], descending=[False, False, True]).group_by("team_tricode"):
        tri = tri[0]
        team_id = int(part["team_id"][0])
        pids = part.group_by("person_id").len().sort("len", descending=True)["person_id"].to_list()
        pidx = {p: i for i, p in enumerate(pids)}
        cols = {
            "p": [pidx[p] for p in part["person_id"]], "g": part["g"].to_list(), "q": part["period"].to_list(),
            "t": part["t"].to_list(), "x": part["x_legacy"].to_list(), "y": part["y_legacy"].to_list(),
            "d": part["shot_distance"].to_list(), "v": part["shot_value"].to_list(), "m": part["m"].to_list(),
            "f": part["f"].to_list(), "z": part["z"].to_list(), "r": part["r"].to_list(),
        }
        sub = part["sub_type"].to_list()
        subs = sorted(set(sub))
        cols["s"] = [subs.index(v) for v in sub]
        cols["tx"] = part["description"].to_list()  # official NBA play text, e.g. "... (14 PTS) (Reaves 3 AST)"
        my_games = {i for i, g in enumerate(game_list) if tri in (g.get("home"), g.get("away"))}
        doc = {"season": label, "team": tri, "team_id": team_id, "subtypes": subs,
               "players": [{"id": p, "name": names.get(p) or part.filter(pl.col("person_id") == p)["player_name"][0]}
                           for p in pids], "n": part.height, "cols": cols,
               "flows": {str(g): flows.get(g, []) for g in sorted(my_games)}}
        (OUT / f"shots_{label}_{tri}.json").write_text(json.dumps(doc, separators=(",", ":")))
        teams.append({"tri": tri, "id": team_id, "n": part.height})
        for p in pids:
            players.setdefault(p, {"id": p, "name": doc["players"][pidx[p]]["name"], "teams": []})["teams"].append(tri)
    teams.sort(key=lambda t: t["tri"])
    print(f"  wrote {len(teams)} team files")
    return {"label": label, "start": start, "games": game_list, "teams": teams,
            "players": sorted(players.values(), key=lambda p: p["name"]), "league": league,
            "through": game_list[-1]["date"] if game_list else None}


def months_of(season: dict) -> list[dict]:
    seen = []
    for g in season["games"]:
        ym = g["date"][:7]
        if not seen or seen[-1]["ym"] != ym:
            seen.append({"ym": ym, "label": datetime.strptime(ym, "%Y-%m").strftime("%b %Y")})
    return seen


def prewarm(index: dict) -> None:
    """Fill the tracking cache for a few demo players/teams so the demo survives a slow stats.nba.com."""
    print("\n== prewarming tracking cache")
    team_ids = {t["tri"]: t["id"] for t in index["seasons"][0]["teams"]}
    for season in index["seasons"]:
        for pid, tri in DEMO_PLAYERS.items():
            for kind, eid in (("player", pid), ("team", team_ids[tri])):
                # still-growing ranges are re-fetched so they match today's shot files
                closed = nba_live.is_closed({"season": season["label"], "date_to": ""})
                try:
                    r = nba_live.tracking(kind, eid, season["label"], refresh=not closed)
                    print(f"  {season['label']} {kind} {eid}: ok{' (cached)' if r['cached'] else ''}")
                except nba_live.LiveError as e:
                    print(f"  {season['label']} {kind} {eid}: FAILED {e}")
    # One game: Doncic opening night (validation target: 18 FGA).
    try:
        r = nba_live.tracking("player", "1629029", "2026-27", "10/21/2026", "10/21/2026")
        print("  Doncic 10/21/2026 overall FGA:", r["tables"]["Overall"][0]["fga"])
    except nba_live.LiveError as e:
        print("  Doncic 10/21 FAILED", e)


def main():
    seasons = [build_season(start, label) for start, label in SEASONS.items()]
    for sz in seasons:
        sz["months"] = months_of(sz)
    index = {"built": date.today().isoformat(), "zones": ZONES, "ranges": RANGES, "families": FAMILIES,
             "buckets": nba_live.BUCKETS, "seasons": seasons}
    (OUT / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    print("\nwrote index.json")
    if "--no-prewarm" not in sys.argv:
        prewarm(index)


if __name__ == "__main__":
    main()
