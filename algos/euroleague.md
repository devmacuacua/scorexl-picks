# Euroliga (api-sports 120) — algoritmo v2 (08/12/2026)

- **Calendário:** de terça a sexta, entre as 18h e as 22h45 de Maputo. Nas semanas duplas há jornadas à terça/quarta e à quinta/sexta; nas outras, só à quinta/sexta. Época regular até 16/04/2027, play-in a 20 e 23/04, playoffs de 27/04 a 12/05, Final Four de 28 a 30/05.

## Porque mudou (estudo de 08/12/2026, `data/meta/euroleague_history.json`)

Na v1 (80% mercado + 20% classificação, P×odd ≥ 1.03) a Euroliga **nunca dava palpites**. Foi testada nos 6 jogos de 10/12 e deu 0. O problema era estrutural:
- **Histórico de 1 413 jogos (2023-24 a 2026-27):** a vantagem casa foi de 4.0, 3.4 e 3.5 pts nas épocas anteriores e é de só **2.8 nesta** (150 jogos, a casa ganha 53%). O desvio-padrão da margem é ~12.4 pts e o total médio é 172–174.
- **Modelos testados em 552 jogos (2025-26 e 2026-27, só com jogos anteriores, erro da margem final):** só a vantagem casa erra 12.44 pts (RMSE). O modelo da classificação da v1 erra 11.75. Um **modelo de ratings ridge** (recência com meia-vida de 180 dias, época anterior × 0.7, penalização 4, casa estimada pelos dados) erra **11.53**. Modelos de totais erram ~18 pts, por isso os Overs/Unders continuam desligados.
- **Preço da 1xBet:** foi comparado com o consenso de 5–6 casas sem margem (Marathon, Betano, Bet365, Betfair, BetVictor, 1xBet), nos 6 jogos de 10/12. O melhor preço da 1xBet por jogo vale **0.935–0.96** do justo (margem ~5%). **Nunca ≥ 1.** Não há valor de preço na 1xBet nesta liga.
- O modelo ridge concorda com o mercado a ±0.5–1.6 pts. É bom sinal sobre o modelo, mas mostra que a vantagem, se existir, é pequena.

**Conclusão honesta:** não há vantagem comprovada. Para haver palpites, a v2 aceita apostas em que o modelo inclina claramente para um lado, sabendo que, face ao mercado, cada aposta custa ~5% (a margem da 1xBet). Por isso o stake é 0.25 e a confiança é "baixa", e o resultado mede-se à parte (`by_strategy` no summary).

## Regras v2 (`mode: pinnacle_lean`, `model: ridge`, `ref: consensus`, `value_basis: blend` em params.json; código em `basket_analyze.py`, `analyze_lean`)

1. **Mercado justo** = mediana, linha a linha, do Asian Handicap sem margem de todas as casas em `odds_books` (mínimo de 3 casas). Se faltar, usa `odds_sharp` e depois a 1xBet sem margem.
2. **Modelo** = rating casa − rating fora + casa estimada (ridge sobre o histórico + `season_results` do dia). Se faltar, usa a classificação com casa de 3.0.
3. **Inclinação** = modelo − mercado. Só se aposta se |inclinação| ≥ **1.5 pts**, no lado para onde o modelo inclina.
4. **Linha:** só as linhas .5 da 1xBet desse lado, com odd 1.80–2.05. O favorito pode dar no máximo −7.5 pts em casa e −5.5 fora.
5. **Critério:** P combinada (60% mercado + 40% modelo, σ 11.5) × odd ≥ **0.97**, e P justa × odd ≥ **0.92** (trava contra preços piores do que a margem normal). Escolhe-se a linha com maior P combinada × odd.
6. **Estratégia e stake:** se P justa × odd ≥ 1.00 → "valor", stake 0.5, confiança média (raro). Senão → "inclinacao", stake 0.25, confiança baixa. A odd mínima é a que mantém os dois critérios.
7. No máximo 3 palpites por dia. O lado escolhido não pode estar em back-to-back.
8. **Frequência esperada:** ~1 palpite em cada 5–6 jogos (em 10/12 deu Paris +4.5 @1.80).

## Regras extra (aplicar na revisão de lesões)
- **Semana dupla:** retira o palpite se a equipa apostada jogou há 2 dias ou menos fora de casa, com viagem longa.
- **Campo neutro:** se o jogo "em casa" for em campo neutro (por exemplo, equipas israelitas a jogar fora do país), não há fator casa e os handicaps dessa equipa saem.
- **Dubai** é novo na liga e o fator casa dele é incerto.
- Nunca acrescentar palpites que o script não propôs; só retirar (lesões, notícias).
- **Lesões:** relatório oficial de lesões da Euroliga (euroleaguebasketball.net, publicado por jogo), Eurohoops ("Injury report round N"), @EurohoopsNet, @Sportando.

## Dados
- Diários (`--only euroleague`): `odds` (1xBet), `odds_sharp`, `odds_books` (todas as casas) e `season_results` (resultados da época para o ridge).
- Histórico (`--only euroleague-history`): `data/meta/euroleague_history.json`, com 4 épocas de resultados. A api-sports não guarda odds de jogos terminados, por isso a partir de agora os ficheiros diários são o único registo de odds.

## Revisão
Aos 30 palpites v2 (`summary.by_strategy`):
- ROI da "inclinacao" < −5% → sobe `lean_min` para 2.5 ou desliga.
- ROI ≥ 0 → mantém-se e pode baixar-se `lean_min` para 1.2.
A decisão é do Francisco. Re-correr `euroleague-history` no início de cada época.
