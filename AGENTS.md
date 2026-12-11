# AGENTS.md

Proof of concept for a Shots tab on nine-cat-lab.com, a Yahoo 9-category fantasy basketball site. Run steps and a feature tour are in `README.md`. This file covers what the code alone doesn't tell you.

## How data reaches the page

There are two paths. Each part of the page uses exactly one of them.

```
STATIC  sportsdataverse-data release (nba_stats_shots/shots_<END_YEAR>.parquet, refreshed daily)
          + stats.nba.com leaguegamelog (dates, opponents, finals) + leaguedashplayerptshot (full names)
        → build_data.py → web/data/index.json + web/data/shots_<season>_<TRI>.json
        → web/index.html, which filters everything in the browser
        Feeds the court, filters, zone/type tables, tooltips and game flow.

LIVE    web/index.html → server.py /api/tracking, /api/combo → nba_live.py → stats.nba.com
        Feeds the Tracking splits and Combine panels.
```

- `server.py` is there because stats.nba.com only answers requests carrying `Referer: https://www.nba.com/`, and a browser can't set that header. Python sets it, so the server works as a small proxy.
- `nba_live.py` sends one call at a time with a 0.4 s gap and gives up after 30 s. It caches results in `cache/`:
  - a date range that has ended is cached forever;
  - an open range is cached for 3 hours;
  - errors and empty results are never cached.
- `web/data/` and `cache/` are gitignored, so a fresh clone runs `build_data.py` before anything renders.

## Data contract (`web/data/`)

**`shots_<season>_<TRI>.json`** is columnar. `cols.<key>[i]` is one field-goal attempt.

| key | meaning |
|---|---|
| `p` | index into `players` (`[{id, name}]`, NBA `person_id`, sorted by FGA) |
| `g` | index into `index.json` → `seasons[k].games` |
| `q`, `t` | period; seconds left in the period |
| `x`, `y` | NBA LOC_X/LOC_Y, in tenths of a foot, hoop at (0,0), baseline y = -47.5 |
| `d`, `v`, `m` | distance in ft; 2 or 3; 1 = made |
| `z`, `r`, `f` | index into `index.json` `zones` / `ranges` / `families` |
| `s` | index into the file's `subtypes` (the NBA's raw shot sub-type) |
| `tx` | official NBA play text, e.g. `Doncic 2' Running Layup (14 PTS) (Reaves 3 AST)` |

- `flows` maps a game index (as a string) to flat triples `[e, h, a, e, h, a, …]`:
  - `e` is elapsed game seconds (OT periods are 300 s);
  - `h` and `a` are the official home and away scores after each made FG by either team.
- `index.json` → `seasons[]` holds `{label, start, games[{id, date, home, away, hs, as}], teams, players, league, through, months}`. `hs`/`as` are final scores.
- `index.json` → `seasons[k].league.hex` is `{r, cells: [[q, r, fga, fgm], …]}`: league attempts per hexagon of the hot-zone grid, front court only (y ≤ 422). `r` is the hex radius in court units (25 = 2.5 ft). Cells use pointy-top axial coordinates; `hex_of()` in `build_data.py` and `hexOf()` in `web/index.html` must stay identical (checked equal on every 2025-26 and 2026-27 shot).
- To add a per-shot field, add the column to `cols` in `build_data.py`, then read `c.<key>[i]` in `web/index.html`.

**`/api/tracking` response:** `{ok, cached, fetched_at, tables: {Overall, GeneralShooting, ShotClockShooting, DribbleShooting, ClosestDefenderShooting, ClosestDefender10ftPlusShooting, TouchTimeShooting}}`. Each table is `[{label, fga, fgm, fg_pct, efg_pct, fg3_m, fg3_a, …}]`. Failures return 502 `{ok: false, error}`.

## Map of `web/index.html`

Everything is in one file: vanilla JS and an SVG court.
- All UI state lives in `S`.
- `pass(i, skip)` is the single filter predicate, shared by the court and the tables.
- `renderCourt` draws the dots, or calls `renderHexes` in Hot zones mode (`S.mode`), then calls `renderFlow` (Game view only).
- Hot zones ignore the made/missed filter, since FG% is what the colour shows. The other court filters apply to the player's side only; the league side is every shot from that hex.
- `onTip` and `highlight` handle the shared tooltip and the court ↔ timeline highlight.
- `loadTracking` and `runCombo` are the only calls to the server.
- Hash deep-link parsing is at the bottom of the file.

The CSS tokens and classes (`--bg`, `--accent`, `.rail`, `.seg`, `.tablebox`, …) are copied from nine-cat-lab.com, so the markup ports to that site.

