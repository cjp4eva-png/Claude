"""Asking the golden questions of a dataset that has just been adopted.

A contract counts rows.  A golden question asks what the rows are for, and the
difference is the whole reason both exist: the acquisition pull once kept its
row count exactly while filing every fact under the wrong page, and no contract
in the world would have noticed.

With the refresh running by itself there is nobody to run ``check`` afterwards,
so the questions have to be part of adopting.  The order is: stage, contract,
put the new copy in place keeping the old one beside it, ask the questions that
name this dataset - and if any of them now answers differently, put the old
copy back.  What remains on disk is then always a copy that answered.

Only the questions that name the dataset are asked, and the world they need is
built only if one of them needs it.  A gem store refresh asks one question that
reads one file; a wiki pull asks the ones that walk a plan, and pays for it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from gw2api.observability import get_logger
from gw2api.settings import Settings

from .contracts import Question, ask_all, load_questions

#: Questions that only read a file under the reference folder need none of the
#: expensive world: no graph, no plan, no account.  Everything else does.
_CHEAP_KEYS = frozenset({"reference_dir", "state_dir"})


def questions_about(dataset: str, questions: list[Question] | None = None) -> list[Question]:
    """The golden questions that name this dataset among what they need."""
    return [q for q in (questions if questions is not None else load_questions())
            if dataset in (q.needs or ())]


def build_world(settings: Settings) -> dict[str, Any]:
    """Everything the questions can ask of, built once and handed round.

    The same world the ``check`` command builds, in one place so the two can
    never drift into asking different things of the same data.
    """
    from .account import AccountState
    from .contracts.golden import _plain  # noqa: F401 - imported for its side-effect-free presence
    from .graph.factory import build_graph
    from .projects import (EarnedTable, Index as ProjectIndex, RequirementData, load_gw2app_sources,
                           load_minis, load_wardrobe_sources, load_wiki_item_ids)
    from .sources.arenanet import read_rows
    from .own_reads import own_account_root
    from .sources.wiki_acquisition import load_acquisition_text

    reference = Path(settings.reference.directory)
    graph = build_graph(settings)
    data = RequirementData.load(reference)
    earned = EarnedTable.load(settings.storage.state_directory)

    def rows_of(name: str, filename: str) -> dict[int, Any]:
        path = reference / name / filename
        if not path.is_file():
            return {}
        return {int(r["id"]): r for r in read_rows(path) if r.get("id") is not None}

    return {
        "requirements": data,
        "graph": graph,
        # So a question that builds a plan can price what that plan pays in,
        # on demand, the way every other reader of the rates does.
        "settings": settings,
        "masteries": rows_of("api-masteries", "masteries.jsonl"),
        "achievements": rows_of("api-achievements", "achievements.jsonl"),
        "account": AccountState.load(settings.storage.directory, own=own_account_root(settings)),
        "earned": earned,
        "acquisition_text": load_acquisition_text(reference),
        "reference_dir": str(reference),
        "state_dir": str(settings.storage.state_directory),
        "index": ProjectIndex(graph, minis=load_minis(reference), requirements=data,
                              wardrobe=load_wardrobe_sources(reference),
                              gw2app=load_gw2app_sources(reference), earned=earned,
                              wiki_ids=load_wiki_item_ids(data)),
    }


def _needs_the_world(questions: list[Question]) -> bool:
    """Whether any of these questions reads more than a file on disk.

    Asked by trying them against a world that holds only the folder names: one
    that cannot be answered that way says so, and that is the signal to build
    the expensive world and ask again.  Nothing is decided from the cheap
    attempt - it is only ever used to decide whether to pay.
    """
    return True if not questions else any(q.id not in _FILE_ONLY for q in questions)


#: The questions that read one file under the reference folder and nothing else.
#: Kept as a list rather than guessed at, because guessing wrong means either
#: building a graph for a gem store refresh or asking a plan question of a world
#: that has none.
_FILE_ONLY = frozenset({
    "blacklion-chest-guaranteed-slots",
    "gemstore-copper-fed-price",
    "blacklist-arcane-orb",
    "estreya-dragonstorm-waypoint",
    "wizards-vault-mystic-clover-cost",
    "wizards-vault-season-dates",
    "storm-wizard-acquisition-sentence",
    "peu-rich-orichalcum-vein",
    "peu-best-node-farm",
    "waypoint-icon-is-the-games-own",
    # The maps-without-tiles list and the picture it carries (block 34, section 6).
    "eternitys-garden-is-drawn-on-its-picture",
    "mistlock-sanctuary-is-drawn-by-the-service",
})


#: The two datasets that can carry a recipe for something the owner has already
#: told Compass about.  Nothing else can disagree with him.
RECIPE_SOURCES = frozenset({"wiki-requirements", "mysticcrafting"})


def note_recipe_disagreements(settings: Settings, dataset: str, *, logger: Any = None) -> list[Any]:
    """Write down where the wiki or the addon now disagree with one of his recipes.

    Asked at adoption because that is the only moment their answer can change,
    and read by every screen afterwards.  Cheap in the ordinary case: with no
    recipes of his own there is nothing to compare, and the expensive wiki file
    is never opened.
    """
    log = logger or get_logger("reference")
    if dataset not in RECIPE_SOURCES:
        return []
    from .recipes import Disagreements, RecipeBook, compare_with_others

    try:
        book = RecipeBook.load(settings.storage.state_directory)
        if not book.live:
            return []
        from .graph.curated import MysticCraftingData
        from .projects import RequirementData

        found = compare_with_others(book, curated=MysticCraftingData.load(settings.reference.directory),
                                   requirements=RequirementData.load(settings.reference.directory))
        Disagreements(found, path=Disagreements.file(settings.storage.state_directory)).save()
    except Exception as exc:  # noqa: BLE001 - a comparison is never worth losing an adoption over
        log.warning("could not compare your own recipes with %s: %s", dataset, exc)
        return []
    if found:
        log.info("%s now lists a different recipe from yours for: %s", dataset,
                 ", ".join(d.output for d in found))
    return found


def verifier(settings: Settings, *, logger: Any = None,
             world_builder: Callable[[Settings], dict[str, Any]] | None = None) -> Callable[[str], list[str]]:
    """A function the pipeline calls the moment a dataset has been put in place.

    It returns the questions that no longer answer as written down, in words a
    person can read; an empty list means the new copy answered everything the
    old one did.  The world is built at most once, and only if a question needs
    more than a file.
    """
    log = logger or get_logger("reference")
    built: dict[str, Any] = {}

    def ask(dataset: str) -> list[str]:
        # Before the questions: whether what was just adopted now says something
        # different from a recipe of his.  It decides nothing - his recipe goes
        # on being planned with - it only writes down that the two disagree, so
        # the plan can say so and he can choose.
        note_recipe_disagreements(settings, dataset, logger=log)
        questions = questions_about(dataset)
        if not questions:
            return []
        world: dict[str, Any] = {"reference_dir": str(settings.reference.directory),
                                 "state_dir": str(settings.storage.state_directory)}
        if any(q.id not in _FILE_ONLY for q in questions):
            if not built:
                try:
                    built.update((world_builder or build_world)(settings))
                except Exception as exc:  # noqa: BLE001 - a world that will not build is not a refusal
                    log.warning("could not build the world to ask about %s: %s", dataset, exc)
                    return []
            world = dict(built)
        failures = []
        for answer in ask_all(world, include_pending=True, questions=questions):
            if not answer.ok and answer.state != "waiting":
                failures.append(f"{answer.question.asks} wants \"{answer.question.answer}\"; "
                                f"got \"{answer.got}\"")
        if failures:
            log.warning("%s: %d golden question(s) no longer answer as written down", dataset, len(failures))
        return failures

    return ask


__all__ = ["verifier", "questions_about", "build_world", "note_recipe_disagreements", "RECIPE_SOURCES"]
