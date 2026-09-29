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
from .drops import COLUMNS as DROPS_COLUMNS, _day_words

TITLE = "Settings"
ALERTS_TITLE = "Drop alerts"
#: The Drop alerts subline (block 34, section 4 (e): the design chat's sentence, for his yes).
#: Its last part said the sound played on DEDICATED-PC "until Compass runs on the computer you
#: play on" - stale since block 17, when it came to the PC he plays on.
ALERTS_SUB = ("five rules, each on or off on its own, each with its own threshold and its own "
              "sound · they are five separate alerts, not tiers: the numbers are labels · "
              "the sound plays on the computer you play on")
SILENCE_SUB = "the alerts that sounded, newest first"
SILENCE_TITLE = "What the alerts did"
#: What the alerts did (block 19, section 6; block 24, section 6, his words of 25
#: September: "I dont give a fuck about the silent ones on that box"): only the
#: alerts that SOUNDED, at most ten, newest first, under the Drops tab's day
#: headings and in its columns.  The log keeps every judgement, the silent ones
#: with their reason, so "why did it not sound" is still answered from the file.
SOUNDED_AT_MOST = 10
NONE_SOUNDED = "no alert has sounded yet"
#: The Drops tab's own columns (time, the icon, what, how many, worth), then what
#: the alert did.
DID = ("said", "what the alert did")
SILENCE_COLUMNS = (*DROPS_COLUMNS[:5], DID)
#: The Drop alerts box's state line (block 19, section 6, 109; his words: "it
#: should tell me it saved after clicking it").
SAVED = "saved {when} · {rules}"
RULE_ON = "alert {number} on at {threshold} with {sound}"
NO_SOUND_CHOSEN = "no sound"
NOT_SAVED = "not saved: {why}"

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


def _numbers(numbers: Sequence[int]) -> str:
    """"alerts 2 to 5", "alert 3", "alerts 2, 4 and 5"."""
    numbers = sorted(numbers)
    if len(numbers) == 1:
        return f"alert {numbers[0]}"
    if numbers == list(range(numbers[0], numbers[-1] + 1)):
        return f"alerts {numbers[0]} to {numbers[-1]}"
    return "alerts " + ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"


def _coin_short(copper: int) -> str:
    """"1g", "1g 05s", "5s 00c"... the short written form the page draws as coins:
    the noughts at the end cut, as a plan's amounts are written."""
    gold, silver, cop = int(copper) // 10000, (int(copper) // 100) % 100, int(copper) % 100
    if gold and not silver and not cop:
        return f"{gold:,}g"
    if gold and not cop:
        return f"{gold:,}g {silver:02d}s"
    if gold:
        return f"{gold:,}g {silver:02d}s {cop:02d}c"
    if silver and not cop:
        return f"{silver}s"
    if silver:
        return f"{silver}s {cop:02d}c"
    return f"{cop}c"


def saved_at_of(path: Any) -> str | None:
    """When he last saved his alerts: the newest rule's own stamp - every save stamps
    the rule it changed, as his 14:29:24 of 24 September - because the file's time
    moves with every merge between the PCs too.  The file's time only for a file
    whose rules carry no stamp; None for no file."""
    import json
    from pathlib import Path

    path = Path(path)
    try:
        rules = json.loads(path.read_text(encoding="utf-8")).get("rules") or []
        stamps = [str(rule["changed_at"]) for rule in rules if isinstance(rule, dict) and rule.get("changed_at")]
        if stamps:
            return max(stamps, key=lambda at: _dt.datetime.fromisoformat(at.replace("Z", "+00:00")))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    try:
        return _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc).isoformat()
    except OSError:
        return None


def state_words(alerts: Alerts, saved_at: Any = None) -> str:
    """"saved 14:29:24 · alert 1 on at 1g with levelup.wav · alerts 2 to 5 off": the
    box's saved state, from the page's load and after every save; the amounts
    in the words the page draws as coins."""
    parts = [RULE_ON.format(number=rule.number, threshold=_coin_short(rule.threshold),
                            sound=rule.sound or NO_SOUND_CHOSEN) for rule in alerts.rules if rule.on]
    off = [rule.number for rule in alerts.rules if not rule.on]
    if off:
        parts.append(_numbers(off) + " off")
    said = " · ".join(parts)
    from gw2api.clock import drop_clock

    when = drop_clock(saved_at) if saved_at else ""
    return SAVED.format(when=when, rules=said) if when else said


