from datetime import date

import pytest

from clipledger import (
    Clip,
    clips_from_csv,
    clips_needed,
    filter_clips,
    forecast_payout,
    group_stats,
    next_payout_date,
    parse_number,
    parse_payout_days,
    payout_dates,
    payout_ready,
    plan_target,
    simulate_payouts,
    summarize,
    top_clips,
    validate_clips,
    views_needed,
)


def test_earnings_basic_cpm():
    clip = Clip("a", "camp", "tiktok", views=100_000, cpm=0.60)
    assert clip.earnings == 60.00


def test_min_views_blocks_earnings():
    clip = Clip("a", "camp", "tiktok", views=900, cpm=0.60, min_views=1_000)
    assert clip.earns is False
    assert clip.earnings == 0.0


def test_cap_limits_earnings():
    clip = Clip("a", "camp", "tiktok", views=1_000_000, cpm=0.60, cap=250.0)
    assert clip.capped is True
    assert clip.earnings == 250.00


def test_summary_totals_and_effective_cpm():
    clips = [
        Clip("a", "camp1", "tiktok", views=100_000, cpm=0.60),
        Clip("b", "camp1", "youtube", views=50_000, cpm=0.40),
        Clip("c", "camp2", "tiktok", views=500, cpm=0.60, min_views=1_000),
    ]
    summary = summarize(clips)
    assert summary.clips == 3
    assert summary.earning_clips == 2
    assert summary.total_views == 150_500
    assert summary.total_earnings == 80.00
    assert summary.by_campaign == {"camp1": 80.00, "camp2": 0.0}
    assert summary.by_platform == {"tiktok": 60.00, "youtube": 20.00}
    assert round(summary.effective_cpm, 2) == 0.53


def test_csv_parsing_with_optional_columns():
    text = (
        "title,campaign,platform,views,cpm,min_views,cap,published\n"
        "Clip uno,Podcast X,tiktok,120000,0.60,1000,300,2026-12-01\n"
        "Clip dos,Podcast X,youtube,800,0.60,1000,,2026-12-02\n"
    )
    clips = clips_from_csv(text)
    assert len(clips) == 2
    assert clips[0].earnings == 72.00
    assert clips[0].published == date(2026, 12, 1)
    assert clips[1].earnings == 0.0
    assert clips[1].cap is None


def test_csv_missing_columns_raises():
    with pytest.raises(ValueError):
        clips_from_csv("title,views\na,10\n")


def test_views_needed_for_target():
    # 1,500 at CPM 0.60 needs 2.5 million verified views.
    assert views_needed(1500, 0.60) == 2_500_000
    assert clips_needed(1500, 0.60, average_views=50_000) == 50
    assert clips_needed(1500, 0.60, average_views=10_000) == 250


def test_views_needed_rejects_bad_cpm():
    with pytest.raises(ValueError):
        views_needed(100, 0)


def test_next_payout_date_fixed_days():
    assert next_payout_date(date(2026, 12, 13)) == date(2026, 12, 15)
    assert next_payout_date(date(2026, 12, 15)) == date(2027, 1, 1)
    assert next_payout_date(date(2026, 12, 31)) == date(2027, 1, 1)


def test_payout_ready():
    assert payout_ready(60.0, 60.0) is True
    assert payout_ready(59.99, 60.0) is False


# --- approval states -------------------------------------------------------

def test_pending_clip_does_not_earn_yet():
    clip = Clip("a", "camp", "tiktok", views=100_000, cpm=0.60, status="pending")
    assert clip.earnings == 0.0
    assert clip.pending_earnings == 60.00
    assert clip.earns is False


def test_rejected_clip_earns_nothing_and_is_not_pending():
    clip = Clip("a", "camp", "tiktok", views=100_000, cpm=0.60, status="rechazado")
    assert clip.status == "rejected"
    assert clip.earnings == 0.0
    assert clip.pending_earnings == 0.0


def test_unknown_status_raises():
    with pytest.raises(ValueError):
        Clip("a", "camp", "tiktok", views=1, cpm=0.60, status="whatever")


def test_lost_to_cap_and_minimum_are_quantified():
    capped = Clip("a", "camp", "tiktok", views=640_000, cpm=0.35, cap=200.0)
    small = Clip("b", "camp", "tiktok", views=740, cpm=0.35, min_views=1_000)
    assert capped.lost_to_cap == 24.00
    assert small.lost_to_minimum == 0.26
    summary = summarize([capped, small])
    assert summary.lost_to_cap == 24.00
    assert summary.below_minimum_clips == 1


