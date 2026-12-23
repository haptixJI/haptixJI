"""Reading the engine's video memory lines.

Every run the engine writes a "card memory summary" line (at its normal log
level) with how much video memory the program holds, the budget, and what the
memory is made of. This module pulls the numbers out of those lines and says
in plain words whether use climbs while you play, how close it gets to the
budget, and which part grows. The wording of the lines is the engine's, so a
line that does not match is skipped and the report says how many it read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

WARM_UP_SECONDS = 180  # loading is left out of the trend
MIN_TREND_SECONDS = 300  # a trend over less than this is not worth stating
GROWING_MB_PER_10_MIN = 100  # less than this over ten minutes counts as steady

_STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z")
_SUMMARY = "card memory summary"
_POOLS = re.compile(r"pools=(.*?) ram_mb=")
_POOL = re.compile(r"([A-Za-z][A-Za-z0-9_]*) (\d+)")
_PRESSURE = re.compile(r"far streamed textures thinned to level (\d+)")


def _field(line: str, name: str) -> int | None:
    match = re.search(rf"\b{name}=(-?\d+)", line)
    return int(match.group(1)) if match else None


@dataclass
class Sample:
    seconds: float  # since the first line read
    card_mb: int  # what the system says the card holds for this program
    budget_mb: int
    pipelines: int
    kept_mb: int
    headroom_mb: int | None
    pools: dict[str, int] = field(default_factory=dict)
    committed_mb: int | None = None  # what the program has committed in Windows
    commit_free_mb: int | None = None  # commit space Windows has left (RAM plus the page file)
    ram_free_mb: int | None = None


def _time(line: str) -> datetime | None:
    match = _STAMP.match(line)
    if not match:
        return None
    text = match.group(1)
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse(text: str) -> tuple[list[Sample], int]:
    """The samples in the log, and how many of the engine's streaming
    pressure changes it records."""
    samples: list[Sample] = []
    pressure_changes = 0
    first: datetime | None = None
    for line in text.splitlines():
        if _PRESSURE.search(line):
            pressure_changes += 1
        if _SUMMARY not in line:
            continue
        card, budget = _field(line, "card_mb"), _field(line, "budget_mb")
        when = _time(line)
        if card is None or budget is None or when is None:
            continue
        first = first or when
        pools_text = _POOLS.search(line)
        pools = {n: int(v) for n, v in _POOL.findall(pools_text.group(1))} if pools_text else {}
        samples.append(
            Sample(
                seconds=(when - first).total_seconds(),
                card_mb=card,
                budget_mb=budget,
                pipelines=_field(line, "pipelines") or 0,
                kept_mb=_field(line, "kept_mb") or 0,
                headroom_mb=_field(line, "min_headroom_mb"),
                pools=pools,
                committed_mb=_field(line, "committed_mb"),
                commit_free_mb=_field(line, "pc_commit_free_mb"),
                ram_free_mb=_field(line, "pc_ram_free_mb"),
            )
        )
    return samples, pressure_changes


def slope_per_10_min(points: list[tuple[float, float]]) -> float:
    """Least-squares slope of (seconds, value) points, in value per ten minutes."""
    n = len(points)
    if n < 2:
        return 0.0
    mean_x = sum(x for x, _ in points) / n
    mean_y = sum(y for _, y in points) / n
    den = sum((x - mean_x) ** 2 for x, _ in points)
    if den == 0:
        return 0.0
    return sum((x - mean_x) * (y - mean_y) for x, y in points) / den * 600


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min" if seconds >= 90 else f"{seconds:.0f} s"


LOW_COMMIT_MB = 2048  # under this much commit space left, Windows can refuse memory and the game can crash


def _windows_memory(samples: list[Sample]) -> list[str]:
    """What the run left of Windows' own memory: the commit space (RAM plus
    the page file) that every program shares. When it runs out the game
    freezes or closes even though RAM looks free."""
    free = [s.commit_free_mb for s in samples if s.commit_free_mb is not None]
    if not free:
        return []
    lines = [f"Windows commit space left (RAM plus page file): {min(free)} MB at the lowest."]
    committed = [s.committed_mb for s in samples if s.committed_mb is not None]
    if committed:
        lines.append(f"The game itself had committed up to {max(committed)} MB.")
    low = sum(1 for v in free if v < LOW_COMMIT_MB)
    if low:
        lines.append(
            f"That was under {LOW_COMMIT_MB} MB in {low} of {len(free)} lines: Windows was close to running "
            "out of memory. This is a likely cause of freezes or the game closing."
        )
        lines.append(
            "Fix: close browsers and other apps while you play, and let Windows manage the page file "
            "(Settings > System > About > Advanced system settings > Advanced > Performance Settings > "
            "Advanced > Virtual memory: tick 'Automatically manage', or set at least 16 GB), then restart."
        )
    return lines


def report(samples: list[Sample], pressure_changes: int = 0) -> list[str]:
    """The report, one line each."""
    if not samples:
        return [
            "No memory lines were found in the last run.",
            "Press Play, play for a few minutes, close the game, then press the button again.",
        ]
    out: list[str] = []
    span = samples[-1].seconds
    used = [s.card_mb for s in samples]
    budget = samples[-1].budget_mb
    out.append(f"Read {len(samples)} memory lines over about {_minutes(span)} of play.")
    out.append(
        f"Video memory held: {used[0]} MB at the start, {used[-1]} MB at the end, {max(used)} MB at most, "
        f"of a budget of {budget} MB ({max(used) * 100 // max(budget, 1)}% at the peak)."
    )
    heads = [s.headroom_mb for s in samples if s.headroom_mb is not None]
    if heads:
        out.append(f"Closest it came to the budget: {min(heads)} MB of headroom.")
    out += _windows_memory(samples)
    over = sum(1 for s in samples if s.card_mb > s.budget_mb)
    if over:
        out.append(f"It was over the budget in {over} of {len(samples)} lines.")
    if pressure_changes:
        out.append(f"The engine thinned far textures {pressure_changes} time(s) to stay inside the budget.")

    trend = [s for s in samples if s.seconds >= WARM_UP_SECONDS]
    if len(trend) < 3 or trend[-1].seconds - trend[0].seconds < MIN_TREND_SECONDS:
        out.append("Too short to tell a trend. Play for 15 minutes or more.")
        return out
    left_out = f" (the first {_minutes(WARM_UP_SECONDS)} of loading is left out)"
    grow = slope_per_10_min([(s.seconds, s.card_mb) for s in trend])
    if grow >= GROWING_MB_PER_10_MIN:
        out.append(f"It does climb: about {grow:.0f} MB every 10 minutes{left_out}.")
    elif grow <= -GROWING_MB_PER_10_MIN:
        out.append(f"It falls: about {-grow:.0f} MB every 10 minutes{left_out}.")
    else:
        out.append(f"It is steady: {grow:+.0f} MB every 10 minutes{left_out}.")

    third = max(len(trend) // 3, 1)
    low_first, low_last = min(s.card_mb for s in trend[:third]), min(s.card_mb for s in trend[-third:])
    out.append(f"Lowest points: {low_first} MB in the first third, {low_last} MB in the last third.")
    if low_last - low_first >= GROWING_MB_PER_10_MIN:
        out.append(
            "Rising use can just be the world loading in as you travel. A leak is when the lowest points keep "
            "rising even after you return to a place you have already been."
        )

    parts: dict[str, list[tuple[float, float]]] = {
        "pipelines made (their code sits outside the pools, in the driver)": [(s.seconds, s.pipelines / 100) for s in trend],
        "kept mip textures": [(s.seconds, s.kept_mb) for s in trend],
    }
    for name in {n for s in trend for n in s.pools}:
        parts[name] = [(s.seconds, s.pools.get(name, 0)) for s in trend]
    movers = sorted(((slope_per_10_min(p), n) for n, p in parts.items()), reverse=True)
    movers = [(g, n) for g, n in movers if abs(g) >= 20]
    if movers:
        out.append("What moves the most (MB per 10 minutes; pipelines are per hundred made):")
        out += [f"  {n}: {g:+.0f}" for g, n in movers[:5]]
    else:
        out.append("No single part moves by more than 20 MB per 10 minutes.")
    return out
