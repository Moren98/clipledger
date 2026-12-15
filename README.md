# ClipLedger

Track clipping campaign earnings without a spreadsheet.

Clipping platforms pay per campaign: a **CPM** (amount per 1,000 verified
views), often a **minimum** number of views before a clip earns anything, a
**cap** on what a single clip can earn, an **approval** step that can leave
clips pending or rejected, and **payouts** on fixed days of the month once a
minimum balance is reached. The headline CPM is never what you actually
earn. ClipLedger models all of that from a simple CSV, so you always know:

- what you have earned, and your **effective CPM** after caps, minimums and
  rejections;
- how much money caps took away, how much is stuck under the minimum, and
  how much is waiting on approval;
- which campaigns and platforms actually pay (share, effective CPM,
  median clip — not just the viral outlier);
- when the next payout lands and whether your balance clears the minimum;
- how many views and clips a monthly target really requires, at your real
  numbers, and the daily pace to get there by a deadline.

No runtime dependencies. Python 3.10+.

## Quick start

```bash
git clone <repo-url>
cd clipledger
pip install -e .
clipledger report examples/clips.csv --min-payout 60 --target 1500
```

Real output on the bundled example:

```text
Clips: 6 (5 earning, 1 capped, 1 below minimum)
Total views: 1,173,740 (average 195,623, median 138,000 per clip)
Total earnings: 571.20 USD (average 95.20 USD, median 82.80 USD per clip)
Effective CPM: 0.49 USD per 1,000 views
Lost to caps: 24.00 USD across 1 capped clip(s)
Left under the minimum: 0.26 USD across 1 clip(s)

By campaign:
  Infoproductor Vega: 205.60 USD (36.0%, 2 clips, 257,000 views, eff. CPM 0.80)
    ████████████████████████
  Streamer Luna: 200.00 USD (35.0%, 2 clips, 640,740 views, eff. CPM 0.31)
    ███████████████████████░
  Podcast Emprende: 165.60 USD (29.0%, 2 clips, 276,000 views, eff. CPM 0.60)
    ███████████████████░░░░░

By platform:
  tiktok: 478.40 USD (83.8%, 3 clips, 1,034,000 views, eff. CPM 0.46)
  youtube: 92.80 USD (16.2%, 2 clips, 139,000 views, eff. CPM 0.67)
  instagram: 0.00 USD (0.0%, 1 clips, 740 views, eff. CPM 0.00)

By month:
  2026-12: 571.20 USD (100.0%, 6 clips, 1,173,740 views, eff. CPM 0.49)

Top 5 clips:
  1. Momento viral del directo (Streamer Luna / tiktok): 200.00 USD from 640,000 views [capped]
  2. La historia del primer cliente (Infoproductor Vega / tiktok): 168.00 USD from 210,000 views
  ...
```

Note the story the numbers tell: the viral clip's campaign advertises
0.35 CPM but effectively pays 0.31 after the cap, while the smaller
campaign at 0.80 pays its full rate. That comparison is the point of the
tool.

## Commands

### `report` — the full picture, in the format you need

```bash
clipledger report clips.csv --min-payout 60 --target 1500
clipledger report clips.csv --format json                 # for scripts
clipledger report clips.csv --format markdown -o report.md
clipledger report clips.csv --format html -o report.html  # shareable, self-contained
clipledger report clips.csv --format csv                  # group summary for spreadsheets
clipledger report clips.csv --campaign "Streamer Luna" --platform tiktok
clipledger report clips.csv --since 2026-12-01 --until 2026-12-31 --top 10
```

Filters (`--campaign`, `--platform`, `--status`, `--since`, `--until`) work
on `report`, `payouts`, `export` and `forecast --csv`.

### `forecast` — what a target actually takes

Before joining a campaign, from the advertised terms:

```bash
$ clipledger forecast --target 1500 --cpm 0.60 --average-views 50000
Target: 1,500.00 USD (0.00 earned, 1,500.00 to go) at CPM 0.60
Verified views needed: 2,500,000
Clips needed at 50,000 views each (average): 50
```

Or from your own ledger, using your effective CPM and median clip (the
median keeps one viral clip from lying to you), with a deadline:

```bash
$ clipledger forecast --target 1500 --csv examples/clips.csv --use-median \
      --deadline 2027-01-15
Target: 1,500.00 USD (571.20 earned, 928.80 to go) at CPM 0.49
Verified views needed: 1,908,561
Clips needed at 138,000 views each (median): 14
Deadline 2027-01-15 (31 days): 61,566 views/day, 0.5 clips/day
```

### `payouts` — simulate the payout calendar

Replays your earnings by publish date against the payout days and minimum
balance, so carry-over is visible instead of surprising:

```bash
$ clipledger payouts examples/clips.csv --min-payout 60
Earnings in ledger: 571.20 USD
Payout days: 1, 15 of each month; minimum 60.00 USD

Simulated payouts from publish dates:
  2026-12-15: 571.20 USD
  total paid out: 571.20 USD
Pending balance carried over: 0.00 USD
```

