"""Report rendering for ClipLedger: text, JSON, Markdown, HTML and CSV.

Everything here is standard library only. The HTML report is a single
self-contained file (inline CSS, no scripts, no external assets) so it
can be shared as-is.
"""

from __future__ import annotations

import csv
import html
import io
import json
from dataclasses import dataclass
from datetime import date

from .core import (
    Clip,
    GroupStats,
    forecast_payout,
    group_stats,
    plan_target,
    simulate_payouts,
    summarize,
    top_clips,
)

FORMATS = ("text", "json", "markdown", "html", "csv")


@dataclass
class ReportOptions:
    currency: str = "USD"
    min_payout: float = 0.0
    target: float = 0.0
    payout_days: tuple[int, ...] = (1, 15)
    today: date | None = None
    top: int = 5


def _money(amount: float, currency: str) -> str:
    return f"{amount:,.2f} {currency}"


def _bar(value: float, maximum: float, width: int = 24) -> str:
    if maximum <= 0:
        return "░" * width
    filled = round(width * value / maximum)
    return "█" * filled + "░" * (width - filled)


def report_data(clips: list[Clip], options: ReportOptions) -> dict:
    """The whole report as plain data (this is what `--format json` prints)."""
    summary = summarize(clips)
    today = options.today or date.today()

    def groups(by: str) -> list[dict]:
        return [
            {
                "name": group.name,
                "clips": group.clips,
                "earning_clips": group.earning_clips,
                "capped_clips": group.capped_clips,
                "below_minimum_clips": group.below_minimum_clips,
                "views": group.views,
                "earnings": group.earnings,
                "share_pct": round(group.share * 100, 1),
                "effective_cpm": round(group.effective_cpm, 4),
                "average_views": round(group.average_views),
                "median_views": group.median_views,
                "average_earnings": round(group.average_earnings, 2),
                "best_clip": group.best_clip,
            }
            for group in group_stats(clips, by)
        ]

    payout = forecast_payout(
        summary.total_earnings, options.min_payout, today, options.payout_days
    )
    simulation = simulate_payouts(
        clips, options.min_payout, options.payout_days, today
    )
    data: dict = {
        "currency": options.currency,
        "generated_on": today.isoformat(),
        "totals": {
            "clips": summary.clips,
            "earning_clips": summary.earning_clips,
            "capped_clips": summary.capped_clips,
            "below_minimum_clips": summary.below_minimum_clips,
            "pending_clips": summary.pending_clips,
            "rejected_clips": summary.rejected_clips,
            "views": summary.total_views,
            "earnings": summary.total_earnings,
            "pending_earnings": summary.pending_earnings,
            "effective_cpm": round(summary.effective_cpm, 4),
            "average_views": round(summary.average_views),
            "median_views": summary.median_views,
            "average_earnings": round(summary.average_earnings, 2),
            "median_earnings": summary.median_earnings,
            "lost_to_cap": summary.lost_to_cap,
            "lost_to_minimum": summary.lost_to_minimum,
        },
        "by_campaign": groups("campaign"),
        "by_platform": groups("platform"),
        "by_month": groups("month"),
        "top_clips": [
            {
                "title": clip.title,
                "campaign": clip.campaign,
                "platform": clip.platform,
                "views": clip.views,
                "earnings": clip.earnings,
                "effective_cpm": round(clip.effective_cpm, 4),
                "capped": clip.capped,
                "status": clip.status,
                "published": clip.published.isoformat() if clip.published else None,
            }
            for clip in top_clips(clips, options.top)
        ],
        "payout": {
            "balance": payout.balance,
            "min_payout": payout.min_payout,
            "ready": payout.ready,
            "shortfall": payout.shortfall,
            "next_date": payout.next_date.isoformat(),
            "upcoming_dates": [d.isoformat() for d in payout.upcoming_dates],
            "simulated_total_paid": simulation.total_paid,
            "simulated_pending_balance": simulation.pending_balance,
            "simulated_events": [
                {"date": event.date.isoformat(), "amount": event.amount}
                for event in simulation.events
            ],
        },
    }
    if options.target:
        plan = plan_target(
            options.target,
            summary.effective_cpm,
            average_views=summary.average_views,
            current=summary.total_earnings,
            today=today,
        ) if summary.effective_cpm > 0 else None
        data["target"] = {
            "target": options.target,
            "remaining": round(max(options.target - summary.total_earnings, 0.0), 2),
            "views_needed_at_effective_cpm": plan.views_needed if plan else None,
            "clips_needed_at_average": plan.clips_needed if plan else None,
        }
    return data


