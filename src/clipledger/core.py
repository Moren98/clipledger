"""Core earnings logic for ClipLedger.

Clipping platforms pay per campaign: a CPM (amount per 1,000 verified
views), often a minimum number of views before a clip earns anything,
and a cap on what a single clip can earn. Payouts run on fixed days of
the month once a minimum balance is reached, and clips can sit pending
approval or be rejected. This module models exactly that, with no
third-party dependencies.

The CSV importer is deliberately forgiving about how real spreadsheets
look: English or Spanish headers, comma/semicolon/tab delimiters,
decimal commas, thousand separators and a few common date formats. It
is strict about the numbers themselves and reports every bad row with
its line number instead of failing on the first one.
"""

from __future__ import annotations

import csv
import io
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

STATUSES = ("approved", "pending", "rejected")

_STATUS_ALIASES = {
    "approved": "approved",
    "aprobado": "approved",
    "aprobada": "approved",
    "accepted": "approved",
    "aceptado": "approved",
    "paid": "approved",
    "pagado": "approved",
    "pending": "pending",
    "pendiente": "pending",
    "in_review": "pending",
    "en_revision": "pending",
    "rejected": "rejected",
    "rechazado": "rejected",
    "rechazada": "rejected",
    "denied": "rejected",
    "denegado": "rejected",
}

# Canonical column -> accepted header spellings (already normalized:
# lowercase, no accents, non-alphanumerics replaced by "_").
_COLUMN_ALIASES: dict[str, set[str]] = {
    "title": {"title", "titulo", "clip", "clip_title", "nombre", "name", "video"},
    "campaign": {"campaign", "campana", "campanya", "creator", "creador", "brand", "marca"},
    "platform": {"platform", "plataforma", "red", "network", "channel", "canal"},
    "views": {"views", "visitas", "visualizaciones", "view_count", "reproducciones", "plays"},
    "cpm": {"cpm", "rpm", "rate", "tarifa", "precio_por_mil", "pago_por_mil"},
    "min_views": {
        "min_views", "minimum_views", "minimo_visitas", "visitas_minimas",
        "minimo", "threshold", "umbral",
    },
    "cap": {"cap", "tope", "maximo", "maximum", "max_earnings", "limite", "techo"},
    "published": {
        "published", "published_at", "date", "fecha", "fecha_publicacion",
        "publicado", "upload_date",
    },
    "status": {"status", "estado", "approval", "aprobacion", "state"},
    "url": {"url", "link", "enlace", "permalink"},
}

_REQUIRED_COLUMNS = ("title", "campaign", "platform", "views", "cpm")

_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")


def normalize_status(value: str) -> str:
    """Map an English/Spanish status spelling to a canonical status."""
    key = _normalize_header(value)
    if key in _STATUS_ALIASES:
        return _STATUS_ALIASES[key]
    raise ValueError(
        f"unknown status {value!r} (expected approved/pending/rejected "
        "or aprobado/pendiente/rechazado)"
    )


