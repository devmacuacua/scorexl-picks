#!/usr/bin/env python3
"""Recolhe os dados de futebol do dia a partir do ScoreXL (substitui a api-football).

Uso: PICKS_ODDS_SECRET=... python scripts/fetch_scorexl.py [--date AAAA-MM-DD] [--days 2]

Grava data/football/AAAA-MM-DD.json (data de Maputo) com:
  fixtures[]         jogos do dia nas 10 ligas principais: odds de golos Mais/Menos
                     (odds_goals: melhor odd e Pinnacle por linha), números da época das
                     duas equipas em cada mercado (venue / overall: golos, cantos, cartões,
                     remates enquadrados, faltas, foras de jogo, por parte)
  yesterday_results  resultados de D-1 com golos, cantos, cartões… do jogo e da 1.ª parte

--days 2 grava também o dia seguinte (para preparar os palpites com antecedência).
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = os.environ.get("SCOREXL_FEED_URL", "https://feed.scorexl.com/api/odds/goal-lines")
SECRET = os.environ.get("PICKS_ODDS_SECRET", "").strip()
ROOT = Path(__file__).resolve().parent.parent
MAPUTO = dt.timezone(dt.timedelta(hours=2))


def fetch(date: str) -> dict:
    req = urllib.request.Request(
        f"{URL}?date={date}",
        headers={"Authorization": f"Bearer {SECRET}", "User-Agent": "scorexl-picks/1.0"},
    )
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=180) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            if e.code in (401, 400):  # 503 = dados ainda a carregar: tenta de novo
                sys.exit(f"ScoreXL {e.code}: {e.read().decode()[:200]}")
            last = e
        except Exception as e:  # rede, timeout
            last = e
        time.sleep(60 * (attempt + 1))
    raise SystemExit(f"ScoreXL falhou para {date}: {last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="AAAA-MM-DD (vazio = hoje em Maputo)")
    ap.add_argument("--days", type=int, default=1, help="quantos dias a partir de --date")
    args = ap.parse_args()
    if not SECRET:
        sys.exit("Falta PICKS_ODDS_SECRET")
    start = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(MAPUTO).date()
    out_dir = ROOT / "data" / "football"
    out_dir.mkdir(parents=True, exist_ok=True)
    for i in range(args.days):
        day = (start + dt.timedelta(days=i)).isoformat()
        data = fetch(day)
        path = out_dir / f"{day}.json"
        # Nunca trocar um ficheiro com jogos por um vazio (ex.: o site acabou de reiniciar).
        if not data["fixtures"] and path.exists():
            try:
                old = json.loads(path.read_text())
            except Exception:
                old = {}
            if old.get("fixtures"):
                print(f"{path.relative_to(ROOT)}: o ScoreXL devolveu 0 jogos; mantém-se o ficheiro anterior ({len(old['fixtures'])} jogos)")
                continue
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        with_odds = sum(1 for f in data["fixtures"] if f["odds_goals"])
        print(f"{path.relative_to(ROOT)}: {len(data['fixtures'])} jogos ({with_odds} com odds), "
              f"{len(data['yesterday_results'])} resultados de ontem, {len(data['errors'])} erros")


if __name__ == "__main__":
    main()