def render_json(clips: list[Clip], options: ReportOptions) -> str:
    return json.dumps(report_data(clips, options), indent=2, ensure_ascii=False)


def _group_lines(groups: list[GroupStats], currency: str, chart: bool) -> list[str]:
    maximum = max((group.earnings for group in groups), default=0.0)
    lines = []
    for group in groups:
        line = (
            f"  {group.name}: {_money(group.earnings, currency)} "
            f"({group.share * 100:.1f}%, {group.clips} clips, "
            f"{group.views:,} views, eff. CPM {group.effective_cpm:.2f})"
        )
        if chart:
            line += f"\n    {_bar(group.earnings, maximum)}"
        lines.append(line)
    return lines


def render_text(clips: list[Clip], options: ReportOptions) -> str:
    summary = summarize(clips)
    currency = options.currency
    today = options.today or date.today()
    lines = [
        f"Clips: {summary.clips} ({summary.earning_clips} earning, "
        f"{summary.capped_clips} capped, "
        f"{summary.below_minimum_clips} below minimum"
        + (f", {summary.pending_clips} pending" if summary.pending_clips else "")
        + (f", {summary.rejected_clips} rejected" if summary.rejected_clips else "")
        + ")",
        f"Total views: {summary.total_views:,} "
        f"(average {summary.average_views:,.0f}, median {summary.median_views:,.0f} per clip)",
        f"Total earnings: {_money(summary.total_earnings, currency)} "
        f"(average {_money(summary.average_earnings, currency)}, "
        f"median {_money(summary.median_earnings, currency)} per clip)",
        f"Effective CPM: {summary.effective_cpm:.2f} {currency} per 1,000 views",
    ]
    if summary.pending_earnings:
        lines.append(
            f"Pending approval: {_money(summary.pending_earnings, currency)}"
        )
    if summary.lost_to_cap:
        lines.append(
            f"Lost to caps: {_money(summary.lost_to_cap, currency)} "
            f"across {summary.capped_clips} capped clip(s)"
        )
    if summary.lost_to_minimum:
        lines.append(
            f"Left under the minimum: {_money(summary.lost_to_minimum, currency)} "
            f"across {summary.below_minimum_clips} clip(s)"
        )
    for title, by, chart in (
        ("By campaign", "campaign", True),
        ("By platform", "platform", False),
        ("By month", "month", False),
    ):
        groups = group_stats(clips, by)
        if groups:
            lines.append(f"\n{title}:")
            lines.extend(_group_lines(groups, currency, chart))
    best = top_clips(clips, options.top)
    if best and options.top > 0:
        lines.append(f"\nTop {len(best)} clips:")
        for rank, clip in enumerate(best, 1):
            flag = " [capped]" if clip.capped else ""
            lines.append(
                f"  {rank}. {clip.title} ({clip.campaign} / {clip.platform}): "
                f"{_money(clip.earnings, currency)} from {clip.views:,} views{flag}"
            )
    if options.min_payout:
        payout = forecast_payout(
            summary.total_earnings, options.min_payout, today, options.payout_days
        )
        if payout.ready:
            status = "ready"
        else:
            status = (
                f"{_money(payout.shortfall, currency)} short of the "
                f"{_money(options.min_payout, currency)} minimum"
            )
        lines.append(
            f"\nPayout: {status}; next payout date {payout.next_date.isoformat()}"
        )
    if options.target:
        remaining = max(options.target - summary.total_earnings, 0.0)
        lines.append(
            f"\nTarget {_money(options.target, currency)}: "
            f"{_money(remaining, currency)} to go"
        )
        if remaining and summary.effective_cpm > 0:
            plan = plan_target(
                options.target,
                summary.effective_cpm,
                average_views=summary.average_views,
                current=summary.total_earnings,
                today=today,
            )
            lines.append(
                f"At your effective CPM that is about {plan.views_needed:,} more views"
            )
            if plan.clips_needed:
                lines.append(
                    f"or about {plan.clips_needed} more clips at your current average"
                )
    return "\n".join(lines)


def _md_cell(value: object) -> str:
    return str(value).replace("|", "\\|")


def _md_table(headers: list[str], rows: list[list[object]]) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend(
        "| " + " | ".join(_md_cell(cell) for cell in row) + " |" for row in rows
    )
    return lines


