"""Every reference source the data layer knows how to load.

``all_sources()`` is the registry the command line and the store use.  The
names must agree with ``gw2api.settings.KNOWN_REFERENCE_SOURCES`` - a test
checks that - so a source cannot exist without its cadence and auto-adopt
settings being documented.
"""

from __future__ import annotations

from ..pipeline import ReferenceSource
from .estreya import EstreyaEventsSource
from .mysticcrafting import MysticCraftingSource
from .wardrobe import WardrobeAnalyserSource


def all_sources() -> list[ReferenceSource]:
    return [MysticCraftingSource(), EstreyaEventsSource(), WardrobeAnalyserSource()]


def source_names() -> tuple[str, ...]:
    return tuple(s.name for s in all_sources())


__all__ = [
    "all_sources", "source_names",
    "MysticCraftingSource", "EstreyaEventsSource", "WardrobeAnalyserSource",
]
