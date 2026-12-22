# Elo pe suprafata — backtest 2026-11-22 … 2026-12-21

Istoric folosit: **91349** meciuri (2026-03-26 … 2026-12-21). Ratingurile se construiesc pe tot istoricul; se evalueaza doar meciurile de la 2026-11-22, fiecare prezis inainte de update.

## Cat de bine prezice

| Varianta | Meciuri | Acuratete | Brier ↓ | Log-loss ↓ |
|---|---|---|---|---|
| Elo general (toate) | 4942 | 67.0% | 0.2076 | 0.6012 |
| Elo suprafata (toate) | 4942 | 62.3% | 0.2248 | 0.6394 |
| Elo combinat (toate) | 4942 | 66.6% | 0.2118 | 0.6108 |
| Piata — doar etalon (toate) | 4942 | 73.9% | 0.1715 | 0.5163 |
| Elo general (ambii cu ≥10 meciuri in istoric) | 3714 | 66.5% | 0.2094 | 0.6050 |
| Elo suprafata (ambii cu ≥10 meciuri in istoric) | 3714 | 62.4% | 0.2259 | 0.6419 |
| Elo combinat (ambii cu ≥10 meciuri in istoric) | 3714 | 66.3% | 0.2129 | 0.6133 |
| Piata — doar etalon (ambii cu ≥10 meciuri in istoric) | 3714 | 72.9% | 0.1761 | 0.5273 |

## Calibrare Elo combinat (ambii cu ≥10 meciuri)

| Interval | Meciuri | Elo estima | Favoritul Elo a castigat |
|---|---|---|---|
| 50-60% | 1970 | 54.9% | 57.1% |
| 60-70% | 1546 | 64.8% | 68.2% |
| 70-80% | 980 | 74.6% | 77.7% |
| 80-90% | 461 | 84.2% | 86.6% |
| 90-100% | 92 | 93.0% | 94.6% |

## Simulare de pariere la cotele reale (ambii cu ≥10 meciuri)

Pariu de 1 unitate pe jucatorul la care Elo combinat da cu cel putin X puncte peste piata.

| Prag | Pariuri | Castigate | Cota medie | Profit | ROI |
|---|---|---|---|---|---|
| ≥5pp | 2898 | 29% | 4.38 | -459.6u | -15.9% |
| ≥10pp | 2153 | 26% | 4.64 | -383.0u | -17.8% |
| ≥15pp | 1540 | 24% | 4.84 | -318.9u | -20.7% |
| ≥20pp | 1029 | 22% | 5.01 | -213.9u | -20.8% |

## Pe suprafete (Elo combinat, toate meciurile)

| Suprafata | Meciuri | Acuratete | Brier |
|---|---|---|---|
| necunoscuta | 2600 | 67.8% | 0.2041 |
| Clay | 1778 | 67.0% | 0.2088 |
| Hard | 1712 | 66.4% | 0.2121 |
| Indoors | 2037 | 65.9% | 0.2157 |

Brier: 0 = perfect, 0.25 = aruncarea monedei. Mai mic e mai bine.
