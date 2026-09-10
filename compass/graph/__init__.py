"""The conversion graph (document 01), confirmed edges only for now.

Nodes are items, currencies and gold.  Edges are the ways one thing turns
into another: ``craft`` from the API's recipes, ``tp_buy`` / ``tp_sell``
from the recorder's order-book snapshots, ``vendor_sell`` from each item's
vendor value.  Curated edges (Mystic Forge, vendor purchases, containers)
come in a later step; until then a route that needs one ends in an honest
"unknown", never a zero.

Two questions, both quantity-aware:

* :meth:`Graph.value` - what is this stack worth if realised now?  A walk
  down the buy orders minus the 15% fee, the remainder to a vendor.
* :meth:`Graph.cost` - what is the cheapest way to obtain this many?  A walk
  up the sell listings against the crafting tree, recursively.
"""

from .curated import MysticCraftingData
from .drops import DropResearch
from .loaders import MarketData, ReferenceData
from .model import format_gold
from .places import Places
from .research import ForgeResearch
from .salvage import SalvageResearch
from .valuation import CostResult, Graph, ValueResult, net_after_fees

__all__ = ["Graph", "ReferenceData", "MarketData", "MysticCraftingData", "Places", "ForgeResearch", "DropResearch", "SalvageResearch",
           "ValueResult", "CostResult", "format_gold", "net_after_fees"]
