> **Descontinuado (09/12/2026).** Os palpites de futebol, NBA, Euroliga e ACB são feitos, liquidados e publicados
> pelo `scorexl-backend` (módulo engine, `/engine/api/v1/...`). Este repositório fica como arquivo: os workflows já
> não correm sozinhos e as tarefas agendadas que escreviam aqui foram retiradas. Os ficheiros `picks/` e `results/`
> ficam como histórico.

# scorexl-picks

Feed diário de palpites gerado automaticamente para o ScoreXL.

- **Desporto:** NBA (início)
- **Atualização:** todos os dias às 21h39 (Africa/Maputo)
- **Ficheiros:** `picks/nba/AAAA-MM-DD.json`

## Formato

```json
{
  "date": "AAAA-MM-DD",
  "sport": "NBA",
  "picks": [
    {
      "match": "Knicks vs Bulls",
      "tipoff_maputo": "2026-11-05T02:30+02:00",
      "market": "handicap",
      "selection": "Knicks -6.5",
      "min_odds": 1.45,
      "win_prob": 0.82,
      "confidence": "alta",
      "stake_units": 1,
      "reason": "NYK 82%, CHI 1-6 e a jogar em dias seguidos"
    }
  ],
  "avoid": [
    { "match": "Rockets vs Celtics", "reason": "Boston em back-to-back" }
  ]
}
```

Campos: `market` = `handicap` | `moneyline` | `total_over` (Over no total de pontos do jogo, com `line`; ganha se total > line, inclui prolongamento); `quarter_over` (Over no total de pontos de um quarto, só Q1/Q2, com `line` e `period`; ganha se pontos do quarto > line, sem prolongamento); `confidence` = `alta` | `media`; `stake_units` = unidades (1 unidade = 3% da banca).

Leitura raw: `https://raw.githubusercontent.com/devmacuacua/scorexl-picks/main/picks/nba/AAAA-MM-DD.json`

## Resultados (liquidação automática)

Todos os dias, a mesma tarefa liquida os palpites do dia anterior.

- `results/nba/AAAA-MM-DD.json` — resultado de cada palpite do dia
- `results/nba/summary.json` — acumulado desde o início (ROI, acerto, últimos 10)

```json
{
  "date": "AAAA-MM-DD",
  "sport": "NBA",
  "results": [
    {
      "match": "Knicks vs Bulls",
      "selection": "Knicks -6.5",
      "final_score": "NYK 112-101 CHI",
      "margin": 11,
      "status": "win",
      "stake_units": 1,
      "odds_ref": 1.45,
      "profit_units": 0.45
    }
  ],
  "day": { "bets": 1, "wins": 1, "losses": 0, "pushes": 0, "profit_units": 0.45 }
}
```

`summary.json`:

```json
{
  "sport": "NBA", "since": "AAAA-MM-DD", "updated": "AAAA-MM-DD",
  "bets": 0, "wins": 0, "losses": 0, "pushes": 0, "hit_rate": 0.0,
  "staked_units": 0, "profit_units": 0, "roi": 0.0,
  "by_confidence": { "alta": { "bets": 0, "wins": 0, "profit_units": 0 },
                     "media": { "bets": 0, "wins": 0, "profit_units": 0 } },
  "last_10": ["win", "loss"],
  "days_processed": ["AAAA-MM-DD"]
}
```

`status` = `win` | `loss` | `push` | `pending`. Lucro calculado em unidades com `odds_ref` = cota mínima recomendada (a cota real na casa pode ser maior).

## Futebol

> **Regras v2 desde 25/11/2026:** ver `algos/football.md` (regras), `studies/football_reset.md` (justificação) e `scripts/football_model.py` (`build`, `picks D --write`, `settle D-1`, `backtest`). Mercados v2: `goals_1h_over|under`, `corners_1h_over|under`; os picks têm `"ruleset": "v2"`. Em `yesterday_results`, `stats_1h_home/away` = estatísticas da 1.ª parte (half=true).

