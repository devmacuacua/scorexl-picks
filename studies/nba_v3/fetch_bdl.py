#!/usr/bin/env python3
"""NBA v3 study, phase 1: download the history the new model is validated on, from BALLDONTLIE.

The key is production's (one per-minute limit shared with the site and the engine), so this
script is deliberately slow: --rpm requests per minute (default 30, far under the plan's limit),
a long pause on every 429, and it resumes where it stopped (every page is a file; existing
files are not fetched again).

  python3 -I studies/nba_v3/fetch_bdl.py --env ../scorexl-web/.env.local games stats
  python3 -I studies/nba_v3/fetch_bdl.py --env ../scorexl-web/.env.local odds_opening odds
  python3 -I studies/nba_v3/fetch_bdl.py --env ../scorexl-web/.env.local props_opening   # one call per game

Datasets (raw pages under data/study/nba_v3/raw/<dataset>/):
  games          /nba/v1/games, seasons 2023-2026 (regular + postseason)
  stats          /nba/v1/stats, player box scores, same seasons
  odds_opening   /nba/v2/odds/opening per game date, seasons 2025-2026 (all the API keeps)
  odds           /nba/v2/odds per game date, seasons 2025-2026 (latest line; may be empty for past days)
  props_opening  /nba/v2/odds/player_props/opening per game, seasons 2025-2026
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://api.balldontlie.io"
ROOT = Path(__file__).resolve().parents[2] / "data" / "study" / "nba_v3" / "raw"
SEASONS = [2023, 2024, 2025, 2026]
ODDS_SEASONS = [2025, 2026]


class Client:
    def __init__(self, key: str, rpm: float):
        self.key, self.gap, self.last, self.calls = key, 60.0 / rpm, 0.0, 0

    def get(self, path: str, params: list) -> dict:
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        pause = 90
        for attempt in range(8):
            wait = self.last + self.gap - time.time()
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.calls += 1
            req = urllib.request.Request(url, headers={"Authorization": self.key, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    retry = e.headers.get("Retry-After")
                    sleep = int(retry) if retry and retry.isdigit() else pause
                    print(f"  {e.code} on {path}, pausing {sleep}s (attempt {attempt + 1})", flush=True)
                    time.sleep(sleep)
                    pause = min(pause * 2, 900)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError) as e:
                print(f"  network error on {path}: {e}, pausing 60s", flush=True)
                time.sleep(60)
        raise RuntimeError(f"gave up on {url}")


def paged(c: Client, dataset: str, name: str, path: str, params: list) -> list:
    """Every page of a cursor list, one file per page; returns all rows (from disk when present)."""
    folder = ROOT / dataset
    folder.mkdir(parents=True, exist_ok=True)
    rows, cursor, page = [], None, 0
    while True:
        f = folder / f"{name}.p{page:04d}.json"
        if f.exists():
            body = json.loads(f.read_text())
        else:
            q = params + [("per_page", 100)] + ([("cursor", cursor)] if cursor else [])
            body = c.get(path, q)
            f.write_text(json.dumps(body))
        rows += body.get("data") or []
        cursor = (body.get("meta") or {}).get("next_cursor")
        if not cursor:
            return rows
        page += 1


def season_games(c: Client, season: int) -> list:
    return paged(c, "games", f"season{season}", "/nba/v1/games", [("seasons[]", season)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+", choices=["games", "stats", "odds_opening", "odds", "props_opening"])
    ap.add_argument("--env", help="a .env file holding BALLDONTLIE_API_KEY (else the environment)")
    ap.add_argument("--rpm", type=float, default=30, help="requests per minute (default 30)")
    a = ap.parse_args()
    key = os.environ.get("BALLDONTLIE_API_KEY", "")
    if a.env:
        for line in Path(a.env).read_text().splitlines():
            if line.startswith("BALLDONTLIE_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("\"'")
    if not key:
        sys.exit("BALLDONTLIE_API_KEY not found")
    c = Client(key, a.rpm)
    today = time.strftime("%Y-%m-%d", time.gmtime())

    for ds in a.datasets:
        t0, n0 = time.time(), c.calls
        if ds == "games":
            for s in SEASONS:
                print(f"games {s}: {len(season_games(c, s))}", flush=True)
        elif ds == "stats":
            for s in SEASONS:
                print(f"stats {s}: {len(paged(c, 'stats', f'season{s}', '/nba/v1/stats', [('seasons[]', s)]))} rows", flush=True)
        elif ds in ("odds_opening", "odds"):
            path = "/nba/v2/odds/opening" if ds == "odds_opening" else "/nba/v2/odds"
            for s in ODDS_SEASONS:
                dates = sorted({g["date"][:10] for g in season_games(c, s) if g["date"][:10] <= today})
                n = 0
                for d in dates:
                    n += len(paged(c, ds, d, path, [("dates[]", d)]))
                print(f"{ds} {s}: {len(dates)} dates, {n} lines", flush=True)
        elif ds == "props_opening":
            folder = ROOT / "props_opening"
            folder.mkdir(parents=True, exist_ok=True)
            for s in ODDS_SEASONS:
                games = [g for g in season_games(c, s) if g["date"][:10] <= today and g.get("status") == "Final"]
                n = 0
                for g in games:
                    f = folder / f"game{g['id']}.json"
                    if not f.exists():
                        f.write_text(json.dumps(c.get("/nba/v2/odds/player_props/opening", [("game_id", g["id"])])))
                    n += len(json.loads(f.read_text()).get("data") or [])
                print(f"props_opening {s}: {len(games)} games, {n} props", flush=True)
        print(f"  {ds}: {c.calls - n0} requests in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
