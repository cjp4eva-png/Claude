# GW2 Compass — Scope & Design Specification

Version 1.0 · September 2026
Supersedes the ad-hoc feature list. Companion documents:
- `01-conversion-graph-model.md` — the valuation engine
- `02-black-lion-chest-ev-model.md` — probabilistic container EV
- `03-api-client-spec.md` — the ArenaNet API client (already built)
- `05-external-data-layer-spec.md` — fetching, storing and versioning everything that is *not* the ArenaNet API
- `gw2-api-v2-full-review.md` — endpoint reference

---

## 0. Reader orientation

The project owner is **not a developer**. This document is written for the
implementing agent, but every instruction that would normally be left implicit for a
professional developer is stated explicitly. Where a decision is the owner's to make,
it is marked **OWNER DECISION** and must be surfaced as a question, not guessed.

Compass replaces an existing application (GW2EI) that the owner built, ran, and
stopped using. The failure modes of that application are documented here because
avoiding them *is* the specification.

---

## 1. What Compass is

**A decision engine for one Guild Wars 2 account, with a calm interface.**

The owner's job is demanding; game time is for relaxing. The application's primary
value is **offloading the thinking** — being told what to do next without holding
three hundred steps in working memory or making decisions. It is not primarily a
gold-optimisation spreadsheet. Calm is a functional requirement, not a nicety.

Secondary but real: Compass is a **market instrument**. Flipping, market-making, and
knowing the true realisable value of holdings were core reasons the predecessor
existed and remain core goals.

### The four questions Compass answers

1. **What should I do next?** — toward my saved goals, right now, given where I am and what time it is.
2. **What is this item worth, and what's my position in it?** — realisable value, cost basis, what's committed.
3. **What's the cheapest route to X?** — craft, buy, earn, gamble, or complete a collection.
4. **Should I buy or sell this?** — depth, fees, velocity, and my break-even.

Everything in the application serves one of these four. A feature that serves none
of them does not belong.

---

## 2. Why the predecessor failed

Documented so the same failures are not reproduced. All observed directly.

| Failure | Cause | Requirement it generates |
|---|---|---|
| Went unused despite working | 16 tabs, same data in 4+ places, nothing led anywhere | Five screens max; one question each |
| Flip scanner useless | Ranked on naive spread; junk listings (1 unit at 10,000g) topped every result. Depth and confidence were *displayed* but not *used* | Depth, velocity and confidence gate what appears, not decorate it |
| Multi-project never worked | Arithmetic overflow whenever two projects were active | Multi-project designed in from day one, not bolted on |
| Craft-vs-buy dead on legendaries | Mystic Forge recipes absent from the API | Curated data layer loaded up front |
| Work Queue never worked | Tried to hold persistent stateful task copies reconciled against a changing account | Recompute from live state; never mirror it |
| Assistant Package unusable | 82MB manual export/upload ritual across 31 files | MCP connector instead |
| Slow tab loads | Recomputing thousands of rows against live prices on every switch | Local data resident; only prices live |
| Ledger drifted 318,636 units | Reconciliation was a manual button | Reconciliation automatic and continuous |
| Portfolio showed false losses | Every purchase treated as an investment | Derive purpose at read time; never store it |

---

## 3. Non-goals and explicit cuts

**Cut entirely** (no equivalent in Compass):
- Zephyrite Tracker — campaign-specific; its attribution engine belongs in Black Box
- Work Queue — stateless recomputation replaces it
- Assistant Package — MCP replaces it
- Inventory tab — net worth becomes a readout; item location goes to the in-game *Item Search* addon
- Exit Planner as a separate screen — merges into the order-book view
- Farming-route comparison — explicitly unwanted
- Wallet display — Black Box already provides it
- Storage-location breakdown — answers no real question

**Not built, deliberately:**
- In-game overlay (Blish/Nexus). **OWNER DECISION**, deferred. The live map is the strongest future argument for it.
- Computed pathfinding/routing. Enabled by recording z-coordinates now; not built.
- Any competition with in-game addons that already do the job better (Item Search).

**Scope guard:** the MCP/assistant connection is a *side convenience*, not a primary
interface. It must not expand the scope of the application.

---

## 4. Architecture

### 4.1 Deployment model

Follow the **Black Box rebuild model exactly** — do not invent a different one.

