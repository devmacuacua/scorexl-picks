# NBA v3 — melhores entradas do dia (estudo)

Algoritmo novo para as melhores apostas NBA do dia. Analisa todos os mercados e linhas, rejeita as entradas fracas e devolve **BEST / SECONDARY / NO BET**. Não força um número de palpites: num dia sem oportunidades, devolve NO BET.

Este código é o estudo e a validação. Nada aqui mexe no backend, na base de dados, nas APIs ou no site. Quando um critério passar a validação, as regras passam para o Java do backend (`engine/basketball/model`), como os modelos v2, e correm primeiro em shadow ao lado do v2.

## Como correr

```
python3 -I studies/nba_v3/backtest.py              # teste fora da amostra, dia a dia
python3 -I studies/nba_v3/run_day.py --day 2026-12-07
python3 -I studies/nba_v3/fetch_bdl.py --env ../scorexl-web/.env.local games stats   # histórico BALLDONTLIE (ver "Dados")
```

Só usa a biblioteca padrão do Python, para passar linha a linha para Java.

## Como funciona

| Passo | Ficheiro | O quê |
|---|---|---|
| Dados | `nbav3/data.py` | Jogo, odds 1xBet (onde se aposta) e Pinnacle (referência), classificação do dia, back-to-back, resultado |
| Força das equipas | `nbav3/ratings.py` | Ridge com mais peso nos jogos recentes. Margem: rating casa − rating fora + vantagem casa + efeito back-to-back. Pontos: ataque + defesa adversária. Puxado para a classificação do dia quando há poucos jogos. Forma L5/L10/L15, média exponencial, desvio-padrão (regularidade), descanso |
| Mercado | `nbav3/market.py` | Probabilidades sem margem; margem e total implícitos (Pinnacle por mercado, senão 1xBet sem margem) |
| Ensemble | `nbav3/ensemble.py` | O mercado é a âncora. Cada modelo é uma correção: `mercado + Σ β·(modelo − mercado)`. Os β vêm de ridge sobre os jogos anteriores, encolhidos para 0: sem evidência, o ensemble é o mercado. Nenhum peso é posto à mão. σ dos resíduos. Recalibração logística a partir de 400 probabilidades liquidadas |
| Candidatos | `nbav3/candidates.py` | Todas as linhas da 1xBet: moneyline, handicap e totais, dos dois lados. P(ganhar), P(push) nas linhas inteiras, P do mercado, valor, vantagem |
| Seleção | `nbav3/select.py` + `config.json` | Ordena pelo valor. Proteções: odd, Pinnacle, jogos registados, valor mínimo e **teto de valor**. No máximo 1 por jogo (handicap, ML e total do mesmo jogo andam juntos). Razões e riscos por palpite |
| Validação | `backtest.py` | Dia a dia, só com o passado. ROI e acerto por mercado, nível e confiança. Brier e log loss contra o mercado. Grelha de sensibilidade aos limiares. Comparação com o v2 |

## Resultados (arquivo 10/11–07/12/2026, teste em 20 dias, 13/12/2026)

- **O modelo de equipas não bate a Pinnacle:** Brier 0.1899 contra 0.1879 do mercado, e o ensemble deu peso negativo aos ratings. Com 4 semanas, isto não surpreende. Por desenho, o ensemble fica perto do mercado.
- **"Valor" alto contra a Pinnacle perde:** com valor ≥ 1.06, handicap e totais foram 35-144, mesmo em linhas exatas da Pinnacle. A explicação mais provável é odd desatualizada numa das casas (o arquivo não guarda as horas das odds). Daí o `ev_max` 1.04.
- **Com valor entre 1.00 e 1.04, todas as elegíveis (até 6 por dia):** 68 apostas, 36-32, ROI +4.6%; totais +12.2%, handicap −5.3%. Foi positivo nas duas metades do período (+6–9% / +9–10%), mas está dentro do ruído (erro padrão ~±12%).
- **Ordenar pelo valor ainda não serve para escolher as "melhores":** dentro de 1.00–1.04, a metade de valor mais alto perdeu (−16.8%). Com o limite atual de 3 por dia, ordenadas pelo valor, o resultado é **39 apostas, −12.1%**. Por isso **BEST está desligado** (`ev_best` 99) até haver um critério de ordenação que passe a validação, e tudo o que passa as proteções sai como SECONDARY. O que falta para validar o ranking é histórico, não código.
- **v2 nos mesmos dias:** 22-11, +19.2% por unidade apostada.
- **CLV:** não se pode medir aqui (uma só leitura de odds por jogo).

`config.json` tem `"validated": false`: **só shadow, nunca stakes reais.**

## Limitações conhecidas

- **Dias de descanso:** o arquivo só tem 25 dos 29 dias, por isso o descanso calculado a partir dele não é de confiança. O back-to-back vem do coletor e está certo.
- **Lesões:** não há lesões no arquivo. O risco aparece em todos os palpites.
- **Árvores (XGBoost, Random Forest):** com ~150 jogos só iriam decorar ruído. Entram como componentes do ensemble quando houver épocas inteiras de dados.
- **Props de jogador:** fase 4. Precisam do histórico de box scores, das linhas de abertura da BALLDONTLIE, de uma coluna `player_id` e de liquidação por jogador no backend.

## Dados

- `fetch_bdl.py` descarrega jogos, box scores (2023–2026) e odds de abertura (2025+) para `data/study/nba_v3/raw/`, que não entra no git.
- **Bloqueado (13/12/2026):** a chave BALLDONTLIE responde com `x-ratelimit-limit: 5` (5 pedidos por minuto, não os 600 do GOAT) e é partilhada com a produção. Não correr antes de esclarecer o plano.
- As odds atuais de dias passados vêm vazias da BALLDONTLIE (só guarda a linha do momento). O histórico de odds 1xBet/Pinnacle com mais valor está nas tabelas `engine.*` da base de dados de produção.
