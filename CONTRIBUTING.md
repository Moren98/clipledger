# Contributing to ClipLedger

Thanks for helping. ClipLedger stays small on purpose: standard library
only, no runtime dependencies, and every earnings rule covered by a test.

## Setup

```bash
git clone <your-fork-url>
cd clipledger
pip install -e ".[dev]"
pytest
```

Try the bundled examples (English and Spanish, same data):

```bash
clipledger report examples/clips.csv --min-payout 60 --target 1500
clipledger report examples/clips-es.csv --format html -o /tmp/report.html
```

## Guidelines

- Open an issue before a large change so we can agree on scope.
- Add or update tests for any change to earnings, caps, minimums,
  approval states or payouts.
- Keep CSV compatibility: new columns must be optional, and both the
  English and Spanish header spellings must keep working.
- Real campaign examples are gold. If a platform has a rule ClipLedger
  does not model yet (budget exhaustion, view windows, tiered CPM),
  open an issue with the rule and a small anonymized CSV that shows it.

## Pull requests

- One topic per PR, with a short description of the rule or fix.
- `pytest` green locally; CI runs the same suite on Python 3.10–3.13.