@dataclass
class Clip:
    """One published clip and the campaign terms it was published under."""

    title: str
    campaign: str
    platform: str
    views: int
    cpm: float  # amount paid per 1,000 verified views
    min_views: int = 0  # below this, the clip earns nothing
    cap: float | None = None  # maximum this single clip can earn
    published: date | None = None
    status: str = "approved"  # approved | pending | rejected
    url: str = ""

    def __post_init__(self) -> None:
        self.title = self.title.strip()
        self.campaign = self.campaign.strip()
        self.platform = self.platform.strip().lower()
        self.url = self.url.strip()
        self.status = normalize_status(self.status)
        if self.views < 0:
            raise ValueError("views cannot be negative")
        if self.cpm < 0:
            raise ValueError("cpm cannot be negative")
        if self.min_views < 0:
            raise ValueError("min_views cannot be negative")
        if self.cap is not None and self.cap <= 0:
            raise ValueError("cap must be positive when set")

    @property
    def meets_minimum(self) -> bool:
        return self.views >= self.min_views

    @property
    def below_minimum(self) -> bool:
        return not self.meets_minimum

    @property
    def earns(self) -> bool:
        """True when the clip actually puts money in the balance."""
        return self.status == "approved" and self.meets_minimum

    @property
    def raw_earnings(self) -> float:
        """Earnings before the cap, ignoring minimums and approval."""
        return self.views / 1000 * self.cpm

    @property
    def gross_earnings(self) -> float:
        """What the clip would earn if approved and over the minimum."""
        amount = self.raw_earnings
        if self.cap is not None:
            amount = min(amount, self.cap)
        return round(amount, 2)

    @property
    def earnings(self) -> float:
        return self.gross_earnings if self.earns else 0.0

    @property
    def pending_earnings(self) -> float:
        """Money waiting on approval (0 unless pending and over minimum)."""
        if self.status == "pending" and self.meets_minimum:
            return self.gross_earnings
        return 0.0

    @property
    def capped(self) -> bool:
        return (
            self.cap is not None
            and self.meets_minimum
            and self.raw_earnings > self.cap
        )

    @property
    def lost_to_cap(self) -> float:
        """Money the cap took away from an otherwise earning clip."""
        if self.cap is None or not self.meets_minimum:
            return 0.0
        return round(max(self.raw_earnings - self.cap, 0.0), 2)

    @property
    def lost_to_minimum(self) -> float:
        """Money left on the table by not reaching the view minimum."""
        return self.gross_earnings if self.below_minimum else 0.0

    @property
    def effective_cpm(self) -> float:
        if not self.views:
            return 0.0
        return self.earnings / (self.views / 1000)

    @property
    def duplicate_key(self) -> tuple[str, str, str, str]:
        return (
            self.title.casefold(),
            self.campaign.casefold(),
            self.platform,
            self.published.isoformat() if self.published else "",
        )


# ---------------------------------------------------------------------------
# CSV import
# ---------------------------------------------------------------------------

