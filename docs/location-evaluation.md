# Location reconstruction evaluation

Synthetic GPS traces over real OpenStreetMap roads near Manguli. Development and held-out traces use different 500 m stretches and seeds. These are simulations, not road tests.

## Development

| Condition | Traces | Direction correct | Wrong | Withheld | Road wrong | Carriageway correct | Wrong | Withheld | Nearest-carriageway baseline wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NH-16, 5 m accuracy, 80 km/h | 200 | 195 | 0 | 5 | 0 | 164 | 0 | 36 | 3 |
| NH-16, 12 m accuracy, 80 km/h | 200 | 177 | 0 | 23 | 0 | 19 | 0 | 181 | 37 |
| NH-16, 25 m accuracy, 80 km/h | 200 | 153 | 0 | 47 | 0 | 0 | 0 | 200 | 67 |
| NH-16, 8 m accuracy, 25 km/h | 200 | 187 | 0 | 13 | 0 | 84 | 0 | 116 | 19 |

Parallel, link and crossing roads within 120 m of NH-16: 17 traces, 0 wrongly called NH-16, 17 withheld.

## Held-out

| Condition | Traces | Direction correct | Wrong | Withheld | Road wrong | Carriageway correct | Wrong | Withheld | Nearest-carriageway baseline wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NH-16, 5 m accuracy, 80 km/h | 200 | 200 | 0 | 0 | 0 | 172 | 0 | 28 | 5 |
| NH-16, 12 m accuracy, 80 km/h | 200 | 183 | 0 | 17 | 1 | 28 | 0 | 172 | 38 |
| NH-16, 25 m accuracy, 80 km/h | 200 | 160 | 0 | 40 | 0 | 0 | 0 | 200 | 76 |
| NH-16, 8 m accuracy, 25 km/h | 200 | 191 | 0 | 9 | 1 | 72 | 0 | 128 | 15 |

Parallel, link and crossing roads within 120 m of NH-16: 17 traces, 0 wrongly called NH-16, 17 withheld.

## Reading this table

- Withheld direction means no destination was stated. Some of those traces still carry a compass heading.
- Wrong counts only stated destinations or carriageways that contradict the generated route.
- The baseline picks whichever carriageway is nearest to the last fix and never abstains.
- Traces always follow the legal direction of travel. Wrong-way driving is not tested.
- With only 17 parallel-road traces, zero errors still allows a true error rate of roughly 18%.
