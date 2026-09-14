"""The Mystic Forge: one place, one chip, wherever a screen names it.

Every Mystic Forge in the game is the same forge, so a line says which one to
use rather than listing them.  Mistlock Sanctuary has a forge, a bank and a
trading post within a few steps and no crowd, and the passkey that opens it is
permanent; without a passkey the nearest is Lion's Arch's, beside Miyani.

This lives on its own so the Command Center and the Projects tab cannot drift
apart about it.  They did: the Command Center's forge line carried the Mistlock
chip while twenty-one rows of the Conflux plan said "any Mystic Forge, Lion's
Arch, Mystic Plaza" and carried no chip at all - and Mystic Plaza is a landmark
in the game data, not a waypoint, so the chip the board drew could never have
been ported to.

Both chat links were read out of reference/api-continents on 2026-09-13; both
passkeys out of the item data.
"""

from __future__ import annotations

import re
from typing import Any

#: What every screen calls the place.
FORGE_WHERE = "at a Mystic Forge"
#: The permanent passkey, and the two two-week ones, which count while held.
MISTLOCK_PASSKEYS = (81664, 81832, 81912)
MISTLOCK_WAYPOINT = "[&BPMJAAA=]"         # Mistlock Sanctuary Waypoint, Mistlock Sanctuary
TRADERS_FORUM_WAYPOINT = "[&BBAEAAA=]"    # Trader's Forum Waypoint, Lion's Arch

#: How the cost model spells the place before anybody reads it: "any Mystic
#: Forge", with or without a list of where they are.  Anchored at the start on
#: purpose: a clause that merely mentions a forge is not a direction to walk to
#: one.  One row of Coalescence quotes the wiki - "the wiki says: Jump into the
#: Mystic Forge in Lion's Arch" - and rewriting somebody else's sentence would
#: be putting our words in their mouth.
NAMES_A_FORGE = re.compile(r"^(?:at|any|in)\s+(?:a\s+|the\s+)?mystic\s+forge\b", re.I)


def forge_waypoint(account: Any) -> str:
    """The one waypoint to put on a forge line, from what he holds today."""
    if account is not None:
        for passkey in MISTLOCK_PASSKEYS:
            try:
                if account.owned_anywhere(passkey) > 0:
                    return MISTLOCK_WAYPOINT
            except Exception:              # noqa: BLE001 - an unread account is not a passkey
                break
    return TRADERS_FORUM_WAYPOINT


def names_a_forge(said: Any) -> bool:
    """Whether this clause is telling him to go to a Mystic Forge."""
    return bool(NAMES_A_FORGE.match(str(said or "").strip()))


def any_clause_names_a_forge(said: Any) -> bool:
    """Whether any clause of this "how" is a direction to a Mystic Forge."""
    return any(names_a_forge(part) for part in str(said or "").split(";"))


__all__ = ["FORGE_WHERE", "MISTLOCK_PASSKEYS", "MISTLOCK_WAYPOINT", "TRADERS_FORUM_WAYPOINT",
           "NAMES_A_FORGE", "forge_waypoint", "names_a_forge", "any_clause_names_a_forge"]
