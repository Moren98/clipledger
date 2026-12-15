# Changelog

## 0.2.0 — 2026-12-15

- Approval states per clip (`approved` / `pending` / `rejected`, also
  `aprobado` / `pendiente` / `rechazado`): pending money is reported
  separately instead of inflating earnings.
- Money leaks quantified: lost to caps, left under the view minimum,
  waiting on approval.
- Forgiving CSV import for real spreadsheets: English and Spanish
  headers, comma/semicolon/tab delimiters, decimal commas and thousand
  separators (`184.000`, `0,60`, `1.234,56`, `50k`), `DD/MM/YYYY` dates,
  optional `status` and `url` columns, unknown columns ignored.
- Validation that reports every bad row with its line number at once;
  duplicate detection (`--duplicates error|skip|keep`, error by default
  in the CLI); new `clipledger validate` command with gap warnings.
- Reports in text (with an ASCII campaign chart), JSON, Markdown,
  self-contained HTML and summary CSV; campaign/platform/month
  breakdown with earnings share, effective CPM, average and median clip;
  top-clips list; filters by campaign, platform, status and date range.
- `clipledger payouts`: simulate the payout calendar (configurable days
  and minimum balance) against publish dates, with carry-over.
- `clipledger forecast` can derive effective CPM and average/median
  views from your own ledger (`--csv`, `--use-median`), and reports the
  daily pace a deadline demands.
- `clipledger export`: ledger back out as CSV enriched with computed
  earnings, effective CPM and cap/minimum flags.
- Test suite grown to 52 tests covering the importer, grouping, payout
  simulation, target planning, all report formats and the CLI.

## 0.1.0 — 2026-12-13

- First release.
- CSV import with campaign CPM, minimum views and per-clip caps.
- `clipledger report`: totals, effective CPM, per-campaign and per-platform
  breakdown, payout readiness and distance to a monthly target.
- `clipledger forecast`: verified views and clips needed for a target.
- Test suite covering earnings rules, caps, minimums and payout dates.
