#!/usr/bin/env python3
"""Dados de futebol a partir do engine do scorexl-backend (desde 09/12/2026).

Uso: PICKS_ODDS_SECRET=... python scripts/fetch_backend.py [--date AAAA-MM-DD] [--days 2] [--no-collect]

1. Pede ao backend uma recolha (POST /engine/api/v1/football/collect): Sportmonks primeiro e,
   para o que lhe faltar, football-data.co.uk + The Odds API (a única chamada à The Odds API
   passa a ser a do backend).
2. Grava cada dia (GET /engine/api/v1/football/day) em data/football/D.json, no mesmo formato
   do ScoreXL. O football_model.py e as regras v2 não mudam.

Cada jogo traz "source", "odds_source" e "stats_source" (sportmonks, the-odds-api, football-data).
Substitui fetch_scorexl.py + fetch_free_football.py, que ficam para voltar atrás
(workflow scorexl.yml com fonte=scorexl). Só biblioteca padrão.
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("ENGINE_BASE_URL", "https://feed.scorexl.com/engine/api/v1/football")
SECRET = os.environ.get("PICKS_ODDS_SECRET", "").strip()
ROOT = Path(__file__).resolve().parent.parent
MAPUTO = dt.timezone(dt.timedelta(hours=2))


def call(method, path, timeout):
    req = urllib.request.Request(f"{BASE}{path}", method=method, data=b"" if method == "POST" else None,
                                 headers={"Authorization": f"Bearer {SECRET}", "User-Agent": "scorexl-picks/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.load(res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="AAAA-MM-DD (vazio = hoje em Maputo)")
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--no-collect", action="store_true", help="só grava o que o backend já tem")
    args = ap.parse_args()
    if not SECRET:
        sys.exit("Falta PICKS_ODDS_SECRET")
    start = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(MAPUTO).date()
    days = [start + dt.timedelta(days=i) for i in range(args.days)]

    problems = []
    if not args.no_collect:
        try:
            rep = call("POST", f"/collect?date={start}&days={args.days}", timeout=660)
            print(f"recolha: créditos The Odds API restantes = {rep.get('creditsLeft')}")
            for e in rep.get("errors", []):
                print("aviso da recolha:", e)
        except Exception as e:
            problems.append(f"recolha falhou: {e}")
            print("ERRO: recolha falhou, grava-se o que o backend já tem:", e)

    out_dir = ROOT / "data" / "football"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for day in days:
        path = out_dir / f"{day}.json"
        try:
            data = call("GET", f"/day?date={day}", timeout=120)
        except Exception as e:
            problems.append(f"{day}: {e}")
            print(f"ERRO {day}: {e}")
            continue
        fixtures = data.get("fixtures") or []
        # Nunca trocar um ficheiro com jogos por um vazio (ex.: o backend acabou de reiniciar).
        if not fixtures and path.exists():
            try:
                old = json.loads(path.read_text())
            except Exception:
                old = {}
            if old.get("fixtures"):
                print(f"{path.relative_to(ROOT)}: o backend devolveu 0 jogos; mantém-se o ficheiro anterior ({len(old['fixtures'])} jogos)")
                continue
        if problems:
            data["errors"] = (data.get("errors") or []) + problems
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        written += 1
        with_1x = sum(1 for f in fixtures if any(o.get("onexbet") for o in f.get("odds_goals") or []))
        by = lambda k: {v: sum(1 for f in fixtures if f.get(k) == v) for v in sorted({str(f.get(k)) for f in fixtures} - {"None"})}
        print(f"{path.relative_to(ROOT)}: {len(fixtures)} jogos ({with_1x} com 1xBet), "
              f"{len(data.get('yesterday_results') or [])} resultados; jogos {by('source')}, "
              f"odds {by('odds_source')}, números {by('stats_source')}")
    if not written:
        sys.exit("Nenhum dia gravado")


if __name__ == "__main__":
    main()