`--payout-days 1` or `--payout-days 5,20` for other platforms;
`--format json` for scripts.

### `export` and `validate`

```bash
clipledger export clips.csv -o enriched.csv   # adds earnings, eff. CPM, capped, ...
clipledger validate clips.csv                 # parse check + warnings about gaps
```

`validate` warns about duplicates, missing dates, zero views/CPM and caps
set below what the minimum already earns. Duplicate rows are an error by
default in the other commands (`--duplicates skip|keep` to change that).

## CSV format

```csv
title,campaign,platform,views,cpm,min_views,cap,published,status,url
La frase que lo cambia todo,Podcast Emprende,tiktok,184000,0.60,1000,300,2026-12-01,approved,
```

| Column      | Required | Notes                                            |
| ----------- | -------- | ------------------------------------------------ |
| `title`     | yes      |                                                  |
| `campaign`  | yes      |                                                  |
| `platform`  | yes      | tiktok, youtube, instagram, ...                  |
| `views`     | yes      | verified views                                   |
| `cpm`       | yes      | amount per 1,000 verified views                  |
| `min_views` | no       | below this the clip earns nothing                |
| `cap`       | no       | maximum one clip can earn                        |
| `published` | no       | `YYYY-MM-DD` (also `DD/MM/YYYY`)                 |
| `status`    | no       | `approved` (default), `pending`, `rejected`      |
| `url`       | no       | link to the clip                                 |

The importer is built for real spreadsheets, in English or Spanish:

- Spanish headers work (`título;campaña;plataforma;visitas;...`, see
  [examples/clips-es.csv](examples/clips-es.csv) — same data, same result);
- comma, semicolon and tab delimiters are detected automatically;
- numbers accept `184,000`, `184.000`, `0,60`, `1.234,56`, `$250`, `50k`;
- unknown extra columns are ignored; blank lines are tolerated;
- invalid rows are all reported at once, with line numbers, instead of
  failing on the first one.

## Library use

```python
from clipledger import load_clips, summarize, group_stats, plan_target

clips = load_clips("clips.csv", duplicates="error")
summary = summarize(clips)
print(summary.total_earnings, round(summary.effective_cpm, 2))
print(summary.lost_to_cap, summary.pending_earnings)

for campaign in group_stats(clips, "campaign"):
    print(campaign.name, campaign.earnings, round(campaign.effective_cpm, 2))

plan = plan_target(1500, cpm=summary.effective_cpm,
                   average_views=summary.median_views,
                   current=summary.total_earnings)
print(plan.views_needed, plan.clips_needed)
```

## Development

```bash
pip install -e ".[dev]"
pytest
```

The suite covers earnings rules, caps/minimums/approval states, the
English/Spanish CSV importer, grouping, payout simulation, target
planning, every report format and the CLI end to end. CI runs it on
Python 3.10–3.13.

## Why

Creator-economy earnings are usually tracked in fragile spreadsheets where
caps, minimums and payout thresholds quietly eat the headline CPM.
ClipLedger is a small, auditable tool that makes the real numbers visible:
effective CPM after caps, clips that earned nothing, money waiting on
approval, and the volume a monthly target actually requires. It is young
software (see [CHANGELOG.md](CHANGELOG.md)); the roadmap in
[ROADMAP.md](ROADMAP.md) lists what is deliberately not modeled yet.
Contributions welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) — real
campaign rules with an anonymized example are the most valuable input.

## License

MIT. See [LICENSE](LICENSE).

---

## En español

ClipLedger lleva las cuentas del clipping sin hoja de cálculo: CPM por
campaña, mínimo de visitas para cobrar, tope por clip, estados de
aprobación (aprobado/pendiente/rechazado) y ciclos de pago (días 1 y 15,
con saldo mínimo, configurables). Desde un CSV simple te dice cuánto
llevas ganado, cuál es tu **CPM efectivo real** tras topes y mínimos,
cuánto te han quitado los topes, qué campaña paga de verdad mejor y
cuántas visitas y clips te faltan para un objetivo mensual, con el ritmo
diario si pones fecha límite.

El importador acepta tu hoja tal cual: cabeceras en español
(`título;campaña;plataforma;visitas;cpm;mínimo_visitas;tope;fecha;estado`),
punto y coma, coma decimal y fechas `DD/MM/AAAA`. Mira
[examples/clips-es.csv](examples/clips-es.csv): es el mismo ejemplo y da
el mismo resultado.

```bash
pip install -e .
clipledger report examples/clips-es.csv --min-payout 60 --target 1500
clipledger payouts examples/clips-es.csv --min-payout 60
clipledger forecast --target 1500 --csv examples/clips-es.csv --use-median
clipledger report examples/clips-es.csv --format html -o informe.html
```

Ejemplo de la cuenta que importa: a 0,60 de CPM, ganar 1.500 al mes exige
2,5 millones de visitas verificadas; con clips de 50.000 visitas de media
son 50 clips, y con clips de 10.000 son 250. ClipLedger hace esa cuenta con
tus datos reales, no con la promesa de la campaña.
