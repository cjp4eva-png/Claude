"""GW2 Compass — the parts that sit above the ArenaNet API client.

This package starts with the **reference store** (external-data-layer spec,
build-order step 1): fetch once, store locally, refresh on a schedule, and
never let a failed refresh look like current data.

    python -m compass init        create the settings file
    python -m compass refresh     pull every source that is due
    python -m compass status      what is loaded, which version, how old
    python -m compass review X    show a held-back update before adopting it
    python -m compass adopt X     put a held-back update into use
"""

from .manifest import Manifest, SourceEntry
from .pipeline import ReferenceSource, ReferenceStore, RefreshOutcome

__all__ = ["Manifest", "SourceEntry", "ReferenceSource", "ReferenceStore", "RefreshOutcome"]
