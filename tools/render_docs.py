"""Regenerate the files that must never drift from the option table.

    python3 tools/render_docs.py

Rewrites ``config.example.json`` and the settings table inside ``README.md``
from :data:`gw2api.settings.OPTIONS`.  A test checks both are current, so a new
setting cannot be added without its documentation appearing too.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gw2api.settings import OPTIONS, write_example_config  # noqa: E402

START = "<!-- settings-table:start -->"
END = "<!-- settings-table:end -->"

SECTION_TITLES = {
    "": "Top level",
    "api": "`api` — which API and which version of it",
    "rate_limit": "`rate_limit` — how fast to ask",
    "retry": "`retry` — what to do when a request fails",
    "key_health": "`key_health` — deciding whether your key is broken",
    "cache": "`cache` — reusing data that has not changed",
    "sweep": "`sweep` — what to collect and how often",
    "storage": "`storage` — where data goes and how long it stays",
    "logging": "`logging` — what gets written down",
    "reference": "`reference` — the curated datasets Compass loads from files and websites",
    "market": "`market` — the market recorder: how often to snapshot prices, order books and holdings",
    "drops": "`drops` — where GW2 Black Box's drop archive is",
    "graph": "`graph` — the conversion graph: what you choose to override",
    "window": "`window` — the Compass window: which engine opens it, which port the local server uses",
    "drf": "`drf` — DRF's live feed: the token that lets Compass listen to your drops",
    "viewer": "`viewer` — a PC that only views what another PC publishes: the copy it keeps on its own disk",
    "karma": "`karma` — the karma add-on's files and ArcDPS's creature list on the PC you play on",
    "door": "`door` — the phone's door: how many rows one answer carries",
}


def _default(value: object) -> str:
    if value is None:
        return "_empty_"
    if value is True:
        return "`true`"
    if value is False:
        return "`false`"
    if isinstance(value, (list, dict)):
        import json
        return f"`{json.dumps(value)}`"
    return f"`{value}`"


def settings_table() -> str:
    lines: list[str] = []
    for section in SECTION_TITLES:
        options = [o for o in OPTIONS if o.section == section]
        if not options:
            continue
        lines.append(f"#### {SECTION_TITLES[section]}\n")
        lines.append("| Setting | Default | What it does |")
        lines.append("|---|---|---|")
        for option in options:
            description = " ".join(option.description.split())
            lines.append(f"| `{option.name}` | {_default(option.default)} | {description} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_readme() -> bool:
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"README.md is missing the {START} / {END} markers")
    before = text.split(START)[0]
    after = text.split(END)[1]
    updated = f"{before}{START}\n\n{settings_table()}\n{END}{after}"
    if updated == text:
        return False
    readme.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    write_example_config(ROOT / "config.example.json")
    changed = render_readme()
    print(f"config.example.json written; README {'updated' if changed else 'already current'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
