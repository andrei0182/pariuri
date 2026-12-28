# Elo pe suprafata — backtest 2026-11-28 … 2026-12-27

Istoric folosit: **91599** meciuri (2026-03-26 … 2026-12-27). Ratingurile se construiesc pe tot istoricul; se evalueaza doar meciurile de la 2026-11-28, fiecare prezis inainte de update.

## Cat de bine prezice

| Varianta | Meciuri | Acuratete | Brier ↓ | Log-loss ↓ |
|---|---|---|---|---|
| Elo general (toate) | 3866 | 66.0% | 0.2097 | 0.6056 |
| Elo suprafata (toate) | 3866 | 61.3% | 0.2274 | 0.6448 |
| Elo combinat (toate) | 3866 | 65.6% | 0.2142 | 0.6160 |
| Piata — doar etalon (toate) | 3866 | 73.5% | 0.1723 | 0.5187 |
| Elo general (ambii cu ≥10 meciuri in istoric) | 2832 | 65.8% | 0.2104 | 0.6069 |
| Elo suprafata (ambii cu ≥10 meciuri in istoric) | 2832 | 61.3% | 0.2289 | 0.6484 |
| Elo combinat (ambii cu ≥10 meciuri in istoric) | 2832 | 65.5% | 0.2149 | 0.6176 |
| Piata — doar etalon (ambii cu ≥10 meciuri in istoric) | 2832 | 72.7% | 0.1763 | 0.5282 |

## Calibrare Elo combinat (ambii cu ≥10 meciuri)

| Interval | Meciuri | Elo estima | Favoritul Elo a castigat |
|---|---|---|---|
| 50-60% | 1541 | 54.9% | 56.1% |
| 60-70% | 1227 | 64.7% | 67.3% |
| 70-80% | 786 | 74.6% | 76.2% |
| 80-90% | 376 | 84.1% | 87.5% |
| 90-100% | 73 | 93.0% | 94.5% |

## Simulare de pariere la cotele reale (ambii cu ≥10 meciuri)

Pariu de 1 unitate pe jucatorul la care Elo combinat da cu cel putin X puncte peste piata.

| Prag | Pariuri | Castigate | Cota medie | Profit | ROI |
|---|---|---|---|---|---|
| ≥5pp | 2213 | 29% | 4.44 | -335.2u | -15.1% |
| ≥10pp | 1663 | 26% | 4.69 | -295.2u | -17.8% |
| ≥15pp | 1192 | 23% | 4.87 | -261.1u | -21.9% |
| ≥20pp | 808 | 21% | 5.03 | -171.3u | -21.2% |

## Pe suprafete (Elo combinat, toate meciurile)

| Suprafata | Meciuri | Acuratete | Brier |
|---|---|---|---|
| necunoscuta | 2295 | 66.3% | 0.2090 |
| Clay | 1499 | 65.9% | 0.2119 |
| Hard | 1218 | 65.8% | 0.2108 |
| Indoors | 1658 | 65.5% | 0.2181 |

Brier: 0 = perfect, 0.25 = aruncarea monedei. Mai mic e mai bine.
