"""Three requirements a vendor offer can carry that the account can answer itself.

Most of the twelve hundred requirement sentences on record say something only a
person can check, and those stay "check in game".  Three shapes do not: an
expansion he either bought or did not, a WvW rank the account reports, and a
fractal level the account reports.  Answering those three turns "requires
Heart of Thorns (check in game)" into "you own Heart of Thorns", and turns a
road he cannot take into one that says so.

The patterns are deliberately narrow.  They were measured against the twelve
hundred wordings on this machine on 2026-09-12 and match exactly these:

* ``Guild Wars 2: Heart of Thorns`` and five other expansions - 277 offers
  between them.  This is the spelling that arrives: the addon database holds
  the wiki-link form ``[[Guild Wars 2: Heart of Thorns]]`` and the loader
  strips the markup, so matching only the link form answered none of them;
* ``End of Dragons to purchase`` - 18 offers;
* ``WvW rank 10,000 to purchase`` - 2 offers;
* ``Personal Fractal Level of 100`` - 1 offer.

Wordings that look like these and are not are left alone on purpose:

* ``account does not own Guild Wars 2: Heart of Thorns`` - 19 offers that
  exist *because* he has not bought it.  Reading it as a requirement would be
  exactly backwards;
* ``Heart of Thorns and Provisions Master 6th tier`` (65) and ``Heart of
  Thorns and completion of Knight of the Thorn`` (10) and ``Janthir Wilds and
  completion of Forms of the Thorn`` (4) - two things asked in one sentence;
* ``level 80 and world rank 14 or higher`` - the same again;
* ``previous acquisition by buying the relic from a Visions of Eternity relic
  vendor, by progressing ...`` (12) - prose that happens to name an expansion.

Every pattern is anchored at both ends, which is what refuses all of those.
A guess that reads like an answer is worse than a sentence that says to go and
look.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

#: Expansion names as the wiki writes them -> the flag /v2/account reports.
#: An expansion with no flag here is one the API does not report on, and this
#: says nothing about it rather than reporting it as unowned.
ACCESS_FLAGS: Mapping[str, str] = {
    "heart of thorns": "HeartOfThorns",
    "path of fire": "PathOfFire",
    "end of dragons": "EndOfDragons",
    "secrets of the obscure": "SecretsOfTheObscure",
    "janthir wilds": "JanthirWilds",
}

#: A flag that grants another one.  The wiki's API:2/account page documents
#: exactly one: "PathOfFire ... this flag also implies that the account has
#: access to Heart of Thorns", and of HeartOfThorns, "accounts that recieve
#: Heart of Thorns by purchasing Path of Fire will not have this flag set".
#:
#: This is not a nicety.  The owner's account reports GuildWars2, PathOfFire,
#: EndOfDragons, SecretsOfTheObscure and JanthirWilds and no HeartOfThorns, and
#: without this rule seventy-one vendor offers would have been blocked as
#: needing an expansion he has had for years.  Nothing else is assumed: no
#: other implication is documented, so none is invented.
IMPLIES: Mapping[str, tuple[str, ...]] = {
    "PathOfFire": ("HeartOfThorns",),
}

#: The expansions by name, for a pattern that names them rather than taking
#: whatever follows a colon: "Guild Wars 2: something new" must not be read as
#: an expansion nobody has heard of.
_NAMED = ("Heart of Thorns", "Path of Fire", "End of Dragons", "Secrets of the Obscure",
          "Janthir Wilds", "Visions of Eternity")

#: All four spellings that occur, and nothing else.  Anchored at both ends: that
#: is what refuses "account does not own ..." and "... and Provisions Master
#: 6th tier", which mean different things and must stay "check in game".
_EXPANSION = re.compile(
    r"^(?:\[\[)?(?:Guild Wars 2:\s*)?(" + "|".join(re.escape(n) for n in _NAMED) + r")"
    r"(?:\|[^\]]*)?(?:\]\])?(?:\s+to purchase)?$", re.I)
_WVW_RANK = re.compile(r"^WvW rank ([\d,]+)\s+to purchase$", re.I)
_FRACTAL_LEVEL = re.compile(r"^Personal Fractal Level of (\d+)$", re.I)


@dataclass(frozen=True)
class Gate:
    """What a requirement asks, and what the account says about it."""

    kind: str                  # expansion | wvw_rank | fractal_level
    says: str                  # the words for the line
    met: bool | None = None    # True, False, or None when the account cannot say
    short_by: int = 0          # how far off, for a rank or a level


def _number(said: str) -> int:
    return int(said.replace(",", ""))


def read(requirement: str, account: Any) -> Gate | None:
    """The one gate this sentence is, or None when it is not one of the three."""
    said = (requirement or "").strip()
    if not said:
        return None
    found = _EXPANSION.match(said)
    if found:
        return _expansion(found.group(1), account)
    found = _WVW_RANK.match(said)
    if found:
        return _rank("wvw_rank", "WvW rank", _number(found.group(1)),
                     getattr(account, "wvw_rank", None) if account is not None else None)
    found = _FRACTAL_LEVEL.match(said)
    if found:
        return _rank("fractal_level", "personal fractal level", _number(found.group(1)),
                     getattr(account, "fractal_level", None) if account is not None else None)
    return None


def _expansion(name: str, account: Any) -> Gate | None:
    """Owned, not owned, or an expansion the API says nothing about."""
    flag = ACCESS_FLAGS.get(name.strip().lower())
    if flag is None:
        return None                       # not a flag /v2/account reports; say nothing
    owned = getattr(account, "owns_expansion", None)
    if account is None or owned is None or not account.area_observed("account"):
        return Gate("expansion", f"requires {name}", None)
    if owned(flag) or any(owned(other) for other, grants in IMPLIES.items() if flag in grants):
        # Nothing: an expansion he owns is not news (block 11, section 7, his
        # item 26).  The gate is still met - what it feeds decides what to do
        # with that - and it simply has no words.
        return Gate("expansion", "", True)
    return Gate("expansion", f"needs {name}, which this account does not own", False)


def owned_because(requirement: str, account: Any) -> str:
    """Why an expansion this requirement names is his, in words, for whoever asks to see it checked (block 51,
    section 4) - a met expansion gate has no words of its own, because an expansion he owns is not news on a plan
    line.  "you own Heart of Thorns: the account reports PathOfFire and no HeartOfThorns, and PathOfFire grants
    Heart of Thorns"; "" when the requirement names no expansion the API reports, or he does not own it.
    """
    found = _EXPANSION.match((requirement or "").strip())
    if not found:
        return ""
    name = next((n for n in _NAMED if n.lower() == found.group(1).lower()), found.group(1))
    flag = ACCESS_FLAGS.get(name.lower())
    owned = getattr(account, "owns_expansion", None)
    if flag is None or account is None or owned is None:
        return ""
    if owned(flag):
        return f"you own {name}: the account reports {flag}"
    granted_by = [other for other, grants in IMPLIES.items() if flag in grants and owned(other)]
    if not granted_by:
        return ""
    return (f"you own {name}: the account reports {' and '.join(granted_by)} and no {flag}, and "
            f"{granted_by[0]} grants {name}")


def _rank(kind: str, label: str, wanted: int, has: int | None) -> Gate:
    """"reach WvW rank 300; you are rank 277, 23 to go"."""
    if has is None:
        return Gate(kind, f"needs {label} {wanted:,}; the account has not been read for it", None)
    if has >= wanted:
        return Gate(kind, f"you are {label} {has:,}, which is enough", True)
    short = wanted - has
    return Gate(kind, f"reach {label} {wanted:,}; you are {has:,}, {short:,} to go", False,
                short_by=short)


def shut_now(requirement: str) -> str:
    """Why an offer cannot be used today, or "" when nothing shuts it.

    One rule in one place, because two things ask it: the cost model, which
    blocks the route and says so on the line, and a plan line's fold, which
    leaves the way out altogether rather than offering him a vendor who is not
    there.  A festival is the only thing shut this way today; when Compass
    learns which festival is running, this is the one place that changes and
    both of them change with it.
    """
    said = (requirement or "").strip()
    if said and "festival" in said.lower():
        return f"only available during {said} - not assumed to be on"
    return ""


__all__ = ["Gate", "read", "shut_now", "owned_because", "ACCESS_FLAGS"]
