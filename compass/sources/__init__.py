"""Every reference source the data layer knows how to load.

``all_sources`` is the registry the command line and the store use.  Three
groups:

* ``curated`` - hand-obtained files copied from the NAS (Mystic Crafting)
* ``web``     - downloaded from websites and the wiki
* ``api``     - the ArenaNet datasets, when a client is available

The curated and web names must agree with ``gw2api.settings.KNOWN_REFERENCE_SOURCES``
and the api names with ``ARENANET_REFERENCE_SOURCES`` - tests check both - so
a source cannot exist without its settings being documented.
"""

from __future__ import annotations

from typing import Sequence

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import ReferenceSource
from .arenanet import ENDPOINTS, ArenaNetSource, ClientProvider, arenanet_sources
from .blacklion import DisclosureOfOddsSource
from .peu import PeuResearchSource
from .estreya import EstreyaEventsSource
from .mysticcrafting import MysticCraftingSource
from .wardrobe import WardrobeAnalyserSource
from .wiki import DropRatesSource, GemStoreSource, SalvageRatesSource
from .gemstore_catalogue import GemStoreCatalogueSource
from .wiki_gemstore_history import WikiGemStoreHistorySource
from .legendaries import LegendariesSource
from .map_icons import MapIconsSource
from .maps_without_tiles import MapsWithoutTilesSource
from .wiki_acquisition import WikiAcquisitionSource
from .wiki_events import WikiEventsSource
from .wiki_metas import WikiMetasSource
from .wiki_unlocks import WikiUnlocksSource
from .wiki_ranks import WikiRanksSource
from .wiki_achievement_parts import WikiAchievementPartsSource
from .wiki_spots import WikiSpotsSource
from .wiki_promotions import WikiPromotionsSource
from .wiki_requirements import WikiRequirementsSource
from ..rotations.source import SnowCrowsRotationsSource
from ..rotations.site_source import Aw2RotationsSource, GuildJenRotationsSource, MetaBattleRotationsSource
from ..routes.source import BlishPacksSource, RoutesSource

WEB_SOURCE_CLASSES = (
    EstreyaEventsSource, WardrobeAnalyserSource, DropRatesSource, SalvageRatesSource,
    WikiRequirementsSource, WikiAcquisitionSource, WikiPromotionsSource, WikiEventsSource, WikiSpotsSource,
    WikiMetasSource, WikiUnlocksSource, WikiRanksSource, WikiAchievementPartsSource,
    LegendariesSource,
    DisclosureOfOddsSource, GemStoreSource,
    # The game's own catalogue first, then every thing's own page: the history
    # load asks for the names the catalogue and the wiki's list hold (block 13).
    GemStoreCatalogueSource, WikiGemStoreHistorySource,
    # gw2efficiency's commerce blacklist is retired (block 43, section 5): its copy of 10 September is read where it
    # is (graph.loaders), never downloaded again - its package and repository are gone.
    PeuResearchSource, MapIconsSource, MapsWithoutTilesSource,
    # The three other build sites, read once at a game update (block 49) - before Snow Crows', whose pass offers
    # every site's builds in each character's pick list.
    MetaBattleRotationsSource, GuildJenRotationsSource, Aw2RotationsSource,
    # The rotations of the benchmark builds his bars match, read once per game build (rotation 1).
    SnowCrowsRotationsSource,
)


def curated_sources() -> list[ReferenceSource]:
    # His marker packs and the walked network built from them (block 44, section 2): local files - the packs first,
    # the network after them (RoutesSource.reads_first).
    return [MysticCraftingSource(), BlishPacksSource(), RoutesSource()]


def web_sources(enabled: Sequence[str] | None = None, http: HttpClient | None = None) -> list[ReferenceSource]:
    wanted = None if enabled is None else set(enabled)
    return [cls(http) for cls in WEB_SOURCE_CLASSES if wanted is None or cls.name in wanted]


def all_sources(
    settings: Settings | None = None,
    client_provider: ClientProvider | None = None,
    http: HttpClient | None = None,
    *,
    arenanet: Sequence[str] | None = None,
    web: Sequence[str] | None = None,
) -> list[ReferenceSource]:
    """Curated + enabled web sources + enabled ArenaNet datasets (the latter only with a client)."""
    sources: list[ReferenceSource] = curated_sources()
    if web is None:
        web = list(settings.reference.web_sources) if settings is not None else None
    sources.extend(web_sources(web, http))
    if client_provider is not None:
        if arenanet is None:
            arenanet = list(settings.reference.arenanet_sources) if settings is not None else [s.name for s in ENDPOINTS]
        sources.extend(arenanet_sources(arenanet, client_provider))
    return sources


def source_names() -> tuple[str, ...]:
    """Curated and web names - the ones the per-source settings maps accept."""
    return tuple(s.name for s in curated_sources()) + tuple(cls.name for cls in WEB_SOURCE_CLASSES)


def web_source_names() -> tuple[str, ...]:
    return tuple(cls.name for cls in WEB_SOURCE_CLASSES)


def arenanet_source_names() -> tuple[str, ...]:
    return tuple(s.name for s in ENDPOINTS)


__all__ = [
    "all_sources", "curated_sources", "web_sources", "source_names", "web_source_names",
    "arenanet_source_names", "WEB_SOURCE_CLASSES",
    "MysticCraftingSource", "EstreyaEventsSource", "WardrobeAnalyserSource", "ArenaNetSource",
    "DropRatesSource", "SalvageRatesSource", "WikiRequirementsSource", "WikiAcquisitionSource", "WikiPromotionsSource", "WikiEventsSource", "WikiMetasSource", "WikiUnlocksSource", "WikiRanksSource",
           "WikiAchievementPartsSource", "WikiSpotsSource", "LegendariesSource", "GemStoreSource", "DisclosureOfOddsSource",
    "GemStoreCatalogueSource", "WikiGemStoreHistorySource",
    "MapIconsSource", "MapsWithoutTilesSource", "SnowCrowsRotationsSource", "BlishPacksSource", "RoutesSource",
    "MetaBattleRotationsSource", "GuildJenRotationsSource", "Aw2RotationsSource",
]