def render_markdown(clips: list[Clip], options: ReportOptions) -> str:
    data = report_data(clips, options)
    totals = data["totals"]
    currency = options.currency
    lines = [
        "# ClipLedger report",
        "",
        f"- Clips: {totals['clips']} ({totals['earning_clips']} earning, "
        f"{totals['capped_clips']} capped, "
        f"{totals['below_minimum_clips']} below minimum)",
        f"- Views: {totals['views']:,} "
        f"(average {totals['average_views']:,}, median {totals['median_views']:,.0f})",
        f"- Earnings: {_money(totals['earnings'], currency)}",
        f"- Effective CPM: {totals['effective_cpm']:.2f} {currency} / 1,000 views",
    ]
    if totals["lost_to_cap"]:
        lines.append(f"- Lost to caps: {_money(totals['lost_to_cap'], currency)}")
    if totals["pending_earnings"]:
        lines.append(
            f"- Pending approval: {_money(totals['pending_earnings'], currency)}"
        )
    for title, key in (
        ("By campaign", "by_campaign"),
        ("By platform", "by_platform"),
        ("By month", "by_month"),
    ):
        if not data[key]:
            continue
        lines += ["", f"## {title}", ""]
        lines += _md_table(
            ["Name", "Clips", "Views", f"Earnings ({currency})", "Share", "Eff. CPM"],
            [
                [
                    group["name"], group["clips"], f"{group['views']:,}",
                    f"{group['earnings']:,.2f}", f"{group['share_pct']}%",
                    f"{group['effective_cpm']:.2f}",
                ]
                for group in data[key]
            ],
        )
    if data["top_clips"]:
        lines += ["", "## Top clips", ""]
        lines += _md_table(
            ["Clip", "Campaign", "Platform", "Views", f"Earnings ({currency})"],
            [
                [
                    clip["title"], clip["campaign"], clip["platform"],
                    f"{clip['views']:,}", f"{clip['earnings']:,.2f}",
                ]
                for clip in data["top_clips"]
            ],
        )
    payout = data["payout"]
    lines += [
        "",
        "## Payout",
        "",
        f"- Balance: {_money(payout['balance'], currency)} "
        f"(minimum {_money(payout['min_payout'], currency)}): "
        + ("ready" if payout["ready"] else f"{_money(payout['shortfall'], currency)} short"),
        f"- Next payout date: {payout['next_date']}",
    ]
    if "target" in data:
        target = data["target"]
        lines += [
            "",
            "## Target",
            "",
            f"- Target {_money(target['target'], currency)}: "
            f"{_money(target['remaining'], currency)} to go"
            + (
                f" (~{target['views_needed_at_effective_cpm']:,} views, "
                f"~{target['clips_needed_at_average']} clips at your average)"
                if target["views_needed_at_effective_cpm"]
                else ""
            ),
        ]
    return "\n".join(lines) + "\n"