## Rules for this POC

- **Use only what the NBA publishes.** The user set this rule for the POC.
  - The NBA publishes closest defender, dribbles, shot clock and touch time only as totals for a player, team or date range. Keep them as totals in the right-hand panel, next to the court.
  - The court shows only per-shot fields from the shot feed.
  - The site owner may choose differently later. Confirm with them before adding anything inferred or estimated.
- **Season year arguments.** They differ by loader:
  - `load_nba_stats_shots` takes the **start** year (2026 = 2026-27);
  - ESPN loaders (`load_nba_pbp`, `load_nba_shots`) take the **end** year;
  - stats.nba.com endpoints take `"2026-27"`.
- **`game_id` is a zero-padded 10-character string** everywhere. `leaguegamelog` returns it as an int, so it gets `zfill(10)`.
- **Regular season only:** `season_type_id == "2"`.
- **Zone and range come from coordinates** (`zone()` and `shot_range()` in `build_data.py`). They match NBA's labels, including NBA filing every 3PA under "24+ ft.".
- **One game of tracking means DateFrom = DateTo** (`MM/DD/YYYY`). The endpoints have no GameID parameter.
- **Team tracking Overall comes from the "Totals" row** of GeneralShooting (`_team_overall`). Team dashboards have no Overall table.
- **Return types.** `leaguedash{player,team}ptshot` returns one DataFrame. `{player,team}dashptshots` returns a dict of tables. Three-point columns are named `fg3_m` / `fg3_a`.

## Checked dead ends (as of 2026-12-09)

- **Shot video.**
  - `videodetailsasset` and `videoevents` still return play lists, but every play has an empty URL and the same placeholder uuid `4549dfbf-…`.
  - The video CDN returns one 15-second "VIDEO NOT AVAILABLE" clip for any path.
  - Checked on all of Doncic's 2026-27 games plus sample games back to 2016-17.
  - Re-check `videodetailsasset` before building on video.
- **hoopR's stats.nba.com calls** time out on **macOS**: R's libcurl uses LibreSSL, and the block appears to be at the TLS level. Python `requests` and `curl_cffi` get through. hoopR reads the release parquet fine. Linux and CI are untested.
- **sdv-py `nba_stats_shotchartdetail`** returns 0 rows season-wide and only works per game. Use the release parquet instead.

## Verify a change

There is no test suite. These values come from closed date ranges, so they never change:

- **Doncic (`1629029`), 10/21/2026:** 18 FGA on the court, and 18 in tracking Overall (7-18, eFG .528).
  - Check: `curl 'http://127.0.0.1:8765/api/tracking?kind=player&id=1629029&season=2026-27&from=10/21/2026&to=10/21/2026'`
- **Doncic, November 2026:** 366 FGA on the court and in tracking.
- **LAL vs MIA, Nov 2 2026, Game view:** the game-flow line ends at the official final, LAL 138–117.
- **Player view, Oct 21 game or November:** the check line under the tracking panel reads "✓ Totals match". On season view it can disagree for a few hours, because the shot file refreshes daily and the tracking cache refreshes every 3 hours.

Season totals grow every day, so compare court and tracking against each other rather than against a fixed number. Team totals can differ by about 2 FGA (LAL 2026-27: 1,954 court vs 1,952 tracking).

## Porting to nine-cat-lab.com

- **Today, the site** is static HTML, vanilla JS and columnar `data/*.json` on Cloudflare, built by an R/hoopR pipeline from ESPN data.
- **The static path ports directly.** Either ship the JSON from `build_data.py`, or rebuild it in R: `hoopR::load_nba_stats_shots` reads the same parquet.
- **The data is large:** about 23 MB for two seasons. A full team-season file is about 670 KB; the 2026-27 files are about 190 KB so far. The page loads one team at a time.
- **Player IDs differ.** The site keys players by ESPN `athlete_id`; this POC uses NBA `person_id`. A crosswalk is needed before linking the two.
- **The live panels need one of these:**
  - a proxy that sets the nba.com Referer, for example a Cloudflare Worker (untested);
  - tracking splits precomputed into JSON by the build. This fits the static site best.
- **Check stats.nba.com access from wherever the code will run.**
  - Every stats.nba.com call here was verified only from Python on one home Mac. That covers the build's `leaguegamelog` and name lookups, the live panels, and any precompute.
  - stats.nba.com is widely reported to block cloud and CI IPs.
  - From R, these calls go through hoopR, which timed out on macOS (see above).
  - Run one call from the target machine before choosing a design.
