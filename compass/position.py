"""Position and cost basis for one item: what the account holds, what it is
committed to, and what the held units cost (FIFO from the recorded trades).

Rules (scope spec §6.5, §6.6):

* the account inventory is truth.  If the ledger tracks more units than the
  account holds, the difference *left without a recorded sale* - it is
  reported as unattributable and the oldest lots are treated as gone (FIFO);
  if the account holds more than the ledger tracks, those units arrived
  without a recorded purchase and have **no** cost basis - never zero;
* trading-post sells net the 15% fee; manual sells are taken at the price
  entered (a vendor or a player pays no fee);
* a sale of units that were never bought on record has no profit to report;
  it is counted, not guessed.
"""

from __future__ import annotations

from .words import agreeing, counted

import datetime as _dt
from dataclasses import dataclass, field
from typing import Iterable

from .graph.book import price_for_net
from .graph.valuation import net_of_a_sale, share_of_a_sale
from .transactions import Transaction


@dataclass
class Lot:
    quantity: int
    unit_price: int | None      # None: arrived with no recorded price
    at: _dt.datetime | None
    source: str                 # "trading post" | "manual: bought" | "manual: arrived"


@dataclass
class Sale:
    """One sell (or manual departure) as the FIFO walk saw it."""

    transaction: Transaction
    units: int
    with_basis: int                          # units that had a recorded cost behind them
    cost: int                                # copper those units cost
    proceeds: int                            # copper received after fees (0 for a departure)
    fee: int                                 # copper the trading post took
    used: bool                               # left the account without a sale (forge, vendor, ...)

    @property
    def gain(self) -> int:
        return self.proceeds - self.cost if self.with_basis and not self.used else 0


@dataclass
class CostBasis:
    tracked: int = 0                         # units still held with a recorded origin
    priced: int = 0                          # of those, units with a known price
    basis: int = 0                           # copper paid for the priced units
    lots: list[Lot] = field(default_factory=list)
    realised: int = 0                        # net proceeds minus FIFO cost, for sells with a basis
    realised_units: int = 0
    sold_untracked: int = 0                  # units sold with no recorded purchase behind them
    left_unattributed: int = 0               # units that left the account with no recorded sale
    arrived_unrecorded: int = 0              # units held with no recorded purchase
    bought_units: int = 0
    bought_total: int = 0
    sold_units: int = 0
    sold_net: int = 0
    fees: int = 0                            # copper the trading post took on completed sells
    sales: list[Sale] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def average(self) -> float | None:
        return None if not self.priced else self.basis / self.priced

    @property
    def break_even(self) -> int | None:
        """The listing price at which one unit, after the 15% fee, gives its average cost back."""
        average = self.average
        return None if average is None else price_for_net(average)


def _order(transaction: Transaction) -> _dt.datetime:
    return transaction.at or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)


def fifo(transactions: Iterable[Transaction], *, held_now: int | None = None) -> CostBasis:
    """Walk the trades oldest first; what remains is the position's cost basis.

    ``held_now`` is what the account holds plus what is listed and in the
    delivery box.  When given, the ledger is reconciled against it.
    """
    basis = CostBasis()
    lots: list[Lot] = []
    for t in sorted(transactions, key=_order):
        if t.is_buy:
            source = "trading post" if t.source == "api" else f"manual: {t.manual_kind}"
            lots.append(Lot(t.quantity, t.unit_price, t.at, source))
            if t.unit_price is not None:
                basis.bought_units += t.quantity
                basis.bought_total += t.quantity * t.unit_price
            continue
        if not t.is_sell:
            continue
        remaining = t.quantity
        used = t.manual_kind == "left"
        # What this sale actually paid out, netted on the whole sale, because
        # that is how the trading post charges: the wiki says both fees are
        # "based on the total sale price".  One sale, one figure - and the lots
        # it was matched against take shares of that one figure, so the Item
        # screen and the Drops tab can never print two different nets for it.
        if t.unit_price is None:
            whole = None
        elif t.through_trading_post:
            whole = net_of_a_sale(t.unit_price, t.quantity)
        else:
            whole = t.quantity * t.unit_price
        fee_total = ((t.quantity * t.unit_price - whole)
                     if (t.through_trading_post and whole is not None) else 0)
        sale = Sale(t, t.quantity, 0, 0, 0, 0, used)
        if whole is not None and not used:
            basis.sold_units += t.quantity
            basis.sold_net += whole
            basis.fees += fee_total
            sale.fee = fee_total
        taken = 0
        while remaining > 0 and lots:
            lot = lots[0]
            take = min(remaining, lot.quantity)
            if lot.unit_price is not None:
                sale.with_basis += take
                sale.cost += take * lot.unit_price
                if whole is not None and not used:
                    share = share_of_a_sale(whole, t.quantity, taken, take)
                    sale.proceeds += share
                    basis.realised += share - take * lot.unit_price
                    basis.realised_units += take
            taken += take
            lot.quantity -= take
            remaining -= take
            if lot.quantity == 0:
                lots.pop(0)
        basis.sales.append(sale)
        if remaining > 0:
            if used:
                basis.left_unattributed += remaining
            else:
                basis.sold_untracked += remaining
    tracked = sum(lot.quantity for lot in lots)
    if held_now is not None:
        if tracked > held_now:
            gone = tracked - held_now
            basis.left_unattributed += gone
            basis.notes.append(f"{counted(gone, 'tracked unit')} {agreeing(gone, 'is', 'are')} not in the account any "
                               f"more and no sale was recorded: "
                               f"they left another way (vendor, forge, player trade, guild bank); the oldest lots are treated as gone")
            while gone > 0 and lots:
                take = min(gone, lots[0].quantity)
                lots[0].quantity -= take
                gone -= take
                if lots[0].quantity == 0:
                    lots.pop(0)
            tracked = sum(lot.quantity for lot in lots)
        elif held_now > tracked:
            basis.arrived_unrecorded = held_now - tracked
            basis.notes.append(f"{basis.arrived_unrecorded:,} of the {held_now:,} held arrived without a recorded purchase "
                               f"(drops, crafting, vendors, or before recording began): no cost basis for them")
    basis.lots = lots
    basis.tracked = tracked
    basis.priced = sum(lot.quantity for lot in lots if lot.unit_price is not None)
    basis.basis = sum(lot.quantity * lot.unit_price for lot in lots if lot.unit_price is not None)
    if basis.sold_untracked:
        basis.notes.append(f"{counted(basis.sold_untracked, 'unit')} {agreeing(basis.sold_untracked, 'was', 'were')} "
                           f"sold with no recorded purchase behind them: no profit is claimed for those")
    return basis


@dataclass
class Position:
    owned: int                               # in the account: materials, bank, shared slots, bags
    by_location: dict[str, int]
    listed: int                              # on the trading post, waiting for a buyer
    on_order: int                            # buy orders open (not owned yet)
    in_delivery: int                         # bought or returned, waiting in the delivery box
    reserved: int                            # committed to saved projects
    reserved_note: str
    holdings_note: str
    ledger_note: str

    @property
    def held(self) -> int:
        """Everything that is the account's: in it, listed, or in the delivery box."""
        return self.owned + self.listed + self.in_delivery

    @property
    def safe_to_sell(self) -> int:
        return max(0, self.owned - self.reserved)


__all__ = ["Lot", "Sale", "CostBasis", "Position", "fifo", "price_for_net"]