def test_clip_validation_rejects_negative_values():
    with pytest.raises(ValueError):
        Clip("a", "camp", "tiktok", views=-1, cpm=0.60)
    with pytest.raises(ValueError):
        Clip("a", "camp", "tiktok", views=1, cpm=0.60, cap=0)


# --- CSV import ------------------------------------------------------------

def test_csv_spanish_headers_semicolons_and_decimal_commas():
    text = (
        "título;campaña;plataforma;visitas;cpm;mínimo_visitas;tope;fecha;estado\n"
        "Clip uno;Podcast X;TikTok;184.000;0,60;1.000;300;01/12/2026;aprobado\n"
        "Clip dos;Podcast X;youtube;800;0,60;1.000;;02/12/2026;pendiente\n"
    )
    clips = clips_from_csv(text)
    assert clips[0].views == 184_000
    assert clips[0].earnings == 110.40
    assert clips[0].platform == "tiktok"
    assert clips[0].published == date(2026, 12, 1)
    assert clips[1].status == "pending"


def test_parse_number_english_and_spanish_formats():
    assert parse_number("184,000") == 184_000
    assert parse_number("184.000") == 184_000
    assert parse_number("0,60") == 0.60
    assert parse_number("0.60") == 0.60
    assert parse_number("1.234,56") == 1234.56
    assert parse_number("1,234.56") == 1234.56
    assert parse_number("$250") == 250
    assert parse_number("50k") == 50_000
    with pytest.raises(ValueError):
        parse_number("lots")


def test_csv_errors_report_every_bad_line():
    text = (
        "title,campaign,platform,views,cpm\n"
        "ok,camp,tiktok,1000,0.60\n"
        "bad views,camp,tiktok,many,0.60\n"
        ",camp,tiktok,1000,0.60\n"
        "bad cpm,camp,tiktok,1000,-1\n"
    )
    with pytest.raises(ValueError) as excinfo:
        clips_from_csv(text)
    message = str(excinfo.value)
    assert "line 3" in message and "line 4" in message and "line 5" in message


def test_csv_missing_column_names_accepted_spellings():
    with pytest.raises(ValueError, match="visitas"):
        clips_from_csv("title,campaign,platform,cpm\na,camp,tiktok,0.60\n")


def test_csv_duplicate_detection_modes():
    row = "Clip,camp,tiktok,1000,0.60,2026-12-01\n"
    text = "title,campaign,platform,views,cpm,published\n" + row + row
    assert len(clips_from_csv(text)) == 2  # keep is the library default
    assert len(clips_from_csv(text, duplicates="skip")) == 1
    with pytest.raises(ValueError, match="duplicate of line 2"):
        clips_from_csv(text, duplicates="error")


def test_csv_ignores_unknown_columns_and_blank_lines():
    text = (
        "title,campaign,platform,views,cpm,notes\n"
        "a,camp,tiktok,1000,0.60,looks promising\n"
        "\n"
        "b,camp,youtube,2000,0.60,\n"
    )
    assert len(clips_from_csv(text)) == 2


def test_validate_clips_warns_about_gaps():
    clips = [
        Clip("a", "camp", "tiktok", views=0, cpm=0.0),
        Clip("a", "camp", "tiktok", views=10, cpm=0.60),
    ]
    warnings = validate_clips(clips)
    assert any("duplicate" in warning for warning in warnings)
    assert any("no publish date" in warning for warning in warnings)
    assert any("0 views" in warning for warning in warnings)


# --- filtering and grouping ------------------------------------------------

def _sample_clips():
    return [
        Clip("a", "Camp One", "tiktok", 100_000, 0.60, published=date(2026, 11, 3)),
        Clip("b", "Camp One", "youtube", 50_000, 0.40, published=date(2026, 12, 2)),
        Clip("c", "Camp Two", "tiktok", 200_000, 0.50, cap=80.0,
             published=date(2026, 12, 5)),
        Clip("d", "Camp Two", "instagram", 500, 0.50, min_views=1_000,
             published=date(2026, 12, 6)),
    ]


def test_filter_clips_by_campaign_platform_and_dates():
    clips = _sample_clips()
    assert len(filter_clips(clips, campaigns=["camp one"])) == 2
    assert len(filter_clips(clips, platforms=["TikTok"])) == 2
    assert len(filter_clips(clips, since=date(2026, 12, 1))) == 3
    assert len(filter_clips(clips, until=date(2026, 11, 30))) == 1
    assert len(filter_clips(clips, statuses=["pending"])) == 0


