"""Command line interface for ClipLedger.

Subcommands:
  report    earnings summary (text / JSON / Markdown / HTML / CSV)
  forecast  views and clips needed to reach a target, with daily pace
  payouts   payout calendar simulation against your real earnings
  export    the ledger back out as CSV, enriched with computed earnings
  validate  check a CSV and warn about gaps that distort the numbers
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .core import (
    Clip,
    filter_clips,
    forecast_payout,
    load_clips,
    parse_payout_days,
    plan_target,
    simulate_payouts,
    summarize,
    validate_clips,
)
from .report import FORMATS, ReportOptions, render_clips_csv, render_report


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"invalid date {value!r} (use YYYY-MM-DD)"
        ) from None


def _load_filtered(args: argparse.Namespace) -> list[Clip]:
    clips = load_clips(args.csv, duplicates=args.duplicates)
    filtered = filter_clips(
        clips,
        campaigns=args.campaign or None,
        platforms=args.platform or None,
        statuses=args.status or None,
        since=args.since,
        until=args.until,
    )
    if not filtered:
        raise ValueError("no clips match the given filters")
    return filtered


def _emit(text: str, output: str | None) -> int:
    if output:
        Path(output).write_text(text if text.endswith("\n") else text + "\n",
                                 encoding="utf-8")
        print(f"Wrote {output}")
    else:
        print(text)
    return 0


def _report(args: argparse.Namespace) -> int:
    clips = _load_filtered(args)
    options = ReportOptions(
        currency=args.currency,
        min_payout=args.min_payout,
        target=args.target,
        payout_days=parse_payout_days(args.payout_days),
        today=args.today,
        top=args.top,
    )
    return _emit(render_report(clips, args.format, options), args.output)


def _forecast(args: argparse.Namespace) -> int:
    cpm = args.cpm
    average_views = args.average_views
    current = args.current
    if args.csv:
        clips = _load_filtered(args)
        summary = summarize(clips)
        if not cpm:
            cpm = summary.effective_cpm
            if cpm <= 0:
                raise ValueError(
                    "effective CPM of the CSV is 0; pass --cpm explicitly"
                )
        if not average_views:
            average_views = (
                summary.median_views if args.use_median else summary.average_views
            )
        if not current:
            current = summary.total_earnings
    if not cpm:
        raise ValueError("pass --cpm or --csv so the CPM can be derived")
    plan = plan_target(
        args.target,
        cpm,
        average_views=average_views,
        current=current,
        deadline=args.deadline,
        today=args.today,
    )
    currency = args.currency
    if plan.reached:
        print(f"Target {args.target:,.2f} {currency} already reached "
              f"({current:,.2f} {currency} earned).")
        return 0
    print(f"Target: {args.target:,.2f} {currency} "
          f"({current:,.2f} earned, {plan.remaining:,.2f} to go) at CPM {cpm:.2f}")
    print(f"Verified views needed: {plan.views_needed:,}")
    if average_views:
        label = "median" if args.use_median and args.csv else "average"
        print(f"Clips needed at {average_views:,.0f} views each ({label}): "
              f"{plan.clips_needed}")
    if plan.days:
        print(f"Deadline {args.deadline.isoformat()} ({plan.days} days): "
              f"{plan.views_per_day:,.0f} views/day"
              + (f", {plan.clips_per_day:.1f} clips/day" if plan.clips_per_day else ""))
    if args.clips_per_day and plan.clips_needed:
        days = plan.clips_needed / args.clips_per_day
        print(f"At {args.clips_per_day:g} clips/day that is about {days:.0f} days "
              f"of posting.")
    return 0


def _payouts(args: argparse.Namespace) -> int:
    clips = _load_filtered(args)
    summary = summarize(clips)
    payout_days = parse_payout_days(args.payout_days)
    today = args.today or date.today()
    forecast = forecast_payout(
        summary.total_earnings, args.min_payout, today, payout_days
    )
    simulation = simulate_payouts(clips, args.min_payout, payout_days, today)
    if args.format == "json":
        payload = {
            "currency": args.currency,
            "total_earnings": summary.total_earnings,
            "min_payout": args.min_payout,
            "payout_days": list(payout_days),
            "ready": forecast.ready,
            "shortfall": forecast.shortfall,
            "next_payout_date": forecast.next_date.isoformat(),
            "upcoming_dates": [d.isoformat() for d in forecast.upcoming_dates],
            "simulated_events": [
                {"date": event.date.isoformat(), "amount": event.amount}
                for event in simulation.events
            ],
            "simulated_total_paid": simulation.total_paid,
            "pending_balance": simulation.pending_balance,
            "pending_approval": summary.pending_earnings,
        }
        return _emit(json.dumps(payload, indent=2, ensure_ascii=False), args.output)
    currency = args.currency
    lines = [
        f"Earnings in ledger: {summary.total_earnings:,.2f} {currency}",
        f"Payout days: {', '.join(str(day) for day in payout_days)} of each month; "
        f"minimum {args.min_payout:,.2f} {currency}",
    ]
    if simulation.events:
        lines.append("\nSimulated payouts from publish dates:")
        for event in simulation.events:
            lines.append(f"  {event.date.isoformat()}: {event.amount:,.2f} {currency}")
        lines.append(f"  total paid out: {simulation.total_paid:,.2f} {currency}")
    lines.append(f"Pending balance carried over: "
                 f"{simulation.pending_balance:,.2f} {currency}")
    if summary.pending_earnings:
        lines.append(f"Waiting on clip approval: "
                     f"{summary.pending_earnings:,.2f} {currency}")
    if forecast.ready:
        lines.append(f"Balance reaches the minimum; next payout date "
                     f"{forecast.next_date.isoformat()}.")
    else:
        lines.append(
            f"{forecast.shortfall:,.2f} {currency} short of the minimum; "
            f"next payout dates: "
            + ", ".join(d.isoformat() for d in forecast.upcoming_dates)
        )
    return _emit("\n".join(lines), args.output)


def _export(args: argparse.Namespace) -> int:
    clips = _load_filtered(args)
    return _emit(render_clips_csv(clips).rstrip("\n"), args.output)


def _validate(args: argparse.Namespace) -> int:
    clips = load_clips(args.csv, duplicates="keep")
    summary = summarize(clips)
    warnings = validate_clips(clips)
    print(f"OK: {summary.clips} clips parsed "
          f"({summary.total_views:,} views, "
          f"{summary.total_earnings:,.2f} {args.currency} earned, "
          f"effective CPM {summary.effective_cpm:.2f})")
    for warning in warnings:
        print(f"warning: {warning}")
    if warnings and args.strict:
        return 1
    return 0


def _add_csv_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("csv", help="CSV file of clips (English or Spanish headers)")
    parser.add_argument(
        "--duplicates", choices=("error", "skip", "keep"), default="error",
        help="what to do with duplicate rows (default: error)",
    )


def _add_filter_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--campaign", action="append", metavar="NAME",
                        help="only this campaign (repeatable)")
    parser.add_argument("--platform", action="append", metavar="NAME",
                        help="only this platform (repeatable)")
    parser.add_argument("--status", action="append",
                        choices=("approved", "pending", "rejected"),
                        help="only clips with this status (repeatable)")
    parser.add_argument("--since", type=_date_arg, metavar="YYYY-MM-DD",
                        help="only clips published on/after this date")
    parser.add_argument("--until", type=_date_arg, metavar="YYYY-MM-DD",
                        help="only clips published on/before this date")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clipledger",
        description="Track clipping campaign earnings: CPM, minimums, caps, "
                    "approval states and payout cycles, from a simple CSV.",
        epilog="Example: clipledger report clips.csv --min-payout 60 "
               "--target 1500 --format markdown -o report.md",
    )
    parser.add_argument("--version", action="version",
                        version=f"clipledger {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    report = subparsers.add_parser(
        "report", help="earnings summary with campaign/platform/month breakdown"
    )
    _add_csv_args(report)
    _add_filter_args(report)
    report.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    report.add_argument("--output", "-o", metavar="FILE",
                        help="write to FILE instead of stdout")
    report.add_argument("--currency", default="USD",
                        help="currency label (default: USD)")
    report.add_argument("--min-payout", type=float, default=0.0,
                        help="minimum balance for a payout")
    report.add_argument("--payout-days", default="1,15", metavar="D,D",
                        help="payout days of the month (default: 1,15)")
    report.add_argument("--target", type=float, default=0.0,
                        help="earnings target to measure distance to")
    report.add_argument("--top", type=int, default=5, metavar="N",
                        help="how many top clips to list (default: 5, 0 hides)")
    report.add_argument("--today", type=_date_arg, metavar="YYYY-MM-DD",
                        help="pretend today is this date (for payout dates)")
    report.set_defaults(func=_report)

    forecast = subparsers.add_parser(
        "forecast", help="views/clips needed to reach a target, with daily pace"
    )
    forecast.add_argument("--target", type=float, required=True,
                          help="earnings target")
    forecast.add_argument("--cpm", type=float, default=0.0,
                          help="CPM to plan with (or derive it from --csv)")
    forecast.add_argument("--csv", metavar="FILE",
                          help="derive effective CPM, average views and current "
                               "earnings from this ledger")
    forecast.add_argument("--average-views", type=float, default=0.0,
                          help="expected views per clip")
    forecast.add_argument("--use-median", action="store_true",
                          help="with --csv, plan with median views per clip "
                               "instead of the average (less viral-skewed)")
    forecast.add_argument("--current", type=float, default=0.0,
                          help="earnings already in hand")
    forecast.add_argument("--deadline", type=_date_arg, metavar="YYYY-MM-DD",
                          help="date the target must be reached by")
    forecast.add_argument("--clips-per-day", type=float, default=0.0,
                          help="posting pace, to estimate days needed")
    forecast.add_argument("--currency", default="USD")
    forecast.add_argument("--today", type=_date_arg, metavar="YYYY-MM-DD")
    forecast.add_argument("--duplicates", choices=("error", "skip", "keep"),
                          default="error")
    _add_filter_args(forecast)
    forecast.set_defaults(func=_forecast)

    payouts = subparsers.add_parser(
        "payouts", help="simulate the payout calendar against your earnings"
    )
    _add_csv_args(payouts)
    _add_filter_args(payouts)
    payouts.add_argument("--min-payout", type=float, default=0.0,
                         help="minimum balance for a payout")
    payouts.add_argument("--payout-days", default="1,15", metavar="D,D",
                         help="payout days of the month (default: 1,15)")
    payouts.add_argument("--currency", default="USD")
    payouts.add_argument("--format", choices=("text", "json"), default="text")
    payouts.add_argument("--output", "-o", metavar="FILE")
    payouts.add_argument("--today", type=_date_arg, metavar="YYYY-MM-DD")
    payouts.set_defaults(func=_payouts)

    export = subparsers.add_parser(
        "export", help="ledger back out as CSV with computed earnings per clip"
    )
    _add_csv_args(export)
    _add_filter_args(export)
    export.add_argument("--output", "-o", metavar="FILE",
                        help="write to FILE instead of stdout")
    export.set_defaults(func=_export)

    validate = subparsers.add_parser(
        "validate", help="check a CSV parses and warn about gaps"
    )
    validate.add_argument("csv", help="CSV file of clips")
    validate.add_argument("--currency", default="USD")
    validate.add_argument("--strict", action="store_true",
                          help="exit 1 when there are warnings")
    validate.set_defaults(func=_validate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
