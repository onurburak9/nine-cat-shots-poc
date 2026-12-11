# Nine Cat Lab · Shots tab (POC)

A local proof of concept for a shot-chart tab on [nine-cat-lab.com](https://nine-cat-lab.com). It covers every NBA field-goal attempt on a court, for a player or a team, by season, month or single game. Next to the court are the NBA's tracking splits (closest defender, dribbles, shot clock, touch time). It uses the site's own fonts, colors and controls.

![Doncic, 2026-27 season](screenshots/doncic_season_light.png)

## Run it

You need Python 3.11+ and an internet connection. The build downloads shot data from GitHub and calls stats.nba.com.

```bash
git clone https://github.com/onurburak9/nine-cat-shots-poc.git
cd nine-cat-shots-poc

# 1. one-time setup (~1 min)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. build the shot data (~30 s; re-run daily for new games)
.venv/bin/python build_data.py

# 3. start the local server
.venv/bin/python server.py
```

Open **http://127.0.0.1:8765/**, then try **Time span → Game → Oct 21** (Doncic's first game of the season).

On Windows, use `.venv\Scripts\python` instead of `.venv/bin/python`.

### Options

| Command | What it does |
|---|---|
| `.venv/bin/python build_data.py --no-prewarm` | Skips warming the tracking cache. Faster, but the first click on each player waits for a live call. |
| `.venv/bin/python server.py 9000` | Runs on another port. |
| `.../#shots?pid=1629029&team=LAL` | Deep link to a player (NBA player id + team). |
| `.../#shots?view=team&team=LAL&combo=1` | Team view, and runs the combined tracking query. |
| `.../#shots?season=1` | Previous season (2025-26). |
| `.../#shots?mode=hex` | Opens the court in Hot zones mode. Add `&cmp=zone` to compare by zone. |

### Troubleshooting

- **"Tracking unavailable" in the right panel.** stats.nba.com didn't answer within 30 s. It's sometimes slow, or blocks some networks. Click Retry. The court still works because it comes from the static files.
- **Page says it could not load `data/index.json`.** Run `build_data.py` first.
- **Opened `web/index.html` directly from the file system.** The court loads, but tracking needs `server.py`. Use the URL above.

## What you're looking at

- **Court (left).** Every regular-season FGA from the NBA shot feed, drawn where it was taken.
  - Filters: shot range, zone, quarter, shot type and made/missed.
  - The zone and shot-type tables compare against league FG%. Click a row to filter the court.
- **Tracking splits (right).** Live from stats.nba.com: shot clock, dribbles, closest defender, touch time and catch-and-shoot vs pull-up.
  - They follow the same player/team and season, month or game.
  - The court filters don't apply here: the NBA only publishes these numbers as totals, never per shot.
  - A check line compares tracking totals with the court.
- **Combine tracking filters.** One league-wide call for any combination of defender, dribbles, shot clock and touch time. It compares the player (or team) with the league.
- **Hot zones.** Court → Hot zones swaps the dots for hexagons about 4 ft wide.
  - A bigger hex means more attempts from there.
  - The colour is FG% against the whole league's FG% from the same hex, or, with "Same zone", against the league in that NBA zone. Green is hotter, red colder, full colour at ±12 points.
  - Hexes with fewer than 5 attempts stay grey: they're drawn but not judged. Hover a hex for its numbers.
  - Counts come straight from the shot feed, with no smoothing. The league grid is built by `build_data.py` into `index.json`.
- **Tooltips.** Hover a shot to see the NBA's official play text with the assister and running points, e.g. "Doncic 2' Running Layup (14 PTS) (Reaves 3 AST)", plus the score at that moment.
- **Game flow (Game view only).** A strip under the page showing the score margin from the selected team's side. Each shot is marked at the time it was taken, in 3PT and 2PT lanes, and overtime gets its own section. Hovering a marker highlights the same shot on the court. The margin uses the official score after every made field goal by either team. Free throws have no row in the shot feed, so they show up at the next basket, and the line ends on the official final score.

![Game flow, Doncic vs MIA on Nov 2](screenshots/doncic_game_flow.png)

## How it's built

| File | Role |
|---|---|
| `build_data.py` | Reads the NBA shot feed (`sportsdataverse.nba.load_nba_stats_shots`), derives zone, range and shot-type family, and joins game dates (`nba_stats_leaguegamelog`) and full names. Writes `web/data/index.json` plus `web/data/shots_<season>_<TEAM>.json`, columnar like Nine Cat Lab's `data/*.json`. |
| `nba_live.py` | Live tracking calls (`playerdashptshots`, `teamdashptshots`, `leaguedash{player,team}ptshot`). Makes one call at a time, gives up after 30 s and caches to `cache/`. Finished date ranges are cached forever; still-growing ones (the current season or month) refresh after 3 h. Errors are never cached. |
| `server.py` | Uses the standard library only. Serves `web/` plus `/api/tracking` and `/api/combo`. |
| `web/index.html` | The tab. Vanilla JS and an SVG court in NBA coordinates (tenths of a foot, hoop at 0,0). |
| `AGENTS.md` | Handoff for coding agents: data contract, gotchas, verification values and porting notes. `CLAUDE.md` imports it. |

## Data notes

- `load_nba_stats_shots` takes the season's **start** year (2026 = 2026-27). Live endpoints take `"2026-27"`.
- Zones are derived from coordinates. They match NBA's own labels on 528 of 531 Doncic shots, and ranges match on 531/531.
- Checked on 2026-12-09:
  - **Doncic:** 531 FGA in the shot file, live shot chart and tracking. 18 on Oct 21 and 366 in November also match.
  - **Lakers:** 1,954 on the court vs 1,952 in tracking.
- Closest-defender buckets don't cover every shot (Doncic: 495 of 531), and the page says so.
- **Video:** none, for any game. Checked 2026-12-09 on all 21 Doncic games this season plus sample games from 2016-17 to 2025-26. The NBA returns the play list, but every play has an empty link and the same placeholder video ID. Requesting the video server directly returns one 15-second "VIDEO NOT AVAILABLE" clip for every play.
- **hoopR:** it can read the same shot file. Its stats.nba.com calls timed out on macOS (libcurl/LibreSSL), while Python `requests` and `curl_cffi` get through. That's why this POC is Python.

## Next steps

1. ~~Hot-zone (hexbin) map vs league average.~~ Done: Court → Hot zones.
2. Precompute tracking splits into JSON so the tab works on the static site without a server.
3. Crosswalk NBA player IDs to the ESPN `athlete_id` the site uses.
4. Playoffs, and players traded mid-season shown across teams.

More screenshots are in [`screenshots/`](screenshots/).