def test_group_stats_campaign_comparison():
    groups = group_stats(_sample_clips(), "campaign")
    assert [group.name for group in groups] == ["Camp One", "Camp Two"]
    one, two = groups
    assert one.earnings == 80.00 and two.earnings == 80.00
    assert one.share == pytest.approx(0.5)
    assert two.capped_clips == 1 and two.below_minimum_clips == 1
    assert two.effective_cpm == pytest.approx(80 / 200.5)
    assert one.best_clip == "a"


def test_group_stats_by_month_is_chronological():
    groups = group_stats(_sample_clips(), "month")
    assert [group.name for group in groups] == ["2026-11", "2026-12"]
    assert groups[1].earnings == 100.00


def test_summary_median_and_average():
    summary = summarize(_sample_clips())
    assert summary.median_views == 75_000
    assert summary.average_views == pytest.approx(350_500 / 4)
    assert summary.by_month == {"2026-11": 60.00, "2026-12": 100.00}


def test_top_clips_ordering():
    clips = _sample_clips()
    assert [clip.title for clip in top_clips(clips, 2)] == ["c", "a"]
    assert top_clips(clips, 1, by="views")[0].title == "c"
    assert top_clips(clips, 1, by="effective_cpm")[0].title == "a"
    with pytest.raises(ValueError):
        top_clips(clips, 1, by="likes")


# --- targets ----------------------------------------------------------------

def test_plan_target_with_current_and_deadline():
    plan = plan_target(
        1500, cpm=0.60, average_views=50_000, current=900,
        deadline=date(2027, 1, 15), today=date(2026, 12, 15),
    )
    assert plan.remaining == 600
    assert plan.views_needed == 1_000_000
    assert plan.clips_needed == 20
    assert plan.days == 31
    assert plan.clips_per_day == pytest.approx(20 / 31)


def test_plan_target_already_reached():
    plan = plan_target(500, cpm=0.60, current=571.20)
    assert plan.reached is True
    assert plan.views_needed == 0


def test_plan_target_rejects_past_deadline():
    with pytest.raises(ValueError):
        plan_target(500, cpm=0.60, deadline=date(2026, 1, 1),
                    today=date(2026, 12, 15))


# --- payouts -----------------------------------------------------------------

def test_parse_payout_days():
    assert parse_payout_days("15,1") == (1, 15)
    assert parse_payout_days("1") == (1,)
    with pytest.raises(ValueError):
        parse_payout_days("0,15")
    with pytest.raises(ValueError):
        parse_payout_days("payday")


def test_payout_dates_sequence():
    assert payout_dates(date(2026, 12, 15), count=3) == [
        date(2027, 1, 1), date(2027, 1, 15), date(2027, 2, 1),
    ]


def test_forecast_payout_shortfall():
    forecast = forecast_payout(42.0, min_payout=60.0, today=date(2026, 12, 10))
    assert forecast.ready is False
    assert forecast.shortfall == 18.00
    assert forecast.next_date == date(2026, 12, 15)


def test_simulate_payouts_resets_balance_at_minimum():
    clips = [
        Clip("a", "camp", "tiktok", 100_000, 0.60, published=date(2026, 11, 3)),
        Clip("b", "camp", "tiktok", 100_000, 0.60, published=date(2026, 11, 20)),
        Clip("c", "camp", "tiktok", 10_000, 0.60, published=date(2026, 12, 20)),
    ]
    simulation = simulate_payouts(
        clips, min_payout=60.0, today=date(2026, 12, 31)
    )
    # 60.00 clears the minimum on Nov 15 and again on Dec 1; the last
    # 6.00 stays pending because it never reaches 60 on its own.
    assert [(e.date, e.amount) for e in simulation.events] == [
        (date(2026, 11, 15), 60.00),
        (date(2026, 12, 1), 60.00),
    ]
    assert simulation.total_paid == 120.00
    assert simulation.pending_balance == 6.00


def test_simulate_payouts_carries_balance_below_minimum():
    clips = [
        Clip("a", "camp", "tiktok", 50_000, 0.60, published=date(2026, 11, 3)),
        Clip("b", "camp", "tiktok", 50_000, 0.60, published=date(2026, 11, 20)),
    ]
    simulation = simulate_payouts(
        clips, min_payout=60.0, today=date(2026, 12, 31)
    )
    # 30 + 30 only reaches the minimum together, on Dec 1.
    assert [(e.date, e.amount) for e in simulation.events] == [
        (date(2026, 12, 1), 60.00)
    ]
    assert simulation.pending_balance == 0.0
