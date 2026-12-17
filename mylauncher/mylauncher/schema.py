"""The options the engine's settings file understands.

The list (keys, allowed values, environment variables) is data in
``schema.json``; this module loads it.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

# The value that leaves the game's own setting alone.
DEFAULT = "default"

# Options that are given at launch by an environment variable and never
# written to the settings file.
LAUNCH_ONLY = frozenset({"resolution"})


@dataclass(frozen=True)
class Option:
    key: str
    group: str
    label: str
    description: str
    env: str | None
    applies: str  # "now" while running, or "restart" at the next start
    choices: tuple[str, ...]

    @property
    def at_launch(self) -> bool:
        return self.key in LAUNCH_ONLY

    @property
    def values(self) -> tuple[str, ...]:
        """Every value the file accepts, the default first."""
        return (DEFAULT, *self.choices)

    def accepts(self, value: str) -> bool:
        return value in self.values


def schema_path() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)  # set inside a PyInstaller exe
    if bundled:
        return Path(bundled) / "mylauncher" / "schema.json"
    return Path(__file__).with_name("schema.json")


def load(path: Path | None = None) -> list[Option]:
    data = json.loads((path or schema_path()).read_text(encoding="utf-8"))
    return [
        Option(
            key=item["key"],
            group=item["group"],
            label=item["label"],
            description=item["description"],
            env=item.get("env"),
            applies=item["applies"],
            choices=tuple(item["choices"]),
        )
        for item in data["settings"]
    ]


def grouped(options: list[Option]) -> dict[str, list[Option]]:
    """Options by group, in the order the groups first appear."""
    groups: dict[str, list[Option]] = {}
    for option in options:
        groups.setdefault(option.group, []).append(option)
    return groups


def by_key(options: list[Option]) -> dict[str, Option]:
    return {option.key: option for option in options}
