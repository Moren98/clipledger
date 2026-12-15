import json
from datetime import date
from pathlib import Path

import pytest

from clipledger import Clip, ReportOptions, render_clips_csv, render_report
from clipledger.cli import main

EXAMPLE = Path(__file__).parent.parent / "examples" / "clips.csv"
EXAMPLE_ES = Path(__file__).parent.parent / "examples" / "clips-es.csv"


def _clips():
    return [
        Clip("Viral <b>moment</b>", "Streamer Luna", "tiktok", 640_000, 0.35,
             min_views=1_000, cap=200.0, published=date(2026, 12, 3)),
        Clip("Small one", "Streamer Luna", "instagram", 740, 0.35,
             min_views=1_000, cap=200.0, published=date(2026, 12, 4)),
        Clip("Pending one", "Podcast X", "youtube", 100_000, 0.60,
             status="pending", published=date(2026, 12, 5)),
    ]


def _options(**overrides):
    base = dict(min_payout=60.0, target=1500.0, today=date(2026, 12, 15))
    base.update(overrides)
    return ReportOptions(**base)


def test_text_report_has_bars_top_clips_and_losses():
    text = render_report(_clips(), "text", _options())
    assert "Total earnings: 200.00 USD" in text
    assert "Lost to caps: 24.00 USD" in text
    assert "Pending approval: 60.00 USD" in text
    assert "█" in text  # ASCII campaign chart
    assert "Top 3 clips:" in text
    assert "Payout: ready; next payout date 2027-01-01" in text


def test_json_report_is_machine_readable():
    data = json.loads(render_report(_clips(), "json", _options()))
    assert data["totals"]["earnings"] == 200.00
    assert data["totals"]["pending_earnings"] == 60.00
    assert data["by_campaign"][0]["name"] == "Streamer Luna"
    assert data["by_campaign"][0]["share_pct"] == 100.0
    assert data["payout"]["ready"] is True
    assert data["target"]["remaining"] == 1300.00
    assert data["top_clips"][0]["capped"] is True


def test_markdown_report_tables():
    text = render_report(_clips(), "markdown", _options())
    assert text.startswith("# ClipLedger report")
    assert "| Streamer Luna | 2 |" in text
    assert "## Top clips" in text
    assert "## Payout" in text


def test_html_report_is_self_contained_and_escaped():
    text = render_report(_clips(), "html", _options())
    assert text.startswith("<!DOCTYPE html>")
    assert "<style>" in text
    assert "http://" not in text and "https://" not in text
    assert "Viral &lt;b&gt;moment&lt;/b&gt;" in text
    assert "<b>moment</b>" not in text


def test_summary_csv_report_rows():
    text = render_report(_clips(), "csv", _options())
    lines = text.strip().splitlines()
    assert lines[0].startswith("group_type,name,clips")
    assert any(line.startswith("campaign,Streamer Luna,2,") for line in lines)
    assert any(line.startswith("month,2026-12,3,") for line in lines)


def test_clips_csv_export_is_enriched():
    text = render_clips_csv(_clips())
    assert "earnings,effective_cpm,capped,below_minimum,lost_to_cap" in text
    assert ",200.00," in text
    assert ",true,false,24.00" in text


def test_render_report_rejects_unknown_format():
    with pytest.raises(ValueError):
        render_report(_clips(), "pdf", _options())


# --- CLI ---------------------------------------------------------------------

def test_cli_report_example(capsys):
    assert main(["report", str(EXAMPLE), "--min-payout", "60",
                 "--target", "1500", "--today", "2026-12-15"]) == 0
    out = capsys.readouterr().out
    assert "Total earnings: 571.20 USD" in out
    assert "Effective CPM: 0.49" in out
    assert "928.80 USD to go" in out


def test_cli_report_spanish_example_matches(capsys):
    assert main(["report", str(EXAMPLE_ES), "--today", "2026-12-15"]) == 0
    assert "Total earnings: 571.20 USD" in capsys.readouterr().out


def test_cli_report_filters_and_json(capsys):
    assert main(["report", str(EXAMPLE), "--platform", "youtube",
                 "--format", "json", "--today", "2026-12-15"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["totals"]["clips"] == 2
    assert data["totals"]["earnings"] == 92.80


def test_cli_report_writes_html_file(tmp_path, capsys):
    output = tmp_path / "report.html"
    assert main(["report", str(EXAMPLE), "--format", "html",
                 "-o", str(output), "--today", "2026-12-15"]) == 0
    assert "Wrote" in capsys.readouterr().out
    assert "<title>ClipLedger report" in output.read_text(encoding="utf-8")


def test_cli_forecast_from_csv_with_deadline(capsys):
    assert main(["forecast", "--target", "1500", "--csv", str(EXAMPLE),
                 "--use-median", "--deadline", "2027-01-15",
                 "--today", "2026-12-15"]) == 0
    out = capsys.readouterr().out
    assert "928.80 to go" in out
    assert "Clips needed at 138,000 views each (median): 14" in out
    assert "views/day" in out


def test_cli_forecast_plain(capsys):
    assert main(["forecast", "--target", "1500", "--cpm", "0.60",
                 "--average-views", "50000"]) == 0
    out = capsys.readouterr().out
    assert "Verified views needed: 2,500,000" in out
    assert "Clips needed at 50,000 views each (average): 50" in out


def test_cli_payouts_text_and_json(capsys):
    assert main(["payouts", str(EXAMPLE), "--min-payout", "60",
                 "--today", "2026-12-15"]) == 0
    out = capsys.readouterr().out
    assert "2026-12-15: 571.20 USD" in out
    assert main(["payouts", str(EXAMPLE), "--min-payout", "600",
                 "--today", "2026-12-15", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ready"] is False
    assert data["shortfall"] == 28.80


def test_cli_export_and_validate(capsys):
    assert main(["export", str(EXAMPLE), "--campaign", "Streamer Luna"]) == 0
    out = capsys.readouterr().out
    assert "Momento viral del directo" in out
    assert "Podcast Emprende" not in out
    assert main(["validate", str(EXAMPLE)]) == 0
    assert "OK: 6 clips parsed" in capsys.readouterr().out


def test_cli_errors_are_clean(capsys, tmp_path):
    assert main(["report", str(tmp_path / "missing.csv")]) == 2
    assert "file not found" in capsys.readouterr().err
    bad = tmp_path / "bad.csv"
    bad.write_text("title,views\na,10\n", encoding="utf-8")
    assert main(["report", str(bad)]) == 2
    assert "missing required column" in capsys.readouterr().err
    assert main(["report", str(EXAMPLE), "--campaign", "Nope"]) == 2
    assert "no clips match" in capsys.readouterr().err


def test_cli_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert "clipledger 0.2.0" in capsys.readouterr().out