def build(alerts: Alerts, *, sounds: Mapping[str, bool] | None = None,
          log: Sequence[Mapping[str, Any]] = (), logon: Mapping[str, Any] | None = None,
          saved_at: Any = None, watches: Iterable[Any] = (),
          items: Mapping[int, Any] | None = None) -> dict[str, Any]:
    """The Settings screen: the drop alerts, then his watches right under them (block 34,
    section 4), then what the alerts did."""
    from ..logon import SWITCH
    from .watches import settings_section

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
                   "how_many": HOW_MANY, "state": state_words(alerts, saved_at),
                   "not_saved": NOT_SAVED},
        "watches": settings_section(watches, items=items, sounds=sounds),
        "silence": {"title": SILENCE_TITLE, "subline": SILENCE_SUB, **what_the_alerts_did(log)},
    }


def _one_each(log: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Each judgement once: a window that starts judges the day again and writes it
    again (found in block 19); the newest writing of a row stands."""
    seen: set[tuple[Any, ...]] = set()
    out = []
    for row in log:
        key = (row.get("at"), row.get("item_id"), row.get("quantity"))
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def what_the_alerts_did(log: Sequence[Mapping[str, Any]], *, now: _dt.datetime | None = None) -> dict[str, Any]:
    """The alerts that sounded, newest first, at most ten, each with its day in the
    Drops tab's words ("today", "Thursday 24 September") and how many came; the
    column heads; "no alert has sounded yet" when none has.  Nothing about the
    silent ones (block 24, section 6)."""
    rows = _one_each(log)
    sounded = [_log_row(row, now=now) for row in rows if row.get("rule")][:SOUNDED_AT_MOST]
    return {"rows": sounded, "none": "" if sounded else NONE_SOUNDED,
            "columns": [{"key": key, "label": label} for key, label in SILENCE_COLUMNS]}


#: A wallet currency's row: the Drops tab's words where the worth would be, and
#: why it never sounds, said once (block 15, section 1b; list item 86).
NOT_A_DROP_AT_ALL = "not a drop"
#: The reasons the log holds for a wallet currency: since this block, before it,
#: and the oldest rows' "not a drop: it is not a drop", which was what Astral
#: Acclaim, Volatile Magic and Unbound Magic read before block 10.
_A_CURRENCYS_REASONS = (NOT_A_DROP.format(why=A_CURRENCY), NOT_A_DROP.format(why=A_CURRENCY_BEFORE),
                        NOT_A_DROP.format(why="it is not a drop"))


def _a_currency(row: Mapping[str, Any]) -> bool:
    """A wallet currency or coin: the log rows carry no kind, so the reason and the
    name say it."""
    from ..alerts import A_CURRENCY_BEFORE, A_WALLET_CURRENCY, COIN_ITSELF

    why = str(row.get("silent_because") or "")
    if row.get("currency") is not None:
        return bool(row.get("currency"))
    return (any(words in why for words in (A_WALLET_CURRENCY, COIN_ITSELF, A_CURRENCY_BEFORE))
            or str(row.get("name") or "") == "Coin" or why.startswith(("not a drop: spent ", "not a drop: exchanged ")))


def _log_row(row: Mapping[str, Any], *, now: _dt.datetime | None = None) -> dict[str, Any]:
    """One judged drop, in the panel's words: the clock his, off the row's own
    UTC stamp (it once cut "10:10" out of a stamp the Drops tab read as 06:10);
    its day in the Drops tab's own words, and how many came, as the log keeps it
    (block 24, section 6)."""
    from gw2api.clock import drop_clock, local_day

    at = str(row.get("at") or "")
    why = str(row.get("silent_because") or "")
    currency = why in _A_CURRENCYS_REASONS
    day = local_day(at) or at[:10]
    return {"at": drop_clock(at) or at, "day": day, "day_words": _day_words(day, now),
            "quantity": row.get("quantity"),
            "name": str(row.get("name") or ""), "worth": row.get("worth"),
            # The Drops tab's own item chip draws every name here (block 19, 6):
            # which thing, its picture and rarity; a currency has no item screen.
            "item_id": None if _a_currency(row) else row.get("item_id"),
            "currency": _a_currency(row),
            "currency_id": int(row.get("item_id") or 0) if _a_currency(row) else 0,
            "icon": str(row.get("icon") or ""), "rarity": str(row.get("rarity") or ""),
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