def _normalize_header(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.strip().lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _header_map(fieldnames: list[str]) -> dict[str, str]:
    """Map raw CSV headers to canonical column names."""
    alias_to_canonical = {
        alias: canonical
        for canonical, aliases in _COLUMN_ALIASES.items()
        for alias in aliases
    }
    mapping: dict[str, str] = {}
    seen: dict[str, str] = {}
    for raw in fieldnames:
        canonical = alias_to_canonical.get(_normalize_header(raw))
        if canonical is None:
            continue  # unknown extra columns are ignored on purpose
        if canonical in seen:
            raise ValueError(
                f"columns {seen[canonical]!r} and {raw!r} both mean {canonical!r}; "
                "keep only one of them"
            )
        seen[canonical] = raw
        mapping[raw] = canonical
    missing = [name for name in _REQUIRED_COLUMNS if name not in seen]
    if missing:
        accepted = "; ".join(
            f"{name} ({'/'.join(sorted(_COLUMN_ALIASES[name]))})" for name in missing
        )
        raise ValueError(f"CSV is missing required column(s): {accepted}")
    return mapping


def parse_number(value: str) -> float:
    """Parse a number written the English or the Spanish way.

    Accepts ``184000``, ``184,000``, ``184.000``, ``0.60``, ``0,60``,
    ``1.234,56``, ``1,234.56``, currency symbols and ``k``/``m`` suffixes.
    """
    text = value.strip().replace("\u00a0", "").replace(" ", "")
    text = text.replace("$", "").replace("€", "").replace("£", "")
    if not text:
        raise ValueError("empty number")
    multiplier = 1.0
    if text[-1] in "kK":
        multiplier, text = 1_000.0, text[:-1]
    elif text[-1] in "mM":
        multiplier, text = 1_000_000.0, text[:-1]
    if "," in text and "." in text:
        # Whichever separator comes last is the decimal separator.
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        head, _, tail = text.rpartition(",")
        # "184,000" is a thousand separator; "0,60" is a decimal comma.
        if len(tail) == 3 and head not in ("", "0") and "," not in head:
            text = head + tail
        else:
            text = text.replace(",", ".")
    elif "." in text:
        parts = text.split(".")
        # "184.000" / "1.234.567" are thousand separators, "0.60" is not.
        if len(parts) > 1 and all(len(part) == 3 for part in parts[1:]) and parts[0] != "0":
            text = "".join(parts)
    try:
        return float(text) * multiplier
    except ValueError:
        raise ValueError(f"not a number: {value!r}") from None


def _parse_int(value: str, column: str) -> int:
    number = parse_number(value)
    if number != int(number):
        raise ValueError(f"{column} must be a whole number, got {value!r}")
    return int(number)


def _parse_date(value: str) -> date | None:
    text = value.strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(
        f"unrecognized date {value!r} (use YYYY-MM-DD or DD/MM/YYYY)"
    )


def clips_from_csv(text: str, duplicates: str = "keep") -> list[Clip]:
    """Parse clips from CSV text.

    Required columns: title, campaign, platform, views, cpm.
    Optional columns: min_views, cap, published, status, url.
    English and Spanish header spellings are both accepted (see
    ``_COLUMN_ALIASES``); comma, semicolon and tab delimiters are
    detected automatically.

    ``duplicates`` controls rows with the same title, campaign,
    platform and publish date: ``"keep"`` (default), ``"skip"`` the
    later copies, or ``"error"``. Every invalid row is reported with
    its line number in a single ``ValueError``.
    """
    if duplicates not in ("keep", "skip", "error"):
        raise ValueError("duplicates must be 'keep', 'skip' or 'error'")
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise ValueError("CSV is empty")
    first_line = text.splitlines()[0]
    try:
        dialect = csv.Sniffer().sniff(first_line, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ";" if ";" in first_line else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV has no header row")
    mapping = _header_map([name for name in reader.fieldnames if name])

    clips: list[Clip] = []
    errors: list[str] = []
    seen_keys: dict[tuple[str, str, str, str], int] = {}
    for row in reader:
        line = reader.line_num
        values = {
            mapping[raw]: (row.get(raw) or "").strip()
            for raw in mapping
        }
        if not any(values.values()):
            continue  # tolerate blank lines between rows
        try:
            for name in ("title", "campaign", "platform"):
                if not values.get(name):
                    raise ValueError(f"{name} is empty")
            if not values.get("views"):
                raise ValueError("views is empty")
            if not values.get("cpm"):
                raise ValueError("cpm is empty")
            clip = Clip(
                title=values["title"],
                campaign=values["campaign"],
                platform=values["platform"],
                views=_parse_int(values["views"], "views"),
                cpm=parse_number(values["cpm"]),
                min_views=(
                    _parse_int(values["min_views"], "min_views")
                    if values.get("min_views")
                    else 0
                ),
                cap=parse_number(values["cap"]) if values.get("cap") else None,
                published=_parse_date(values.get("published", "")),
                status=values.get("status") or "approved",
                url=values.get("url", ""),
            )
        except ValueError as exc:
            errors.append(f"line {line}: {exc}")
            continue
        key = clip.duplicate_key
        if key in seen_keys and duplicates != "keep":
            if duplicates == "error":
                errors.append(
                    f"line {line}: duplicate of line {seen_keys[key]} "
                    f"({clip.title!r}, {clip.campaign}, {clip.platform})"
                )
            continue
        seen_keys.setdefault(key, line)
        clips.append(clip)
    if errors:
        raise ValueError(
            f"{len(errors)} problem(s) in CSV:\n" + "\n".join(errors)
        )
    if not clips:
        raise ValueError("CSV has a header but no clip rows")
    return clips


def load_clips(path: str | Path, duplicates: str = "keep") -> list[Clip]:
    """Load clips from a CSV file (UTF-8, BOM tolerated)."""
    return clips_from_csv(
        Path(path).read_text(encoding="utf-8-sig"), duplicates=duplicates
    )


def validate_clips(clips: list[Clip]) -> list[str]:
    """Non-fatal warnings about a ledger: gaps that distort the numbers."""
    warnings: list[str] = []
    seen: dict[tuple[str, str, str, str], str] = {}
    for clip in clips:
        if clip.duplicate_key in seen:
            warnings.append(
                f"possible duplicate: {clip.title!r} ({clip.campaign}, "
                f"{clip.platform}) appears more than once"
            )
        seen.setdefault(clip.duplicate_key, clip.title)
        if clip.published is None:
            warnings.append(f"{clip.title!r} has no publish date")
        if clip.views == 0:
            warnings.append(f"{clip.title!r} has 0 views")
        if clip.cpm == 0:
            warnings.append(f"{clip.title!r} has a CPM of 0")
        if clip.cap is not None and clip.min_views:
            floor = clip.min_views / 1000 * clip.cpm
            if clip.cap < floor:
                warnings.append(
                    f"{clip.title!r}: cap {clip.cap:.2f} is below what the "
                    f"minimum views already earn ({floor:.2f})"
                )
    return warnings


# ---------------------------------------------------------------------------
# Filtering, grouping, summaries
# ---------------------------------------------------------------------------

def filter_clips(
    clips: list[Clip],
    campaigns: list[str] | None = None,
    platforms: list[str] | None = None,
    statuses: list[str] | None = None,
    since: date | None = None,
    until: date | None = None,
) -> list[Clip]:
    """Filter clips; campaign/platform matching is case-insensitive."""
    campaign_set = {name.casefold() for name in campaigns} if campaigns else None
    platform_set = {name.casefold() for name in platforms} if platforms else None
    status_set = {normalize_status(name) for name in statuses} if statuses else None
    result = []
    for clip in clips:
        if campaign_set and clip.campaign.casefold() not in campaign_set:
            continue
        if platform_set and clip.platform not in platform_set:
            continue
        if status_set and clip.status not in status_set:
            continue
        if since and (clip.published is None or clip.published < since):
            continue
        if until and (clip.published is None or clip.published > until):
            continue
        result.append(clip)
    return result


@dataclass
class GroupStats:
    """Aggregated numbers for one campaign / platform / month / status."""

    name: str
    clips: int
    earning_clips: int
    capped_clips: int
    below_minimum_clips: int
    views: int
    earnings: float
    share: float = 0.0  # fraction of total earnings, 0..1
    median_views: float = 0.0
    best_clip: str = ""

    @property
    def average_views(self) -> float:
        return self.views / self.clips if self.clips else 0.0

    @property
    def average_earnings(self) -> float:
        return self.earnings / self.clips if self.clips else 0.0

    @property
    def effective_cpm(self) -> float:
        if not self.views:
            return 0.0
        return self.earnings / (self.views / 1000)


def _group_key(clip: Clip, by: str) -> str:
    if by == "campaign":
        return clip.campaign
    if by == "platform":
        return clip.platform
    if by == "status":
        return clip.status
    if by == "month":
        return clip.published.strftime("%Y-%m") if clip.published else "undated"
    raise ValueError("by must be 'campaign', 'platform', 'month' or 'status'")


def group_stats(clips: list[Clip], by: str = "campaign") -> list[GroupStats]:
    """Per-group stats, best earners first (months in calendar order)."""
    groups: dict[str, list[Clip]] = {}
    for clip in clips:
        groups.setdefault(_group_key(clip, by), []).append(clip)
    total = sum(clip.earnings for clip in clips)
    stats = []
    for name, members in groups.items():
        earnings = round(sum(clip.earnings for clip in members), 2)
        best = max(members, key=lambda clip: clip.earnings, default=None)
        stats.append(
            GroupStats(
                name=name,
                clips=len(members),
                earning_clips=sum(1 for clip in members if clip.earns),
                capped_clips=sum(1 for clip in members if clip.capped),
                below_minimum_clips=sum(
                    1 for clip in members if clip.below_minimum
                ),
                views=sum(clip.views for clip in members),
                earnings=earnings,
                share=(earnings / total) if total else 0.0,
                median_views=float(statistics.median([c.views for c in members])),
                best_clip=best.title if best and best.earnings else "",
            )
        )
    if by == "month":
        stats.sort(key=lambda group: (group.name == "undated", group.name))
    else:
        stats.sort(key=lambda group: (-group.earnings, group.name.casefold()))
    return stats


@dataclass
class Summary:
    clips: int
    earning_clips: int
    capped_clips: int
    total_views: int
    total_earnings: float
    by_campaign: dict[str, float] = field(default_factory=dict)
    by_platform: dict[str, float] = field(default_factory=dict)
    by_month: dict[str, float] = field(default_factory=dict)
    below_minimum_clips: int = 0
    pending_clips: int = 0
    rejected_clips: int = 0
    pending_earnings: float = 0.0
    lost_to_cap: float = 0.0
    lost_to_minimum: float = 0.0
    median_views: float = 0.0
    median_earnings: float = 0.0

    @property
    def average_views(self) -> float:
        return self.total_views / self.clips if self.clips else 0.0

    @property
    def average_earnings(self) -> float:
        return self.total_earnings / self.clips if self.clips else 0.0

    @property
    def effective_cpm(self) -> float:
        """What you actually earned per 1,000 views, caps and minimums included."""
        if not self.total_views:
            return 0.0
        return self.total_earnings / (self.total_views / 1000)


def summarize(clips: list[Clip]) -> Summary:
    def totals(by: str) -> dict[str, float]:
        return {group.name: group.earnings for group in group_stats(clips, by)}

    return Summary(
        clips=len(clips),
        earning_clips=sum(1 for clip in clips if clip.earns),
        capped_clips=sum(1 for clip in clips if clip.capped),
        total_views=sum(clip.views for clip in clips),
        total_earnings=round(sum(clip.earnings for clip in clips), 2),
        by_campaign=totals("campaign"),
        by_platform=totals("platform"),
        by_month=totals("month"),
        below_minimum_clips=sum(1 for clip in clips if clip.below_minimum),
        pending_clips=sum(1 for clip in clips if clip.status == "pending"),
        rejected_clips=sum(1 for clip in clips if clip.status == "rejected"),
        pending_earnings=round(sum(clip.pending_earnings for clip in clips), 2),
        lost_to_cap=round(sum(clip.lost_to_cap for clip in clips), 2),
        lost_to_minimum=round(sum(clip.lost_to_minimum for clip in clips), 2),
        median_views=(
            float(statistics.median([clip.views for clip in clips])) if clips else 0.0
        ),
        median_earnings=(
            round(float(statistics.median([clip.earnings for clip in clips])), 2)
            if clips
            else 0.0
        ),
    )


def top_clips(
    clips: list[Clip], limit: int = 5, by: str = "earnings"
) -> list[Clip]:
    """Best clips first, by earnings (default), views or effective CPM."""
    keys = {
        "earnings": lambda clip: clip.earnings,
        "views": lambda clip: clip.views,
        "effective_cpm": lambda clip: clip.effective_cpm,
    }
    if by not in keys:
        raise ValueError("by must be 'earnings', 'views' or 'effective_cpm'")
    if limit < 0:
        raise ValueError("limit cannot be negative")
    return sorted(clips, key=lambda clip: (-keys[by](clip), clip.title.casefold()))[:limit]


# ---------------------------------------------------------------------------
# Targets and forecasting
# ---------------------------------------------------------------------------

def views_needed(target: float, cpm: float) -> int:
    """Verified views needed to reach `target` at a given CPM."""
    if cpm <= 0:
        raise ValueError("cpm must be positive")
    if target <= 0:
        return 0
    return math.ceil(target / cpm * 1000)


def clips_needed(target: float, cpm: float, average_views: float) -> int:
    """Clips needed to reach `target` if each clip averages `average_views`."""
    if average_views <= 0:
        raise ValueError("average_views must be positive")
    return math.ceil(views_needed(target, cpm) / average_views)


@dataclass
class TargetPlan:
    target: float
    current: float
    cpm: float
    average_views: float
    remaining: float
    views_needed: int
    clips_needed: int
    days: int | None = None

    @property
    def reached(self) -> bool:
        return self.remaining <= 0

    @property
    def clips_per_day(self) -> float | None:
        if not self.days:
            return None
        return self.clips_needed / self.days

    @property
    def views_per_day(self) -> float | None:
        if not self.days:
            return None
        return self.views_needed / self.days


def plan_target(
    target: float,
    cpm: float,
    average_views: float = 0.0,
    current: float = 0.0,
    deadline: date | None = None,
    today: date | None = None,
) -> TargetPlan:
    """What it takes to go from `current` earnings to `target`.

    Uses the *effective* CPM when you feed it your real one, so caps and
    minimums are already priced in. With a deadline, also reports the
    daily pace (clips/day and views/day) the target demands.
    """
    if target < 0:
        raise ValueError("target cannot be negative")
    remaining = round(max(target - current, 0.0), 2)
    needed_views = views_needed(remaining, cpm) if remaining else 0
    needed_clips = (
        math.ceil(needed_views / average_views)
        if remaining and average_views > 0
        else 0
    )
    days = None
    if deadline is not None:
        days = (deadline - (today or date.today())).days
        if days <= 0:
            raise ValueError("deadline must be in the future")
    return TargetPlan(
        target=target,
        current=current,
        cpm=cpm,
        average_views=average_views,
        remaining=remaining,
        views_needed=needed_views,
        clips_needed=needed_clips,
        days=days,
    )


# ---------------------------------------------------------------------------
# Payouts
# ---------------------------------------------------------------------------

def parse_payout_days(value: str) -> tuple[int, ...]:
    """Parse ``"1,15"`` into a sorted tuple of payout days of the month."""
    try:
        days = tuple(sorted({int(part) for part in value.split(",") if part.strip()}))
    except ValueError:
        raise ValueError(f"invalid payout days {value!r} (example: 1,15)") from None
    if not days or any(day < 1 or day > 31 for day in days):
        raise ValueError("payout days must be between 1 and 31")
    return days


def _check_payout_days(payout_days: tuple[int, ...]) -> None:
    if not payout_days or any(day < 1 or day > 31 for day in payout_days):
        raise ValueError("payout days must be between 1 and 31")


def next_payout_date(today: date, payout_days: tuple[int, ...] = (1, 15)) -> date:
    """Next payout date strictly after `today` for fixed monthly days."""
    _check_payout_days(payout_days)
    for offset in range(1, 93):
        candidate = today + timedelta(days=offset)
        if candidate.day in payout_days:
            return candidate
    raise AssertionError("unreachable: no payout day within 93 days")


def payout_dates(
    today: date, payout_days: tuple[int, ...] = (1, 15), count: int = 3
) -> list[date]:
    """The next `count` payout dates after `today`."""
    dates = []
    cursor = today
    for _ in range(count):
        cursor = next_payout_date(cursor, payout_days)
        dates.append(cursor)
    return dates


def payout_ready(balance: float, min_payout: float) -> bool:
    return balance >= min_payout


@dataclass
class PayoutForecast:
    balance: float
    min_payout: float
    ready: bool
    shortfall: float
    next_date: date
    upcoming_dates: list[date] = field(default_factory=list)


def forecast_payout(
    balance: float,
    min_payout: float = 0.0,
    today: date | None = None,
    payout_days: tuple[int, ...] = (1, 15),
) -> PayoutForecast:
    """Is the balance payable, and when does the platform pay next?"""
    today = today or date.today()
    return PayoutForecast(
        balance=round(balance, 2),
        min_payout=min_payout,
        ready=payout_ready(balance, min_payout),
        shortfall=round(max(min_payout - balance, 0.0), 2),
        next_date=next_payout_date(today, payout_days),
        upcoming_dates=payout_dates(today, payout_days, count=3),
    )


@dataclass
class PayoutEvent:
    date: date
    amount: float
    balance_after: float


@dataclass
class PayoutSimulation:
    events: list[PayoutEvent]
    total_paid: float
    pending_balance: float
    next_date: date


def simulate_payouts(
    clips: list[Clip],
    min_payout: float = 0.0,
    payout_days: tuple[int, ...] = (1, 15),
    today: date | None = None,
) -> PayoutSimulation:
    """Replay earnings against the payout calendar.

    Approved earnings become available after their publish date; on each
    payout day, if the accumulated balance reaches `min_payout`, it is
    paid out and the balance resets. Whatever is left at the end is the
    pending balance carried into the next cycle. Clips without a date
    count as available from the start.
    """
    _check_payout_days(payout_days)
    today = today or date.today()
    dated = sorted(
        (clip for clip in clips if clip.earns and clip.published),
        key=lambda clip: clip.published,
    )
    balance = round(
        sum(clip.earnings for clip in clips if clip.earns and not clip.published), 2
    )
    start = dated[0].published if dated else today
    cursor = start - timedelta(days=1)
    index = 0
    events: list[PayoutEvent] = []
    # Walk payout days until every clip is in and one final payout
    # opportunity after the last clip has been evaluated.
    for _ in range(240):
        cursor = next_payout_date(cursor, payout_days)
        while index < len(dated) and dated[index].published < cursor:
            balance = round(balance + dated[index].earnings, 2)
            index += 1
        if balance > 0 and balance >= min_payout:
            events.append(PayoutEvent(cursor, balance, 0.0))
            balance = 0.0
        if index >= len(dated) and cursor > today:
            break
        if index >= len(dated) and cursor > (dated[-1].published if dated else today):
            # One opportunity after the last clip is enough if it is
            # already in the past; the next date is reported separately.
            if cursor >= today:
                break
    return PayoutSimulation(
        events=events,
        total_paid=round(sum(event.amount for event in events), 2),
        pending_balance=balance,
        next_date=next_payout_date(today, payout_days),
    )