def render_html(clips: list[Clip], options: ReportOptions) -> str:
    data = report_data(clips, options)
    totals = data["totals"]
    currency = html.escape(options.currency)

    def table(title: str, groups: list[dict]) -> str:
        if not groups:
            return ""
        maximum = max((group["earnings"] for group in groups), default=0.0)
        rows = []
        for group in groups:
            width = (group["earnings"] / maximum * 100) if maximum else 0
            rows.append(
                "<tr>"
                f"<td>{html.escape(group['name'])}</td>"
                f"<td class='num'>{group['clips']}</td>"
                f"<td class='num'>{group['views']:,}</td>"
                f"<td class='num'>{group['earnings']:,.2f}</td>"
                f"<td class='num'>{group['share_pct']}%</td>"
                f"<td class='num'>{group['effective_cpm']:.2f}</td>"
                f"<td class='bar'><span style='width:{width:.1f}%'></span></td>"
                "</tr>"
            )
        return (
            f"<h2>{html.escape(title)}</h2><table><thead><tr>"
            f"<th>Name</th><th class='num'>Clips</th><th class='num'>Views</th>"
            f"<th class='num'>Earnings ({currency})</th><th class='num'>Share</th>"
            "<th class='num'>Eff. CPM</th><th></th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )

    top_rows = "".join(
        "<tr>"
        f"<td>{html.escape(clip['title'])}</td>"
        f"<td>{html.escape(clip['campaign'])}</td>"
        f"<td>{html.escape(clip['platform'])}</td>"
        f"<td class='num'>{clip['views']:,}</td>"
        f"<td class='num'>{clip['earnings']:,.2f}</td></tr>"
        for clip in data["top_clips"]
    )
    top_table = (
        "<h2>Top clips</h2><table><thead><tr><th>Clip</th><th>Campaign</th>"
        "<th>Platform</th><th class='num'>Views</th>"
        f"<th class='num'>Earnings ({currency})</th></tr></thead>"
        f"<tbody>{top_rows}</tbody></table>"
        if top_rows
        else ""
    )
    payout = data["payout"]
    payout_line = (
        f"Balance {payout['balance']:,.2f} {currency} "
        f"(minimum {payout['min_payout']:,.2f}): "
        + ("ready" if payout["ready"] else f"{payout['shortfall']:,.2f} {currency} short")
        + f". Next payout date: {payout['next_date']}."
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClipLedger report — {data['generated_on']}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 56rem;
         padding: 0 1rem; color: #1a1a2e; background: #fafafa; }}
  h1 {{ font-size: 1.5rem; }} h2 {{ font-size: 1.1rem; margin-top: 2rem; }}
  .kpis {{ display: flex; flex-wrap: wrap; gap: 1rem; }}
  .kpi {{ background: #fff; border: 1px solid #ddd; border-radius: .5rem;
          padding: .75rem 1rem; min-width: 9rem; }}
  .kpi b {{ display: block; font-size: 1.3rem; }}
  .kpi span {{ color: #666; font-size: .8rem; text-transform: uppercase; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; }}
  th, td {{ border-bottom: 1px solid #e5e5e5; padding: .4rem .6rem;
            text-align: left; font-size: .92rem; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.bar {{ width: 22%; }} td.bar span {{ display: block; height: .7rem;
            background: #4f46e5; border-radius: .2rem; }}
  footer {{ color: #888; font-size: .8rem; margin-top: 2.5rem; }}
</style>
</head>
<body>
<h1>ClipLedger report</h1>
<div class="kpis">
  <div class="kpi"><b>{totals['earnings']:,.2f} {currency}</b><span>Earnings</span></div>
  <div class="kpi"><b>{totals['effective_cpm']:.2f}</b><span>Effective CPM</span></div>
  <div class="kpi"><b>{totals['views']:,}</b><span>Views</span></div>
  <div class="kpi"><b>{totals['clips']}</b><span>Clips ({totals['earning_clips']} earning)</span></div>
  <div class="kpi"><b>{totals['lost_to_cap']:,.2f} {currency}</b><span>Lost to caps</span></div>
</div>
{table("By campaign", data["by_campaign"])}
{table("By platform", data["by_platform"])}
{table("By month", data["by_month"])}
{top_table}
<h2>Payout</h2>
<p>{html.escape(payout_line)}</p>
<footer>Generated by ClipLedger on {data['generated_on']}. Effective CPM
includes caps, minimums and rejected clips.</footer>
</body>
</html>
"""


def render_summary_csv(clips: list[Clip], options: ReportOptions) -> str:
    """One row per campaign/platform/month group, for spreadsheets."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["group_type", "name", "clips", "earning_clips", "capped_clips",
         "below_minimum_clips", "views", "earnings", "share_pct",
         "effective_cpm", "average_views", "median_views", "currency"]
    )
    for by in ("campaign", "platform", "month"):
        for group in group_stats(clips, by):
            writer.writerow(
                [by, group.name, group.clips, group.earning_clips,
                 group.capped_clips, group.below_minimum_clips, group.views,
                 f"{group.earnings:.2f}", f"{group.share * 100:.1f}",
                 f"{group.effective_cpm:.4f}", f"{group.average_views:.0f}",
                 f"{group.median_views:.0f}", options.currency]
            )
    return output.getvalue()


def render_clips_csv(clips: list[Clip]) -> str:
    """The ledger back out as CSV, enriched with computed earnings."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["title", "campaign", "platform", "views", "cpm", "min_views", "cap",
         "published", "status", "url", "earnings", "effective_cpm",
         "capped", "below_minimum", "lost_to_cap"]
    )
    for clip in clips:
        writer.writerow(
            [clip.title, clip.campaign, clip.platform, clip.views, clip.cpm,
             clip.min_views, clip.cap if clip.cap is not None else "",
             clip.published.isoformat() if clip.published else "",
             clip.status, clip.url, f"{clip.earnings:.2f}",
             f"{clip.effective_cpm:.4f}", str(clip.capped).lower(),
             str(clip.below_minimum).lower(), f"{clip.lost_to_cap:.2f}"]
        )
    return output.getvalue()


_RENDERERS = {
    "text": render_text,
    "json": render_json,
    "markdown": render_markdown,
    "html": render_html,
    "csv": render_summary_csv,
}


def render_report(clips: list[Clip], fmt: str, options: ReportOptions) -> str:
    if fmt not in _RENDERERS:
        raise ValueError(f"format must be one of: {', '.join(FORMATS)}")
    return _RENDERERS[fmt](clips, options)