- `picks/football/AAAA-MM-DD.json` — mesmo formato base, com campos extra:
  - `competition` (ex.: "UEFA Europa League"), `kickoff_maputo` (ISO 8601 com offset)
  - `market` = `moneyline` | `handicap` | `goals_over` | `corners_over` (antigo) | `corners_1h_over` (cantos da 1.ª parte, as duas equipas) | `goals_1h_over` (golos da 1.ª parte, liquidado com `halftime`) | `shots_on_target_over` | `cards_over` (amarelos no total do jogo, liquidado com `yellow_cards` de `yesterday_results`)
  - `line` (linha do mercado, ou `null` no moneyline), `test: true` nas entradas de teste (mercados 20%)
  - `win_prob` pode faltar quando não há probabilidade de modelo
- Mercados sempre no **total do jogo** (não por equipa).

## Dados de futebol (ScoreXL)

A GitHub Action `.github/workflows/scorexl.yml` (08h23 e 16h23 de Maputo, ou Run workflow) corre `scripts/fetch_scorexl.py`, que pede ao site `https://feed.scorexl.com/api/odds/goal-lines?date=D` (subdomínio fora da Cloudflare, para o Bot Fight Mode não o desafiar) e grava `data/football/D.json` (hoje e amanhã):

- `fixtures[]`: jogos do dia nas 10 ligas principais (Champions, Liga Europa, Conferência, Premier League, LaLiga, Serie A, Bundesliga, Ligue 1, Liga Portugal, Eredivisie), cada um com:
  - `odds_goals`: odds Mais/Menos golos do jogo todo por linha (2.5, 3, 3.5…), `best` (melhor odd entre casas europeias) e `pinnacle` (referência justa). O mercado seguido é o dos 3 golos.
  - `venue` (equipa da casa em casa, visitante fora) e `overall` (todos os jogos): números da época em `metrics.goals|corners|cards|shots|fouls|offsides`, por parte (`ft`, `h1`, `h2`), com `expected` e, por linha, `home_pct`, `away_pct` e `prob` (% de jogos acima da linha); `outcomes` (ambas marcam, baliza a zero…).
- `yesterday_results[]`: resultados de D-1 com golos, cantos, cartões… do jogo (`full_time`) e da 1.ª parte (`first_half`), para liquidar.

Requer o secret `PICKS_ODDS_SECRET` (igual ao do `.env` do servidor). As odds vêm da cache do site, por isso não gastam a quota da The Odds API além do que o site já gasta.

### Futebol feito no scorexl-backend (desde 09/12/2026)

Os palpites de futebol passaram para o scorexl-backend (módulo engine): recolha (Sportmonks primeiro; football-data.co.uk + The Odds API para o que falta), modelo v2 (porta do `football_model.py`, mesmas regras e parâmetros), liquidação e publicação para o site e as push. Os palpites estão em `GET https://api.scorexl.com/engine/api/v1/football/picks?date=AAAA-MM-DD` e no site. O `scorexl.yml` já não corre sozinho; este repositório fica só com manutenção até ser desligado (regra de 09/12/2026). O futebol antigo daqui (`picks/football`, `results/football`) fica como histórico.

### Complemento sem Sportmonks (09/12/2026, caminho antigo)

Sem a subscrição paga da Sportmonks, o ScoreXL só tem a Escócia e a Dinamarca. O mesmo workflow corre depois `scripts/fetch_free_football.py`, que acrescenta ao `data/football/D.json`, **no mesmo formato**, as ligas que o ScoreXL não trouxe: Premier League, LaLiga, Serie A, Bundesliga, Ligue 1, Liga Portugal, Eredivisie e Premiership escocesa (jogos com `"origin": "free"`).
- Jogos e odds de golos (1xBet = `onexbet`, Pinnacle): The Odds API (secret `THEODDSAPI_KEY`, o mesmo da NBA). `/events` é grátis; `/odds` (1 crédito) só nas ligas com jogos nos dias pedidos; `/scores` (2 créditos) só nas ligas com palpites por liquidar.
- Números da época por equipa (`overall`/`venue`, só campeonato): CSVs grátis do football-data.co.uk.
- Resultados para liquidar: The Odds API `/scores` (golos) + football-data (cantos, intervalo, cartões).
- Sem provas europeias (o football-data não as tem). O `football_model.py` e as regras v2 não mudam.

