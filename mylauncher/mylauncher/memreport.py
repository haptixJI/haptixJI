"""Reading the engine's memory log.

With ``LARP_MEM_LOG=1`` the engine writes one long line about video memory
every ten seconds. This module pulls the numbers out of those lines and says
in plain words whether the card's memory use climbs while you play, and which
part of it grows. The wording of the lines is the engine's, so a line that
does not match is skipped and the report says how many it could read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECONDS_PER_LINE = 10  # the engine's interval with LARP_MEM_LOG=1
WARM_UP_SAMPLES = 18  # three minutes of loading are left out of the trend
GROWING_MB_PER_10_MIN = 100  # less than this over ten minutes counts as steady

_CARD = re.compile(r"on the card (\d+): (.*?); free in the layer's heaps there (\d+)")
_USE = re.compile(r"card's own memory in use (\d+) of a budget of (\d+)")
_NO_POOL = re.compile(r"in no pool \([^)]*\): (-?\d+)")
_POOL = re.compile(r"\s*([^,()]+?) (\d+)(?: \(kept mip textures (\d+)\))?\s*(?:,|$)")


@dataclass
class Sample:
    card_mb: int  # what the engine itself placed on the card
    in_use_mb: int  # what the system says the card holds for this program
    budget_mb: int
    outside_mb: int  # on the card but in none of the engine's pools
    free_in_heaps_mb: int
    pools: dict[str, int] = field(default_factory=dict)


def parse_line(line: str) -> Sample | None:
    card, use, outside = _CARD.search(line), _USE.search(line), _NO_POOL.search(line)
    if not (card and use):
        return None
    pools: dict[str, int] = {}
    for name, mb, kept in _POOL.findall(card.group(2)):
        pools[name.strip()] = int(mb)
        if kept:
            pools["kept mip textures"] = int(kept)
    return Sample(
        card_mb=int(card.group(1)),
        in_use_mb=int(use.group(1)),
        budget_mb=int(use.group(2)),
        outside_mb=int(outside.group(1)) if outside else 0,
        free_in_heaps_mb=int(card.group(3)),
        pools=pools,
    )


def parse(text: str) -> list[Sample]:
    return [s for s in (parse_line(line) for line in text.splitlines()) if s is not None]


def slope_per_10_min(values: list[int]) -> float:
    """Least-squares slope of ``values`` (one per log line), in MB per ten minutes."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = range(n)
    mean_x, mean_y = (n - 1) / 2, sum(values) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values))
    den = sum((x - mean_x) ** 2 for x in xs)
    per_line = num / den if den else 0.0
    return per_line * (600 / SECONDS_PER_LINE)


def _minutes(samples: int) -> str:
    return f"{samples * SECONDS_PER_LINE / 60:.0f} min"


def report(samples: list[Sample], lines_seen: int | None = None) -> list[str]:
    """The report, one line each."""
    if not samples:
        return [
            "No memory lines were found.",
            "Tick \"Memory log\" on the Advanced page, play for a few minutes, then close the game and press the button again.",
        ]
    out: list[str] = []
    use = [s.in_use_mb for s in samples]
    budget = samples[-1].budget_mb
    out.append(
        f"Read {len(samples)} memory lines, about {_minutes(len(samples))} of play."
        + (f" ({lines_seen - len(samples)} other lines skipped.)" if lines_seen and lines_seen > len(samples) else "")
    )
    out.append(
        f"Video memory in use: {use[0]} MB at the start, {use[-1]} MB at the end, {max(use)} MB at most, "
        f"of a budget of {budget} MB."
    )
    over = sum(1 for u in use if u > budget)
    if over:
        out.append(f"It was over the budget in {over} of {len(use)} lines ({over * SECONDS_PER_LINE // 60} min in total).")

    trend = samples[WARM_UP_SAMPLES:] if len(samples) >= WARM_UP_SAMPLES + 6 else samples
    left_out = len(samples) - len(trend)
    grow = slope_per_10_min(trend_values := [s.in_use_mb for s in trend])
    note = f" (the first {_minutes(left_out)} of loading is left out)" if left_out else ""
    if len(trend_values) < 6:
        out.append("Too short to tell a trend. Play for ten minutes or more.")
    elif grow >= GROWING_MB_PER_10_MIN:
        out.append(f"It does climb: about {grow:.0f} MB every 10 minutes{note}.")
    elif grow <= -GROWING_MB_PER_10_MIN:
        out.append(f"It falls: about {-grow:.0f} MB every 10 minutes{note}.")
    else:
        out.append(f"It is steady: {grow:+.0f} MB every 10 minutes{note}.")

    if len(trend) >= 6:
        parts = {"outside the engine's pools (driver, DLSS, swap chain, pipelines)": [s.outside_mb for s in trend]}
        names = {n for s in trend for n in s.pools}
        for name in names:
            parts[name] = [s.pools.get(name, 0) for s in trend]
        movers = sorted(((slope_per_10_min(v), n) for n, v in parts.items()), reverse=True)
        movers = [(g, n) for g, n in movers if abs(g) >= 20]
        if movers:
            out.append("What moves the most (MB per 10 minutes):")
            out += [f"  {n}: {g:+.0f}" for g, n in movers[:5]]
        else:
            out.append("No single part moves by more than 20 MB per 10 minutes.")
    return out