- Every PC (dedicated always-on, gaming PC, laptop) runs a full, self-sufficient copy.
- Each PC keeps its own local database.
- Each PC exports a snapshot to the NAS share on a schedule, at logon, and on close.
- A merge command folds every PC's snapshot into the local database.
- Merges are **idempotent**: every row carries a dedup key enforced unique by the database.
- No master copy. No hub. No edge. No machine depends on another being up.

### 4.2 Data folder — CRITICAL

Compass **must** use its own distinctly named data folder, e.g.
`%LocalAppData%\GW2Compass\`.

It must **never** share a folder with GW2EI, which will remain installed during
development. In a prior incident an old build and a rebuild shared
`%LocalAppData%\GW2BlackBox`, placing a 792MB archive and encrypted credentials inside
the blast radius of the old build's uninstaller and restore button.

### 4.3 Verification discipline — CRITICAL

**Never trigger a backup or export to prove a migration worked.** In a prior incident
this overwrote a good 789MB NAS snapshot with an empty one. Any verification step that
*writes* can destroy the thing it verifies. Verify by reading.

### 4.4 Rate limit budget

The ArenaNet API rate limit is **per IP**, so all machines on the home network share
one budget. Independent copies must therefore coordinate, or self-throttle
conservatively. Account data changes slowly, so this is tractable — but it must be
handled, not ignored.

Priority queue, highest first:
1. Interactive (owner asked a question) — preempts everything
2. Watchlist hot set
3. Account sync (gate on `last_modified` to skip unchanged characters)
4. Full market sweep (~135 requests, ~27s minimum)
5. Backfill / bulk

Any backoff must be **visible**. A silent drop to 2-minute refresh looks identical to
fresh data and is worse than an error.

### 4.5 Relationship to Black Box

**Black Box observes and attributes. Compass interprets and values.**

- Black Box owns: DRF drop capture, the event ledger, container attribution
  (accept/reject/pending), ledger-vs-inventory reconciliation, account drop alerts.
- Compass owns: market data, valuation, planning, projects, cost basis, recommendations.
- Compass **consumes** Black Box's data; it never re-implements drop collection.

Alert split, by what the alert is *about*:
- **Black Box** — the owner's own account: drops, loot events. Inherently rare, worth celebrating, five slots is right.
- **Compass** — the market: price and depth conditions, potentially dozens at once, presented as a list read when sitting down, not as interruptions.
- Fanfare reserved for a large market move on something held in volume.

**OWNER DECISION, still open:** exact boundary for price-watching, since Black Box's
Valuable Items tab already logs price crossings.

---

## 5. Data layer

### 5.1 Governing rules

1. **Fetch once, store locally, refresh on a schedule.** Never fetch on demand.
2. **Everything local by default. Only market prices are live.**
3. **Test:** Compass must still run if every external site goes dark. The ArenaNet API is the only unavoidable dependency.
4. **Load everything obtainable in bulk UP FRONT.** The owner must see every step to completion immediately, never waiting for data to accumulate.
5. **Pin versions** of third-party datasets. Pull deliberately, diff, then adopt.
6. **Provenance on every record** (see §7.1).

### 5.2 Sources

| Data | Source | Refresh | Confidence |
|---|---|---|---|
| Items, recipes, skins, currencies, achievements, continents/maps/PoIs, professions, traits | ArenaNet API v2 | On `/v2/build` change | confirmed |
| Market prices & full order book | `commerce/prices`, `commerce/listings` | Live (see §4.4) | confirmed |
| Account state | `account/*`, `characters/*` | ~5 min, gated on `last_modified` | confirmed |
| Transactions | `commerce/transactions` | 5 min (server-cached) | confirmed |
| Gem exchange | `commerce/exchange/gems`, `/coins` | Live | confirmed |
| **Vendors, vendor buy prices, currency costs, purchase caps, Mystic Forge recipes** | Mystic Crafting addon embedded SQLite (extracted; `mysticcrafting-data.db`) | Manual, on addon update | curated |
| **Meta event schedules + waypoints + apiCode** | `https://files.estreya.de/blish-hud/event-table/v1/events.json` | Weekly | curated |
| **Unlock pools, cosmetic acquisition sources, 887 vendors, 180+ currencies** | `https://immortius.xyz/wardrobe-unlock-analyser/data/content.json` (`wardrobe-unlock-analyser-content.json`) | Monthly | curated |
| **Container drop rates** | GW2 Wiki `Category:Drop rates` — 1,154 pages, via MediaWiki API | Monthly | **estimated** (community samples) |
| **Salvage yields** | GW2 Wiki `Category:Salvage rates` — 35 pages, via MediaWiki API | Monthly | **estimated** |
| Black Lion Chest odds | ArenaNet Disclosure of Odds support page | Weekly hash check, flag on change, never auto-adopt | confirmed |
| Gem store catalogue & changes | Wiki scrape (`/v2/gemstore/catalog` is disabled) | Daily | curated |
| Commerce blacklist (items in the commerce API that aren't tradable) | gw2efficiency `game-data` | Pinned | curated |
| Price history backfill | gw2bltc scrape, bounded one-time | Once | third-party-derived |
| NPC coordinates | Wiki NPC Coordinates project (SMW properties, queryable) | Monthly | curated, incomplete |
| Live position (x, y, **z**) | MumbleLink (local shared memory) | Real time | observed |

### 5.3 Extracted dataset contents (already in hand)

**`mysticcrafting-data.db`** (38.9 MB SQLite): 2,212 vendors (2,056 current, 1,684
with map coordinates); 64,679 vendor-sells-item rows; 82,430 vendor cost rows in the
correct currencies; 2,016 rows with daily/weekly/total/per-character purchase caps;
2,117 Mystic Forge recipes; 9,514 recipes with 32,795 ingredients; 73,922 items;
2,291 achievement collection items; 79 currencies; 4,531 recipe sheets.

**`wardrobe-unlock-analyser-content.json`** (6.8 MB): 13,138 unlock records across
every cosmetic category, each with id, name, type, rarity, chat code, acquisition
sources and per-vendor costs. **7,498 tagged `gwu`** — obtainable from a Guaranteed
Wardrobe Unlock. This is the unlock-pool membership data.

**`gw2-event-schedule-CURRENT-v3.3.0.json`**: 44 categories, 130 events, 103 with
waypoint chat codes, each with offset, repeat, duration, location, mapIds, wiki link,
and `apiType`/`apiCode` linking to `/v2/account/mapchests` so completion is checkable.

### 5.4 Schema pinning — CRITICAL

Pin `?v=` at or after `2022-03-23`. With no version the API serves the *earliest*
schema: build tabs, equipment tabs and `last_modified` disappear, and **recipes with
currency ingredients vanish from the index entirely** — precisely the recipes
legendary crafting needs.

### 5.5 Dead-end log

When a path search bottoms out at "you need X" with no edge producing X, **log it**.
This is a safety net for the narrow set nobody publishes, not the acquisition
strategy. It produces a ranked list of missing curated data weighted by how often
real goals hit it.

---

## 6. Engines

Engines are shared logic used by every screen. **The engine is used everywhere; its
screen is seen rarely.**

### 6.1 Conversion graph (see document 01)

Nodes: items, currencies, progression (mastery points, hero points), achievements and
collections, capabilities (discipline+rating, known recipes — **tracked per
character**), story steps, and gold as terminal.

Edges: craft, salvage, open container, Mystic Forge, vendor buy, vendor sell, TP buy,
TP sell, redeem, currency exchange, gem exchange, achievement reward. Each carries
inputs, probabilistic outputs, time cost, time gate, constraints, and provenance.

Requirements cascade downward until they reach something actionable today, then are
worked backwards into an ordered plan. "You need 3 mastery points" resolves to "here
are the three easiest to get, at these waypoints."

### 6.2 Valuation

```
value(node, quantity) = max over legal outgoing edges of net_gold(edge, quantity)
```

**Maximum, not floor.** For a tradable item the TP path normally dominates and
`vendor_value` is irrelevant. For an account-bound item only one path is legal, so the
max is over one path. Same rule.

**Value is a function of quantity, not a scalar.** `tp_sell` for N units is a
cumulative walk down the buy-order book:

```
remaining = N; proceeds = 0
for tier in buys descending:
    take = min(remaining, tier.quantity)
    proceeds += take * tier.unit_price * 0.85
    remaining -= take
    if remaining == 0: break
# leftover has no bid — fall through to the next-best edge (usually vendor_sell)
```

At volume this converges toward the vendor price automatically, producing "vendor
these, don't list them" without that ever being hardcoded. This is the quartz answer.

**Fees:** 15% total (5% listing + 10% exchange). Applied once at the edge definition,
never at the call site.

**Time discount:** `days_to_clear ≈ units_ahead_in_book / sold_per_day`, discounted at
an owner-configurable rate. Impatience is a preference, not a constant.

### 6.3 Sell-side rule

A sell recommendation requires **three inputs**, never just a price:
1. Cumulative order-book depth
2. The 15% fee
3. A velocity/turnover estimate

A price you cannot sell into is not an opportunity.

### 6.4 Opportunity scanning

Runs the §6.2 walk across the market as a batch job. **Depth, velocity and confidence
gate inclusion.** A supply of 1 is not a market.

Distinguishing junk listings from genuinely rare items: judge the *shape* of the
market, not the price. A junk listing is one outlier unit above a normal market. A
genuinely rare item (discontinued, no longer dropping) is thin on **both** sides with
real buy orders at high prices. Price history separates them definitively. Items
permanently out of supply are themselves worth tracking.

### 6.5 Reconciliation

Continuous and automatic. Account inventory is truth; the ledger is corrected; the
discrepancy is logged. Never a button.

Cross-check against independent counts where available — notably **achievements**.
Seasonal achievements are hidden from the in-game panel out of season but the API
still returns them (`/v2/account/achievements` by ID), so repeatable counters like
Master of Markets remain usable as ground truth year-round.

### 6.6 Cost basis

FIFO from `commerce/transactions`. Manual entry must remain for what the API cannot
see: vendor trades, Mystic Forge inputs, player trades, guild bank movements.

Inference tiers for non-API account changes:
- **Near-certain** — vendor sale (gold rises by exactly `quantity × vendor_value`); vendor purchase in reverse, identifiable to the vendor via the Mystic Crafting cost data
- **Probable** — Mystic Forge use (matching set of vanished inputs against a known recipe; note some are probabilistic, e.g. Mystic Clovers ~31%)
- **Unattributable** — player trades, guild bank, consumption

Unattributable changes are still **recorded** as "N units left the account at time T."
They count toward holdings; only the reason is missing.

### 6.7 Probabilistic containers (see document 02)

Expected value = probability-weighted sum of output values, valued at the quantity
actually received. Naive `EV × N` overstates returns at volume because the owner's own
outputs flood the market.

Two phases for any container: while the unlock pool is incomplete it is an **unlock**
question (is gambling cheaper than buying directly); once complete it is purely a
**trading** question (contents value vs box price).

---

## 7. Cross-cutting rules

### 7.1 Provenance

Every stored record carries:

```
observed_at, game_build, schema_version,
source: gw2_api | mumblelink | drf | mysticcrafting | estreya | wardrobe_analyser
      | wiki | gw2bltc | gw2efficiency | curated | user_stated,
confidence: confirmed | estimated | unknown,
request_id
```

Path confidence = **min** of every edge in the path. An estimated route is never
presented as a recommendation without saying so.

### 7.2 Unknown must say why

Three distinct states, never collapsed:
- **API failure** — we tried and got nothing; gap recorded, will retry
- **Missing curated data** — no edge exists; this is a to-do
- **Calculation error** — a bug

Collapsing these let an arithmetic overflow masquerade as missing data for weeks.

### 7.3 Missing never means zero

A failed fetch produces a **recorded gap**, not an absent row. The archive must
distinguish "we looked and saw nothing" from "we never looked."

### 7.4 Record raw, interpret at read time

Record every observation with full context. **Do not store derived conclusions.**

Canonical case: whether a purchase was an investment or project consumption is
computed at display time from current projects. Never written to the transaction.
Rationale: purpose is an inference; it changes retroactively as projects start; one
stack serves both purposes at once; auto-classification only works forward; and a
confident wrong label is worse than a visible unknown.

### 7.5 Never state a requirement without saying how to meet it

"Needs Armorsmith 400" is a fact. "Babyrasta has 500 — use her" is an instruction.
Same data, one extra lookup, entirely different usefulness.

Applies at line level throughout: "you need 250 Beryl Orbs" becomes "you need 250, you
have 96, the other 154 cost ~X."

### 7.6 Every located step carries a waypoint

If a step happens somewhere, it gets a **clickable chat code that copies to
clipboard** — vendors, gathering nodes, collection items, meta events, crafting
stations, recipe purchases. No exceptions.

Show the **waypoint and the nearest point of interest**, since the closest waypoint is
sometimes far from the target. Both come from `/v2/continents`.

Resolution fallback: wiki coordinate → computed nearest waypoint/landmark → name the
map. The app must know which kind of answer it gave.

Do not handle unlocked-waypoint filtering. The owner navigates to the nearest one they
have; it is a non-problem.

### 7.7 Performance

Local data stays resident. Only prices are live. No screen recomputes its whole
dataset on open. Slow tab loads were a material cause of the predecessor going unused.

### 7.8 Privacy

Exclude from any export, log, or MCP response: the API key, ArenaNet account ID,
trading post order IDs, and local file paths. Redact keys to last four characters if
they must appear at all.

---

## 8. Screens

**Five. A thing becomes a screen only if the owner would deliberately go looking for
it.** Everything else folds in or does not exist.

### 8.1 Command Center — the application

Shows **what to do next, and nothing else.** If it needs a scrollbar, something
belongs elsewhere.

- **~5 next actions** (one is too few), with the option to view the rest
- Each action: what, where, **waypoint chat code**, cost, and **why now**
- Each marked **Ready** or **Needs in-game verification** — the API's limits stated honestly
- A checkbox to tick off steps the API cannot confirm (this is the entire residue of the old Work Queue)
- **Live map panel**: current map, owner's position, destination for the current step. Auto-switches on map change. No facing direction.
- A quiet status strip: net worth, alerts that fired while away

**Not on this screen:** portfolio detail, the full queue, dashboards, panels.

**Two layers of scheduling:**
- **Clock layer** — metas are *appointments*. Being on the right map at the right time outweighs shaving minutes off a crafting step. Sourced from the Estreya schedule; completion checked via `apiCode` → `account/mapchests`.
- **Backlog layer** — everything else, priority-ranked, filling gaps between appointments.

**Grouping:** prefer actions on the map the owner is already on, or that cluster
together, over strict priority ranking. Saves loading screens and reads as a plan.

**Daily/weekly checklist** feeds in here as another source of next actions — owner
picks activities (rifts in given maps, daily Convergences), auto-completed where the
API allows (`mapchests`, `worldbosses`, `dailycrafting`, `dungeons`, `raids`, Wizard's
Vault), manually ticked where it doesn't (rift essence farming).

### 8.2 Item — "what is this and what's my position"

Type-ahead search over the full item database.

- Best buy order with **demand**; lowest listing with **supply** (both from `commerce/prices` — no external source needed)
- **Position**: owned account-wide, project-reserved, safe-to-sell
- **Cost basis**: units tracked, average cost, FIFO basis, break-even listing after fees
- Local price history chart (1h → all time)
- **Merged order-book + exit view**: full depth both sides with cumulative columns, a quantity input that re-walks the book, projected-flip vs immediate-execution side by side, competitive buy-order guidance that avoids crossing the listing, and required-price-for-target-ROI. Explicit caveats about queue position and fills not guaranteed.
- Drill-down to the underlying transactions (for when the summary looks wrong)
- "Where this is used" / "how to get this" from the conversion graph
- Manual transaction entry

### 8.3 Market — "where are the opportunities"

The scanner, gated per §6.4. Flip candidates, discontinued-item watch, and the
**single unified watchlist**.

Watchlist entries are `item + condition`, where a condition may be:
- a plain price
- break-even plus a margin
- **enough depth to clear N units above break-even** ← the useful one

This absorbs the old Watchlist, Alerts and Exit Planner alerts. Results are a list to
read, not interruptions.

Also here: the **gem store change feed** (new / returned / price change / discount),
cross-referenced against unlock needs. Ownership checking scoped to what the API can
actually answer — `account/skins` works; emotes, many outfits and utility items have
no dependable entitlement data, and that must be said rather than guessed.

### 8.4 Projects — "what am I working toward"

**Multi-project from day one.** Contested materials, shared subtrees and
priority-driven allocation are where the hard logic lives; single-project-first will
break in exactly the same place the predecessor did.

- Multiple saved projects, each high/medium/low priority
- Requirements resolved through the conversion graph to actionable steps
- **Shared work** across projects — Vision/Aurora/Conflux overlap falls out of shared subtrees automatically; it is not a separate feature
- Material reservations with manual locks
- Blockers stated with their remedy (§7.5)
- Time gates from `dailycrafting` and vendor purchase caps
- Craft vs buy vs earn vs gamble — one answer with alternatives beneath

**Cheapest route to a skin** lives here too: TP purchase, box gamble, collection
completion and ticket vendor are just paths. Uses the `gwu` pool data. Surfaces to
Command Center when a cheap unlock appears below the gamble break-even.

Lean by default — what you're working toward and the plan. Detail on demand.

### 8.5 Settings

API key (Windows Credential Manager, never redisplayed, blank field only to replace,
required permissions listed, note that permissions cannot be changed after creation),
sync controls, discount rate, currency valuation overrides, dataset versions and
refresh, storage paths, backup/merge.

Plus the **account health readout** — every data category with freshness, coverage,
evidence and oldest timestamp. Provenance made visible. Possibly a small persistent
indicator elsewhere with detail here.

---

## 9. MCP connector

A **side convenience**, explicitly not a primary interface and not a scope expander.

Exposes **queries against live data**, never file exports. Replaces the 82MB manual
Assistant Package ritual entirely. Subject to §7.8 privacy rules.

---

## 10. Build order

1. **Data layer** — load `mysticcrafting-data.db`, the wardrobe JSON, the events JSON, the wiki research categories, plus the ArenaNet static data. Fetch-once-store-locally infrastructure with provenance and versioning.
2. **Market recorder** — full-market price snapshots, order-book snapshots for a watchlist. Runs continuously from day one; unrecorded days are permanently lost.
3. **Conversion graph, confirmed edges only** — craft from `recipes`, TP from `listings`, vendor sell from `vendor_value`. Quantity-aware walk plus the 0.85 fee. Useful on its own.
4. **Account state + constraints** — makes the graph personal.
5. **Curated edges** — containers, forge, vendor buy, currency.
6. **Item screen** — the merged order-book/exit view.
7. **Projects** — multi-project from the start.
8. **Command Center** — once there are actions worth ranking.
9. **Market scanner** — last; only as good as the curated layer beneath it.
10. **Live map**, MCP connector, chest EV.

Steps 1–3 are a genuinely useful tool alone and depend on nothing curated.

**Run it end to end on real hardware after every step.** The predecessor went a long
way before anyone discovered the buttons did nothing. If a coding session proposes
process before the thing has been run once, say "let's run it first."

---

## 11. Open decisions

| # | Question | Notes |
|---|---|---|
| 1 | Black Box / Compass price-watching boundary | Black Box's Valuable Items tab already logs crossings |
| 2 | In-game overlay (Blish/Nexus) — now or later | Live map is the strongest argument for it |
| 3 | Depth snapshots: full market or watchlist only | Storage vs. inability to backfill |
| 4 | Valuing random-unlock items (Guaranteed Weapon/Armor Unlock) | Genuinely account-dependent |
| 5 | Non-gold currency implied rates | Derive from best path to gold within the graph; expose as editable |
| 6 | gw2bltc historical backfill mechanics | Bounded one-time scrape; throttled; tagged third-party-derived |
| 7 | Screen layout | Owner prefers tab separation; mock up 2–3 variants before building |
| 8 | Rate-limit coordination across machines | Per-IP limit shared by all copies |

---

## 12. Verification checklist

Before any part is called done:

- [ ] Runs against the real account on real hardware, end to end
- [ ] Data folder is Compass-specific and shares nothing with GW2EI
- [ ] API key never in source, never in logs, config excluded from the repo
- [ ] Schema version pinned ≥ 2022-03-23; unknown enums do not crash
- [ ] A 206 partial response records gaps rather than dropping rows
- [ ] Rate-limit backoff is visible to the owner
- [ ] Two active projects do not break anything
- [ ] A legendary resolves through Mystic Forge recipes end to end
- [ ] Selling 300,000 of something recommends vendoring, not listing
- [ ] Every located action carries a copyable waypoint chat code
- [ ] Plain-English README, config documented in ordinary language, actionable error messages
