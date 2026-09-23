"""Settings, and the one section it has so far: the drop alerts.

Five rules, each on or off on its own, each with its own threshold and its own
sound.  They are not tiers: alert 3 is not louder or more important than alert
1, it is simply the third rule he wrote, and the number beside it is a label.

The band is here too, because it is the other half of the same thing: when one
sounds, this is what he sees at the top of whichever screen he is on, and it
stays there until he dismisses it.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Mapping, Sequence

from ..alerts import (A_CURRENCY, A_CURRENCY_BEFORE, A_WALLET_CURRENCY, Alerts, Fired, HOW_MANY,
                      NOT_A_DROP)
from .ages import clock

TITLE = "Settings"
ALERTS_TITLE = "Drop alerts"
ALERTS_SUB = ("five rules, each on or off on its own, each with its own threshold and its own "
              "sound · they are five separate alerts, not tiers: the numbers are labels · "
              "until Compass runs on the computer you play on, the sound plays here on "
              "DEDICATED-PC and Black Box keeps sounding its own alerts where you are")
SILENCE_SUB = ("every drop is judged, and one that made no sound says why · "
               "kept in state/alerts/log.jsonl with the ones that fired")
SILENCE_TITLE = "What the alerts did"

ON, OFF = "on", "off"
THRESHOLD = "worth at least"
SOUND = "sound"
NO_SOUND_YET = "no sound imported yet"
IMPORT = "import a .wav"

#: The band, in the words of the owner's board.
DISMISS = "dismiss"
MORE_TODAY = "{count:,} more today"


def rules_for(alerts: Alerts, *, sounds: Mapping[str, bool] | None = None) -> list[dict[str, Any]]:
    """The five rules as the screen shows them, in their own order."""
    have = dict(sounds or {})
    return [{"number": rule.number, "label": f"Alert {rule.number}", "on": rule.on,
             "threshold": rule.threshold, "sound": rule.sound,
             "sound_missing": bool(rule.sound) and have.get(rule.sound) is False,
             "sound_text": rule.sound or NO_SOUND_YET,
             "import": IMPORT}
            for rule in alerts.rules]


def build(alerts: Alerts, *, sounds: Mapping[str, bool] | None = None,
          log: Sequence[Mapping[str, Any]] = (), logon: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The Settings screen."""
    from ..logon import SWITCH

    said = dict(logon or {})
    return {
        "title": TITLE,
        # Start Compass when Windows starts (block 16, section 7): the switch, and
        # the command Windows holds for it when it is on.
        "logon": {"switch": SWITCH, "on": bool(said.get("on")), "command": str(said.get("command") or ""),
                  "problem": str(said.get("problem") or "")},
        "alerts": {"title": ALERTS_TITLE, "subline": ALERTS_SUB,
                   "rules": rules_for(alerts, sounds=sounds),
                   "threshold_label": THRESHOLD, "sound_label": SOUND,
                   "how_many": HOW_MANY},
        "silence": {"title": SILENCE_TITLE, "subline": SILENCE_SUB,
                    "rows": [_log_row(row) for row in log]},
    }


#: A wallet currency's row: the Drops tab's words where the worth would be, and
#: why it never sounds, said once (block 15, section 1b; list item 86).
NOT_A_DROP_AT_ALL = "not a drop"
#: The reasons the log holds for a wallet currency: since this block, before it,
#: and the oldest rows' "not a drop: it is not a drop", which was what Astral
#: Acclaim, Volatile Magic and Unbound Magic read before block 10.
_A_CURRENCYS_REASONS = (NOT_A_DROP.format(why=A_CURRENCY), NOT_A_DROP.format(why=A_CURRENCY_BEFORE),
                        NOT_A_DROP.format(why="it is not a drop"))


def _log_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """One judged drop, in the panel's words: the clock his, off the row's own
    UTC stamp (it once cut "10:10" out of a stamp the Drops tab read as 06:10)."""
    from gw2api.clock import drop_clock, local_day

    at = str(row.get("at") or "")
    why = str(row.get("silent_because") or "")
    currency = why in _A_CURRENCYS_REASONS
    return {"at": drop_clock(at) or at, "day": local_day(at) or at[:10],
            "name": str(row.get("name") or ""), "worth": row.get("worth"),
            "worth_words": A_WALLET_CURRENCY if currency else "",
            "rule": row.get("rule"),
            "said": (f"Alert {row['rule']} sounded" if row.get("rule")
                     else (NOT_A_DROP_AT_ALL if currency else why)),
            "sounded": bool(row.get("rule"))}


def band(fired: Sequence[Fired], *, now: _dt.datetime | None = None) -> dict[str, Any] | None:
    """The band at the top of every screen, or nothing when none sounded today.

    The newest alert that sounded is the band; the rest of the day's are folded
    behind it.  It stays until he dismisses it - a thing that vanishes on its
    own is a thing he can miss.
    """
    sounded = [one for one in fired if one.sounded]
    if not sounded:
        return None
    newest = sounded[-1]
    others = sounded[:-1]
    when = newest.at
    try:
        at = _dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone()
        said = f"today {at:%H:%M:%S}"         # a drop's time keeps its seconds (block 16, 2)
    except (TypeError, ValueError):
        said = when
    return {
        "label": f"Alert {newest.rule}",
        "name": newest.name, "rarity": newest.rarity, "icon": newest.icon,
        # Which item the band is about, so its name carries the one shared icon
        # like every other name on every other screen (block 11, section 11).
        "item_id": newest.item_id,
        "quantity": newest.quantity, "worth": newest.worth,
        "who": " · ".join(p for p in (newest.character, newest.map_name) if p),
        "when": said, "sound": newest.sound, "dismiss": DISMISS,
        "more": MORE_TODAY.format(count=len(others)) if others else "",
        "others": [{"name": o.name, "rarity": o.rarity, "worth": o.worth,
                    "item_id": o.item_id, "icon": o.icon,
                    "who": " · ".join(p for p in (o.character, o.map_name) if p),
                    "rule": o.rule} for o in reversed(others)],
        "key": f"{newest.at}|{newest.item_id}",
    }


__all__ = ["build", "band", "rules_for", "TITLE", "ALERTS_TITLE", "ALERTS_SUB", "SILENCE_TITLE",
           "SILENCE_SUB", "DISMISS", "MORE_TODAY", "NO_SOUND_YET", "IMPORT", "THRESHOLD"]
