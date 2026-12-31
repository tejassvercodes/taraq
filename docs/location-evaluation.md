# How well TARAQ works out the direction of travel

Made-up GPS traces over real OpenStreetMap roads near Manguli. These are simulations, not road tests. The limits were chosen on the development routes. The held-out routes use other stretches of road and other random numbers. `LocationEvaluationTest.kt` makes these tables and fails if a held-out direction is wrong or fewer than 720 of the 800 ordinary drives are right.

Two simple rules are shown for comparison. Both always answer with a side of NH-16 and never say "unknown".

- **Nearest side:** the side of NH-16 closest to the last position.
- **Heading:** the side of NH-16 whose legal direction fits the car's heading best.

## Held-out: ordinary drives on NH-16

| Route | Traces | TARAQ right | TARAQ wrong | TARAQ says unknown | Nearest-side rule wrong | Heading rule wrong | Road wrong | Carriageway right | Carriageway wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NH-16, 5 m accuracy, 80 km/h | 200 | 200 | 0 | 0 | 5 | 0 | 0 | 172 | 0 |
| NH-16, 12 m accuracy, 80 km/h | 200 | 183 | 0 | 17 | 38 | 0 | 1 | 28 | 0 |
| NH-16, 25 m accuracy, 80 km/h | 200 | 160 | 0 | 40 | 76 | 0 | 0 | 0 | 0 |
| NH-16, 8 m accuracy, 25 km/h | 200 | 191 | 0 | 9 | 15 | 0 | 1 | 72 | 0 |

## Held-out: routes chosen to be hard

| Route | Traces | TARAQ right | TARAQ wrong | TARAQ says unknown | Nearest-side rule wrong | Heading rule wrong | Road wrong | Carriageway right | Carriageway wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Unmapped service road 35 m beside NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| Mapped roads ending within 120 m of NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| Roads crossing or meeting NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| U-turn within the last 30 s | 100 | 97 | 0 | 3 | 8 | 0 | 0 | 42 | 0 |
| Driving the wrong way | 100 | 45 | 0 | 55 | 90 | 0 | 0 | 0 | 0 |
| GPS drifted 30 m, reported as 8 m | 100 | 0 | 0 | 100 | 44 | 0 | 0 | 0 | 0 |

## What this shows

- **On NH-16 the heading rule is better than TARAQ.** It was right on all 800 ordinary drives. TARAQ was right on 734 and said "unknown" on 66.
- **Off NH-16 the heading rule cannot be right,** because it always names the highway. TARAQ named no highway direction on any of the 300 traces on service, nearby and crossing roads.
- That is the reason for the extra work: a dispatcher should not be told "NH-16 towards Cuttack" about a crash on a village road.
- On the 100 wrong-way drives TARAQ gave the car's real direction 45 times and said "unknown" 55 times. It never named a wrong side.
- When GPS drifted 30 m but claimed 8 m accuracy, TARAQ always said "unknown".
- "Unknown" includes traces where only a compass heading is given.
- No wrong answers in 100 traces of one kind still allows a true error rate of up to about 3% for that kind.
- Real drives are still needed. [How to record one](../android/app/src/test/resources/drives/README.md).

## Development: ordinary drives on NH-16

| Route | Traces | TARAQ right | TARAQ wrong | TARAQ says unknown | Nearest-side rule wrong | Heading rule wrong | Road wrong | Carriageway right | Carriageway wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NH-16, 5 m accuracy, 80 km/h | 200 | 195 | 0 | 5 | 3 | 0 | 0 | 164 | 0 |
| NH-16, 12 m accuracy, 80 km/h | 200 | 177 | 0 | 23 | 37 | 0 | 0 | 19 | 0 |
| NH-16, 25 m accuracy, 80 km/h | 200 | 153 | 0 | 47 | 67 | 0 | 0 | 0 | 0 |
| NH-16, 8 m accuracy, 25 km/h | 200 | 187 | 0 | 13 | 19 | 0 | 0 | 84 | 0 |

## Development: routes chosen to be hard

| Route | Traces | TARAQ right | TARAQ wrong | TARAQ says unknown | Nearest-side rule wrong | Heading rule wrong | Road wrong | Carriageway right | Carriageway wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Unmapped service road 35 m beside NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| Mapped roads ending within 120 m of NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| Roads crossing or meeting NH-16 | 100 | 0 | 0 | 100 | 100 | 100 | 0 | 0 | 0 |
| U-turn within the last 30 s | 100 | 94 | 0 | 6 | 9 | 0 | 0 | 36 | 0 |
| Driving the wrong way | 100 | 46 | 0 | 54 | 90 | 0 | 0 | 0 | 0 |
| GPS drifted 30 m, reported as 8 m | 100 | 0 | 0 | 100 | 53 | 0 | 1 | 0 | 0 |
