"""Reading and writing the engine's ``settings.ini``.

The file is ``key = value`` lines under ``[section]`` headers, with ``;`` or
``#`` comments. It is kept as its lines, so changing a value replaces that one
line and every comment, blank line and unknown key stays as it was.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .branding import APP_NAME
from .schema import DEFAULT, Option

SECTION = "picture"

_HEADER = (
    f"; Written by {APP_NAME}.\n"
    "; `default` leaves the game's own value. Lines you add yourself are kept.\n"
)


def _entry(line: str) -> tuple[str, str] | None:
    """The key and value of a ``key = value`` line, else None."""
    text = line.strip()
    if not text or text[0] in ";#[":
        return None
    if "=" not in text:
        return None
    key, _, value = text.partition("=")
    for mark in (";", "#"):
        value = value.split(mark, 1)[0]
    return key.strip(), value.strip()


class IniFile:
    def __init__(self, text: str = "") -> None:
        self.bom = text.startswith("\ufeff")
        if self.bom:
            text = text[1:]
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.lines: list[str] = text.splitlines()

    @classmethod
    def load(cls, path: Path) -> "IniFile":
        """The file at ``path``; an empty one if it does not exist."""
        try:
            return cls(path.read_bytes().decode("utf-8", errors="replace"))
        except FileNotFoundError:
            return cls(_HEADER)

    def get(self, key: str) -> str | None:
        """The value of the key's last line, if it has one."""
        found = None
        for line in self.lines:
            entry = _entry(line)
            if entry and entry[0] == key:
                found = entry[1]
        return found

    def values(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in self.lines:
            entry = _entry(line)
            if entry:
                out[entry[0]] = entry[1]
        return out

    def set(self, key: str, value: str) -> None:
        """Put ``key = value`` in place of the key's last line; a new key goes
        at the end of its section, and the section at the end of the file."""
        new = f"{key} = {value}"
        for i in range(len(self.lines) - 1, -1, -1):
            entry = _entry(self.lines[i])
            if entry and entry[0] == key:
                self.lines[i] = new
                return
        header = f"[{SECTION}]"
        start = next((i for i, l in enumerate(self.lines) if l.strip() == header), None)
        if start is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.extend([header, new])
            return
        end = len(self.lines)
        for i in range(start + 1, len(self.lines)):
            if self.lines[i].strip().startswith("["):
                end = i
                break
        after = start
        for i in range(end - 1, start, -1):
            if _entry(self.lines[i]):
                after = i
                break
        self.lines.insert(after + 1, new)

    def to_text(self) -> str:
        body = self.newline.join(self.lines) + self.newline
        return ("\ufeff" if self.bom else "") + body

    def save(self, path: Path) -> None:
        """Write the file in one step, so a crash cannot leave half of it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(self.to_text())
            os.replace(temp, path)
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise


def read_values(path: Path, options: list[Option]) -> dict[str, str]:
    """The current value of every file option (``default`` when unset or when
    the file holds a value the option does not accept)."""
    ini = IniFile.load(path)
    values: dict[str, str] = {}
    for option in options:
        if option.at_launch:
            continue
        current = ini.get(option.key)
        values[option.key] = current if current is not None and option.accepts(current) else DEFAULT
    return values


def apply_values(ini: IniFile, options: list[Option], values: dict[str, str]) -> list[str]:
    """Set the options in ``ini`` from ``values``. Returns the keys it changed.

    A key that is not in the file and is wanted at default is left out, so a
    file at all defaults stays empty of keys. Unknown values are rejected.
    """
    changed: list[str] = []
    for option in options:
        if option.at_launch or option.key not in values:
            continue
        wanted = values[option.key]
        if not option.accepts(wanted):
            raise ValueError(f"{option.key}: {wanted!r} is not one of {', '.join(option.values)}")
        current = ini.get(option.key)
        if current is None and wanted == DEFAULT:
            continue
        if current != wanted:
            ini.set(option.key, wanted)
            changed.append(option.key)
    return changed
