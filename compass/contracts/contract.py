"""Reading a contract, and checking a dataset against it."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

CONTRACTS_DIR = Path(__file__).parent


@dataclass(frozen=True)
class Requirement:
    """One thing a dataset must contain."""

    name: str
    #: The smallest count that counts as present.  Taken from a real load, then
    #: cut back so ordinary drift does not trip it.
    minimum: int = 1
    #: For a fact: whether it is filed under the thing it describes ("subject")
    #: or under the thing it produces ("item").
    keyed_on: str = ""
    note: str = ""

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Requirement":
        return cls(name=str(raw["name"]), minimum=int(raw.get("minimum", 1)),
                   keyed_on=str(raw.get("keyed_on") or ""), note=str(raw.get("note") or ""))


@dataclass(frozen=True)
class Contract:
    """What one dataset must contain."""

    dataset: str
    what: str
    #: The named things, whatever they are called in this dataset.
    requires: tuple[Requirement, ...] = ()
    #: What each named thing is: "property", "table", "field", "file".
    unit: str = "item"
    #: A floor for the whole dataset, regardless of the parts.
    minimum_total: int = 0
    measured_at: str = ""

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(r.name for r in self.requires)

    def requirement(self, name: str) -> Requirement | None:
        for entry in self.requires:
            if entry.name == name:
                return entry
        return None

    def with_floors_set_aside(self, names: Iterable[str]) -> "Contract":
        """This contract with the named requirements' floors at 0 - each is still required to be there (block 47, (a):
        the refresh's ``Validation.floors_set_aside``; block 48, (a): ``check`` judges the copies in use the same way)."""
        from dataclasses import replace

        aside = {str(name) for name in names}
        if not aside:
            return self
        return replace(self, requires=tuple(replace(r, minimum=0) if r.name in aside else r for r in self.requires))

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Contract":
        return cls(dataset=str(raw["dataset"]), what=str(raw.get("what") or ""),
                   requires=tuple(Requirement.from_dict(r) for r in raw.get("requires") or ()),
                   unit=str(raw.get("unit") or "item"),
                   minimum_total=int(raw.get("minimum_total") or 0),
                   measured_at=str(raw.get("measured_at") or ""))


@dataclass
class ContractResult:
    """What a check found."""

    dataset: str
    missing: list[str] = field(default_factory=list)
    short: list[str] = field(default_factory=list)
    total: int = 0
    checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.missing and not self.short

    def describe(self) -> str:
        if self.ok:
            return f"contract satisfied ({self.checked} checked)"
        parts = []
        if self.missing:
            parts.append(f"{len(self.missing)} missing: " + ", ".join(self.missing[:4])
                         + ("..." if len(self.missing) > 4 else ""))
        if self.short:
            parts.append(f"{len(self.short)} short: " + "; ".join(self.short[:3])
                         + ("..." if len(self.short) > 3 else ""))
        return "contract NOT satisfied - " + "; ".join(parts)


def load_contracts(folder: Path | None = None) -> dict[str, Contract]:
    """Every contract in the repository, by dataset name."""
    folder = folder or CONTRACTS_DIR
    found: dict[str, Contract] = {}
    for path in sorted(folder.glob("*.json")):
        if path.stem == "golden-questions":
            continue                      # questions, not a contract
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"{path.name} is not a readable contract: {exc}") from exc
        contract = Contract.from_dict(raw)
        found[contract.dataset] = contract
    return found


def contract_for(dataset: str, folder: Path | None = None) -> Contract | None:
    return load_contracts(folder).get(dataset)


def check(contract: Contract, counts: Mapping[str, int], *, total: int | None = None) -> ContractResult:
    """One dataset against its contract, item by item.

    ``counts`` maps each named thing to how many of it the dataset holds.  A name
    the contract requires and the counts do not mention at all is missing; one
    present but below its floor is short.  Nothing here looks at a previous copy:
    a first load is checked exactly as a later one is.
    """
    result = ContractResult(dataset=contract.dataset, total=total if total is not None else sum(counts.values()))
    for requirement in contract.requires:
        result.checked += 1
        if requirement.name not in counts:
            result.missing.append(requirement.name)
            continue
        held = int(counts[requirement.name])
        if held < requirement.minimum:
            result.short.append(f"{requirement.name} {held:,} of {requirement.minimum:,}")
    if contract.minimum_total and result.total < contract.minimum_total:
        result.short.append(f"the whole dataset {result.total:,} of {contract.minimum_total:,}")
    return result


__all__ = ["Contract", "ContractResult", "Requirement", "check", "contract_for", "load_contracts",
           "CONTRACTS_DIR"]
