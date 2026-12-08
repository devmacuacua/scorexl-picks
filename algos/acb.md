# Liga ACB Espanha (api-sports 117) — algoritmo v2 (08/12/2026)

- **Calendário:** sobretudo sábado e domingo, entre as 13h e as 22h de Maputo, com jornadas a meio da semana (terça, quarta) e paragens FIBA (ex.: 24/11–2/12/2026). Época de setembro a maio, playoffs até junho.

## Porque mudou (estudo de 08/12/2026, `data/study/basket_acb.json`, `scripts/study_basket.py`)

A v1 (handicap do favorito com P×odd ≥ 1.03, favorito ≥ 65%, 75% mercado + 25% modelo) analisou 13 jogos em 3 dias e **não deu nenhum palpite**. Não era azar, era estrutural:
- Para P×odd ≥ 1.03 com odd 1.90, o modelo tinha de discordar do mercado em ~5 pontos; na prática discorda 0–3.
- Em 12 jogos com odds da 1xBet e da Pinnacle (5–8/12/2026), a margem da 1xBet no handicap é ~4.2% (Pinnacle ~4.5%) e o melhor preço da 1xBet por jogo vale 0.92–1.004 da probabilidade justa da Pinnacle. **Nunca ≥ 1.02.** Na ACB a 1xBet segue a Pinnacle de perto: não há valor de preço fácil.
- Calibração com 1070 jogos (2023-24 a 2026-27): vantagem casa 3.8 pts (época atual 5.0 em 92 jogos), desvio da margem 13.8, a casa ganha 60%. O modelo da classificação (saldo/jogo regredido) erra 12.3 pts (RMSE) com shrink_k 5–7; σ 12 e casa 4.0 estão certos.

Conclusão honesta: não há vantagem comprovada na ACB. Para haver palpites é preciso aceitar apostas perto do preço justo (valor 0.97–1.00 = perda esperada de 0–3%) e usar o modelo só como desempate do lado. Por isso a v2 usa stake 0.25 e mede-se à parte.

## Regras v2 (`mode: pinnacle_lean` em params.json; código em `basket_analyze.py`, `analyze_lean`)

1. **Mercado justo** = linhas de Asian Handicap da Pinnacle sem margem (`odds_sharp`, desde 08/12/2026 nos dados). Sem Pinnacle: linhas da 1xBet sem margem.
2. **Modelo** = s·(saldo/jogo casa − saldo/jogo fora) + 4.0, s = n/(n+5).
3. **Inclinação** = modelo − mercado. Só se aposta se |inclinação| ≥ 2.0 pts, no lado para onde o modelo inclina.
4. **Linha**: só linhas .5 da 1xBet desse lado, odd 1.80–2.05; favorito a dar pontos no máx. −8.5 em casa e −4.5 fora. Valor = P justa (Pinnacle) × odd 1xBet ≥ 0.97 (≥ 0.99 se a Pinnacle não tiver essa linha e for interpolada). Escolhe-se a de maior valor.
5. **Estratégia e stake**: valor ≥ 1.02 → "valor", stake 0.5, confiança média. Senão → "inclinacao", stake 0.25, confiança baixa. Odd mínima = a odd que mantém o valor ≥ 0.97.
6. Máximo 3 por dia (por valor). Sem back-to-back do lado escolhido.
7. Replay nos 11 jogos com odds (5–6/12): 3 palpites (≈ 1 em cada 4 jogos), 2 ganhos e 1 perdido. Amostra pequena demais para concluir.

## Regras extra (mantêm-se)
- Real Madrid, Barça, Valencia, Baskonia (e outros na Euroliga/Eurocup) depois de semana dupla europeia: retira os palpites a favor deles. Atenção ao descanso de titulares.
- Nunca acrescentar palpites que o script não propôs; só retirar (lesões, notícias).
- **Lesões:** acb.com (pré-jogo), comunicados dos clubes, Gigantes del Basket, Marca/AS.

## Revisão
Aos 30 palpites v2 (summary.by_strategy): se o ROI da "inclinacao" for < −5%, desliga-se (lean_min 3 ou volta à v1). Se ≥ 0, mantém-se. A decisão é do Francisco.
