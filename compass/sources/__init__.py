"""Every reference source the data layer knows how to load.

``all_sources`` is the registry the command line and the store use.  The
hand-obtained sources must agree with ``gw2api.settings.KNOWN_REFERENCE_SOURCES``
and the ArenaNet ones with ``ARENANET_REFERENCE_SOURCES`` - tests check both -
so a source cannot exist without its settings being documented.
"""

from __future__ import annotations

from typing import Sequence

from gw2api.settings import Settings

from ..pipeline import ReferenceSource
from .arenanet import ENDPOINTS, ArenaNetSource, ClientProvider, arenanet_sources
from .estreya import EstreyaEventsSource
from .mysticcrafting import MysticCraftingSource
from .wardrobe import WardrobeAnalyserSource


def curated_sources() -> list[ReferenceSource]:
    return [MysticCraftingSource(), EstreyaEventsSource(), WardrobeAnalyserSource()]


def all_sources(
    settings: Settings | None = None,
    client_provider: ClientProvider | None = None,
    *,
    arenanet: Sequence[str] | None = None,
) -> list[ReferenceSource]:
    """Curated sources, plus the enabled ArenaNet datasets when a client is available."""
    sources: list[ReferenceSource] = curated_sources()
    if client_provider is not None:
        enabled = list(arenanet) if arenanet is not None else (
            list(settings.reference.arenanet_sources) if settings is not None else [s.name for s in ENDPOINTS]
        )
        sources.extend(arenanet_sources(enabled, client_provider))
    return sources


def source_names() -> tuple[str, ...]:
    return tuple(s.name for s in curated_sources())


def arenanet_source_names() -> tuple[str, ...]:
    return tuple(s.name for s in ENDPOINTS)


__all__ = [
    "all_sources", "curated_sources", "source_names", "arenanet_source_names",
    "MysticCraftingSource", "EstreyaEventsSource", "WardrobeAnalyserSource", "ArenaNetSource",
]
