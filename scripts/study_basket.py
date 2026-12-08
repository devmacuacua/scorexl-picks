#!/usr/bin/env python3
"""Estudo de uma liga de basquetebol (api-sports): todos os jogos de várias épocas (resultados por
quarto) e as odds que a api-sports ainda tiver para essas épocas (1xBet + Pinnacle, se houver).
Grava data/study/basket_<liga>.json. Serve para calibrar o algoritmo da liga (algos/<liga>.md).

Uso: APISPORTS_KEY=... python scripts/study_basket.py --league acb [--seasons 2023-2024,2024-2025,...]
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_apisports as fa  # noqa: E402

WANTED = ["Home/Away", "Asian Handicap", "Over/Under"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", required=True)
    ap.add_argument("--seasons", default="2023-2024,2024-2025,2025-2026,2026-2027")
    a = ap.parse_args()
    if not fa.KEY:
        sys.exit("APISPORTS_KEY em falta")
    lid, lname = fa.BASKET_LEAGUES[a.league]
    out = {"league_key": a.league, "league_id": lid, "name": lname,
           "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "seasons": {}}
    for s in [x.strip() for x in a.seasons.split(",") if x.strip()]:
        games = []
        for g in fa.get(fa.BASKET, "games", league=lid, season=s, timezone="Africa/Maputo"):
            sc = g.get("scores") or {}
            games.append({
                "id": g["id"], "date": (g.get("date") or "")[:16], "stage": g.get("stage"), "week": g.get("week"),
                "status": (g.get("status") or {}).get("short"),
                "home": g["teams"]["home"]["name"], "away": g["teams"]["away"]["name"],
                "score_home": (sc.get("home") or {}).get("total"), "score_away": (sc.get("away") or {}).get("total"),
                "ot_home": (sc.get("home") or {}).get("over_time"), "ot_away": (sc.get("away") or {}).get("over_time"),
            })
        odds = {}
        for o in fa.get(fa.BASKET, "odds", league=lid, season=s):
            gid = (o.get("game") or {}).get("id")
            books = o.get("bookmakers") or []
            by = {b.get("name"): b for b in books}
            odds[str(gid)] = {
                "onexbet": fa.slim_bets(by.get("1xBet"), WANTED),
                "pinnacle": fa.slim_bets(by.get("Pinnacle"), WANTED),
                "bet365": fa.slim_bets(by.get("Bet365"), WANTED),
                "books": [b.get("name") for b in books],
            }
        out["seasons"][s] = {"games": games, "odds": odds}
        print(s, len(games), "jogos,", len(odds), "com odds")
    out["api_calls"] = fa.CALLS["n"]
    out["errors"] = fa.ERRORS[:50]
    dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "study", f"basket_{a.league}.json")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    json.dump(out, open(dst, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