## Dados brutos (api-sports.io) — só NBA e basquetebol

A GitHub Action `.github/workflows/apisports.yml` recolhe dados da api-sports.io e grava-os em `data/`:

- `data/football/AAAA-MM-DD.json` (até 25/11/2026; desde então vem do ScoreXL, ver acima): jogos do dia (hora de Maputo) nas 5 grandes ligas, Champions, Liga Europa e Conferência, com classificação, previsão, odds (1xBet quando disponível), lesões, médias dos últimos 5 jogos de cada equipa (cantos, remates enquadrados, golos, a favor e contra) e resultados com estatísticas de D-1.
- `data/nba/AAAA-MM-DD.json`: jogos da data americana D (madrugada de D+1 em Maputo), odds (1xBet em `odds`; Pinnacle/Betfair como referência justa em `odds_sharp`), back-to-back, classificação, médias por quarto (`team_quarters`) e resultados de D-1.

Horários: de 2 em 2 horas, aos 17 minutos (00h17, 02h17, …, 22h17 de Maputo), só NBA (o futebol saiu em 27/11/2026, quando a subscrição API-Football terminou; vem do ScoreXL). Os horários do GitHub podem atrasar; também corre à mão em Actions → "Dados api-sports" → Run workflow.

Requer o secret `APISPORTS_KEY` (Settings → Secrets and variables → Actions). As tarefas de análise usam estes ficheiros como fonte principal.

## Outras ligas de basquetebol (fase de teste)

Euroliga e Liga ACB (Espanha). Cada liga tem a sua tarefa diária e o seu algoritmo. As ligas com pouco volume ou mercado fraco (EuroCup, NBL, B.League, CBA, Super Ligi, Basket League Grécia, ABA) saíram a 08/12/2026; os ficheiros delas estão no histórico do git.

- `algos/COMMON.md`: procedimento comum (recolha, liquidação, análise, lesões, publicação)
- `algos/<liga>.md`: regras, calendário e fontes de lesões de cada liga
- `algos/params.json`: parâmetros numéricos (σ, fator casa, peso do mercado, linhas máximas, Overs)
- `scripts/basket_analyze.py <liga> --write`: rascunho dos palpites em `picks/<liga>/D.json`
- `scripts/basket_settle.py <liga>`: liquidação em `results/<liga>/` (dia + `summary.json`)
- Dados: `data/<liga>/AAAA-MM-DD.json` (data de Maputo), recolhidos com Run workflow e `only` = chave da liga (ou `basket` para todas)

Chaves: euroleague, acb. O formato dos palpites e dos resultados é igual ao da NBA, mais os campos `league_key`, `game_id`, `side` e `line`.

## NBA: BALLDONTLIE + The Odds API (produção desde 08/12/2026)

Substituto previsto da api-sports na NBA. `scripts/fetch_balldontlie.py` (workflow `balldontlie.yml`, de 2 em 2 horas aos 47 minutos, ou Run workflow) grava `data/nba/AAAA-MM-DD.json`; substitui a api-sports, cujo workflow ficou só com Run workflow. Sem chave ou com os jogos em falha não grava nada:
- BALLDONTLIE (`/v1/games`, plano grátis): jogos, resultados de D-1 com parciais, back-to-back; classificação (`standings`, com `computed_from_games: true`) e `team_quarters` calculados a partir dos jogos da época.
- BALLDONTLIE `/v1/player_injuries` (plano ALL-STAR): lesões em `games[].injuries`. `/v2/odds` (plano GOAT, só casas americanas, sem Pinnacle) em `games[].odds_us`. Sem acesso no plano, ficam em `errors`.
- The Odds API (região eu): Pinnacle em `odds_sharp`, 1xBet (ou outra casa europeia) em `odds`, convertidas para "Home/Away", "Asian Handicap" (linha da casa) e "Over/Under". Quota restante em `odds_api_quota`.

Secrets: `BALLDONTLIE_KEY` (obrigatório) e `THEODDSAPI_KEY`.
