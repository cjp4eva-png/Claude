"""The Wizard's Vault season: what it is called, and when it ends.

A Vault offer is capped per season rather than per day or per week, so a line
that says "up to 20 a season" has to be able to finish the sentence: twenty
between now and when?  The season is a public endpoint, refreshed with the
build and weekly, and this reads the copy on disk.

The cap itself is not here.  It is on the account's own listings, because the
public ones do not carry it and the addon database records none for the clover
offer at all.
"""

from __future__ import annotations

from ..everywhere import NO_SEASON_END  # the words live in the one lookup (block 14, 4d)

import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path

FILENAME = "wizardsvault.jsonl"
DATASET = "api-wizardsvault"


@dataclass(frozen=True)
class VaultSeason:
    """One season, as ArenaNet publishes it."""

    title: str = ""
    start: str = ""
    end: str = ""
    listings: int = 0
    objectives: int = 0

    @property
    def loaded(self) -> bool:
        return bool(self.title and self.end)

    def ends_on(self) -> _dt.date | None:
        try:
            return _dt.datetime.fromisoformat(self.end.replace("Z", "+00:00")).astimezone().date()
        except (ValueError, AttributeError):
            return None

    def ending_words(self, *, this_one: bool = False) -> str:
        """"this season ends 15 September", in the words a person uses.

        ``this_one`` is for a sentence that has already said the word season -
        "more than one season, this one ends 15 September" - so the date is
        formatted in one place however the sentence around it reads.
        """
        when = self.ends_on()
        if when is None:
            return NO_SEASON_END
        return f"{'this one' if this_one else 'this season'} ends {when.day} {when:%B}"

    @classmethod
    def load(cls, reference_dir: str | Path) -> "VaultSeason":
        path = Path(reference_dir) / DATASET / FILENAME
        if not path.is_file():
            return cls()
        try:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if not row.get("title"):
                        continue            # the header, or a row with no season in it
                    return cls(title=str(row.get("title") or ""),
                               start=str(row.get("start") or ""), end=str(row.get("end") or ""),
                               listings=len(row.get("listings") or ()),
                               objectives=len(row.get("objectives") or ()))
        except (OSError, ValueError):
            return cls()
        return cls()


__all__ = ["VaultSeason", "DATASET", "FILENAME"]
