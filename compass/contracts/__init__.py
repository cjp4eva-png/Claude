"""Data contracts: what each dataset must contain before it is used.

The contract is the specification, and the loader is tested against it - never
the other way round.  Four properties vanished from the wiki pull in a rewrite
and nobody noticed until a count guard fired on a different one; a fifth was
still missing after that.  A list of names in the code cannot catch its own
omissions, so the list lives here, in a file, and a test fails when the code and
this file differ by a single name.

Each contract says, per dataset:

* which named things must be present - a property, a table, a field;
* how many rows or pages each must have at least, taken from a real load;
* and, where it matters, which side a fact is keyed on.

Adoption checks a contract item by item and names what is missing.  It never
compares against a previous copy to do so, so a first load on a fresh machine
gets the same protection as the hundredth on this one.  The count-against-
previous check stays as a second net behind it.
"""

from .golden import Answer, Question, ask_all, load_questions
from .measure import measure
from .contract import (
    Contract,
    ContractResult,
    Requirement,
    check,
    contract_for,
    load_contracts,
)

__all__ = ["Contract", "ContractResult", "Requirement", "check", "contract_for", "load_contracts",
           "Answer", "Question", "ask_all", "load_questions", "measure"]
