# External Data Layer — Fetch, Store, Version, Refresh

Version 1.0 · September 2026
Companion to `03-api-client-spec.md`. That document covers the ArenaNet API only.
This one covers **everything else**: addon databases, third-party JSON, wiki research,
and the local reference store they all feed.

Build order position: **step 1**. Nothing else works without this.

---

## 0. Reader orientation

The project owner is **not a developer**. Standard practices a professional would
assume are stated explicitly. Anything marked **OWNER DECISION** must be asked, not
guessed.

---

## 1. Governing rules

1. **Fetch once, store locally, refresh on a schedule.** Never fetch on demand at query time.
2. **Everything local by default. Only market prices are live.**
3. **Compass must still run with every external site down.** The ArenaNet API is the only unavoidable dependency; all sources in this document are cached copies.
4. **Load everything obtainable in bulk up front.** The owner must see every step to completion immediately, never waiting for data to accumulate.
5. **Pin versions. Pull deliberately, diff, then adopt.** Never auto-adopt an upstream change that alters valuations.
6. **Provenance on every record** — source, fetch timestamp, upstream version, confidence.
7. **A failed fetch produces a recorded gap, not an absent row.** Stale data continues to serve; the staleness is visible.

---

## 2. Store design

### 2.1 Two stores, different natures

**Reference store** — the subject of this document. Slow-changing curated and static
data. Replaceable: if it were deleted, it could be re-fetched. Versioned, diffable.

**Archive** — observations. Market snapshots, positions, drops. **Not replaceable** —
an unrecorded day is gone forever. Governed by `04-compass-scope-spec.md`.

Keep them separate. The reference store can be rebuilt; the archive cannot.

### 2.2 Layout

```
%LocalAppData%\GW2Compass\
    reference\
        manifest.json                 ← what is loaded, which version, when fetched
        arenanet\                     ← static API data (items, recipes, continents…)
        mysticcrafting\               ← extracted vendor + forge DB
        estreya\                      ← meta event schedule
        wardrobe\                     ← unlock pools + acquisition sources
        wiki\
            drop-rates\               ← 1,154 container research pages
            salvage-rates\            ← 35 salvage research pages
            npc-coordinates\
        blackliondds\                 ← ArenaNet Disclosure of Odds snapshot + hash
        gemstore\                     ← wiki-scraped catalogue + change history
        gw2efficiency\                ← commerce blacklist (pinned)
    archive\                          ← observations; see spec §4
    config\
        config.local.json             ← gitignored; API key lives here
        config.example.json
    logs\
```

**CRITICAL:** this folder must be Compass-specific and share nothing with GW2EI, which
remains installed. A prior incident had two builds sharing
`%LocalAppData%\GW2BlackBox`, putting a 792MB archive and encrypted credentials inside
the blast radius of the old build's uninstaller and restore button.

### 2.3 Manifest

`reference/manifest.json` is the single source of truth for what is loaded:

```json
{
  "sources": {
    "mysticcrafting": {
      "upstream_version": "1.5.10",
      "content_hash": "sha256:…",
      "fetched_at": "2026-09-10T03:45:00Z",
      "last_verified": "2026-09-10T03:45:00Z",
      "record_counts": { "Vendor": 2212, "Recipe": 9514, "Item": 73922 },
      "status": "current",
      "confidence": "curated"
    }
  }
}
```

`status` ∈ `current` | `stale` | `needs_review` | `failed`.

Every screen that depends on a source must be able to say which version it is using
and when it was fetched. This is the account-health idea from the predecessor, applied
to reference data.

---

## 3. Sources

Each entry below specifies: where, how, cadence, and what to do on change.

### 3.1 ArenaNet static data

**Where:** `/v2/items`, `/v2/recipes`, `/v2/skins`, `/v2/currencies`,
`/v2/achievements`, `/v2/continents`, `/v2/professions`, `/v2/specializations`,
`/v2/traits`, `/v2/skills`, `/v2/masteries`, `/v2/quests`, `/v2/stories`,
`/v2/dailycrafting`, `/v2/mapchests`, `/v2/worldbosses`, `/v2/itemstats`,
`/v2/materials`, `/v2/legendaryarmory`, `/v2/wizardsvault/*`.

**How:** via the client in document 03. Bulk expansion, 200 ids per request, schema
pinned ≥ `2022-03-23`.

**Cadence:** poll `/v2/build` cheaply. When the build id changes, mark all static data
`stale` and revalidate. Otherwise cache indefinitely.

**Volume note:** ~74,000 items. Full initial load is large but one-time; subsequent
refreshes are build-triggered.

**`/v2/continents`** deserves special attention — it carries every waypoint, point of
interest, landmark and hero challenge with coordinates and chat codes. This is the
backbone of §7.6 of the scope spec (every located step carries a waypoint) and of the
mastery-point resolution in the conversion graph.

### 3.2 Mystic Crafting database

**What:** vendors, vendor sells-item, vendor costs by currency, purchase caps, Mystic
Forge recipes, recipe ingredients, achievement collection items.

**Where:** embedded as a .NET resource inside `Atzie.MysticCrafting.dll`, itself inside
the `.bhm` package distributed at `blishhud.com/modules/?module=MysticCrafting.Module`.
Their source repo is **private**, so the database can be used but not regenerated.

**Extraction procedure** (already performed once; the result is
`mysticcrafting-data.db`, 38.9 MB):

1. Download the current `.bhm` from the module's Releases list. A `.bhm` is a zip.
2. Extract `Atzie.MysticCrafting.dll`.
3. Scan the DLL for the SQLite magic header `SQLite format 3\0`. Two occurrences exist; the **first** is the database.
4. Read page size at header offset 16 (big-endian uint16; a value of 1 means 65536) and page count at offset 28 (big-endian uint32).
5. Write out `page_size × page_count` bytes from the header offset.
6. Verify by opening as SQLite and checking table row counts against the manifest.

**Tables:** `Vendor`, `VendorSellsItem`, `VendorSellsItemCost`, `Recipe`,
`Ingredient`, `Item`, `ItemLocalization`, `ItemCategory`, `Currency`,
`CurrencyLocalization`, `Achievement`, `AchievementCollectionItem`, `RecipeSheet`.

**Key columns:**
- `Vendor`: `Name`, `WikiAlias`, `IsHistorical`, `Availability`, `LocationsBlobbed` (JSON array of area names), `CoordinatesBlobbed` (JSON `{X, Y}` — note `{0,0}` means unknown, do not treat as a location)
- `VendorSellsItem`: `ItemId`, `ItemQuantity`, `VendorId`, `VendorSection`, `Requirement`, `DailyPurchaseCap`, `WeeklyPurchaseCap`, `TotalPurchaseCap`, `CharacterPurchaseCap`, `IsHistorical`
- `VendorSellsItemCost`: `VendorSellsItemId`, `CurrencyId`, `ItemId`, `UnitPrice` — **cost may be a currency OR an item**; handle both
- `Recipe`: `OutputItemId`, `OutputQuantity`, `Type`, `RequiredRating`, `IsMysticForgeRecipe`, `DisciplinesBlobbed`

**Filtering:** exclude `IsHistorical = 1` rows from live recommendations, but keep
them — a historical vendor explains where an item *used* to come from, which matters
for discontinued-item analysis.

**Known defect:** Scribe recipes producing guild upgrades have misleading
`OutputItemId` values.

**Cadence:** check the module's Releases page monthly. On a new version, re-extract,
diff record counts and content hash, present the diff, **do not auto-adopt**.

### 3.3 Estreya meta event schedule

**Where:** `https://files.estreya.de/blish-hud/event-table/v1/events.json`
(discovered via the module's dashboard JS; the module fetches this at runtime rather
than embedding it).

**Format:** JSON **with comments** in some versions — parse with a JSON5-tolerant
parser, or strip `//` line comments before parsing. Plain `json.loads` will fail.

**Structure:** `{version, eventCategories:[{key, name, showCombined, icon, events:[…]}]}`.
Each event: `key`, `name`, `offset` (HH:MM from daily reset), `repeat` (HH:MM or
`D.HH:MM`), `duration` (minutes), `location`, `mapIds`, `waypoint` (chat code, e.g.
`[&BB8OAAA=]`), `wiki`, `color`, `icon`, and critically **`apiType` / `apiCode`**
(e.g. `mapchest` / `convergence_heros_choice_chest`).

**Why apiCode matters:** it links a scheduled event to `/v2/account/mapchests`,
`worldbosses` etc., so the app can tell whether the owner has already done it today —
closing the loop between the clock layer and account state.

**Cadence:** weekly. Diff on change. Current version 3.3.0: 44 categories, 130 events,
103 with waypoint codes.

**Dependency note:** this is the one live external URL. Defused by caching — if the
fetch fails, the stored copy continues to serve and the manifest marks it stale.

### 3.4 Wardrobe Unlock Analyser dataset

**Where:** `https://immortius.xyz/wardrobe-unlock-analyser/data/content.json`
(~6.8 MB, no auth).

**Structure:** `{iconHeight, iconWidth, images:[…], items:[…]}` where `items` is 16
top-level categories (Wardrobe: Armor / Weapons / Back Items / Gathering Tools;
Outfits; Dyes; Glider Skins; Mount Skins; Skiffs; Novelties; Jade Bots; Miniatures;
Finishers; Mail Carriers; Other: Emotes; Other: Mist Champion Skins).

Nesting: `top → categories[] → groups[] → content[]`. Each `content` record:

```json
{ "id": "3865", "name": "Axe", "type": "Axe", "rarity": "Basic",
  "chatcode": "[&ChkPAAA=]",
  "sources": ["craft","tp","gold","story","vendor","karma"],
  "vendors": [ { "vendorName": "...", "vendorUrl": "...",
                 "cost": [ {"type":"gold","value":40} ] } ] }
```

**Totals:** 13,138 unlock records, 887 distinct vendors, 180+ cost currency types.

**The critical field:** `sources` containing `"gwu"` marks a record as obtainable from
a Guaranteed Wardrobe Unlock — 7,498 records. This is the unlock-pool membership that
drives the buy-out-the-cheap-end strategy. Equivalent tags exist for the weapon and
armor unlock pools.

**Cadence:** monthly. Diff on change.

### 3.5 GW2 Wiki research pages

**Access:** the MediaWiki API, **not** page scraping.

List a category:
```
https://wiki.guildwars2.com/api.php
  ?action=query&list=categorymembers
  &cmtitle=Category:Drop%20rates&cmlimit=500&format=json
```
Paginate with `cmcontinue`. Set a real `User-Agent`.

**Categories:**
- `Category:Drop rates` — **1,154 pages**. Container contents: strongboxes, loot bags per expansion (including Visions of Eternity and Janthir Wilds), achievement chests, champion bags.
- `Category:Salvage rates` — **35 pages**. Ecto, unidentified gear by rarity, runes, sigils, relics, research notes, salvageable scrap items.

**Parsing:** each page is a wiki table of community-recorded samples with totals and
averages computed automatically. Fetch content via `action=parse` or
`action=query&prop=revisions&rvprop=content` and parse the table.

**Confidence: `estimated`, always.** These are community samples, not published rates.
Sample sizes vary wildly and some pages are thin. **Record the sample size alongside
the rate** — a 0.5% rate from 200 openings and from 200,000 openings are not the same
claim, and the UI must be able to say so.

Contrast with the Black Lion odds (§3.6), which are officially disclosed and carry
`confirmed`.

**Also from the wiki:** NPC coordinates, stored as Semantic MediaWiki properties on
NPC infoboxes by a volunteer project. Queryable, but coverage is incomplete and moving
NPCs are excluded. Fallback chain per scope spec §7.6.

**Cadence:** monthly. Throttle to roughly one request per second; there is no deadline.

### 3.6 ArenaNet Disclosure of Odds

**Where:** `https://help.guildwars2.com/hc/en-us/articles/26106005230611-Disclosure-of-Odds`

**Nature:** a regulatory disclosure, therefore authoritative — `confirmed`.

**Split the storage** (see document 02 §10):
- **Stable:** the odds structure — percentages, pool sizes, the 10% fifth-slot rate. Legally required to be disclosed and unchanged for years. Validate once, then trust.
- **Rotating:** the Guaranteed Rotating Item and the exclusive skins. Two or three lookups per chest update.

**Drift detection:** fetch weekly, hash the odds section, compare to stored
`content_hash`. On mismatch **do not auto-adopt** — mark `needs_review`, show the diff,
require confirmation. Nothing else will notify the owner if ArenaNet changes the odds.

### 3.7 Gem store catalogue

**Why scraped:** `/v2/gemstore/catalog` is disabled in the API.

**Where:** the wiki's gem store page (community-maintained; the in-game store is
definitive).

**Value:** the **change detection**, not the listing. New / Returned / Price change /
Discount. Knowing an item returned after two years, or dropped in price, is what is
actionable — especially cross-referenced against unlock needs.

**Limitation to state honestly:** ArenaNet exposes no dependable account entitlement
for most gem store offers. Ownership can be answered for **skins** via
`account/skins`; emotes, many outfits and utility items cannot be verified. Say so
rather than showing a wrong count.

**Cadence:** daily. Retain the change history — it is the useful part.

### 3.8 gw2efficiency commerce blacklist

**What:** items present in the commerce API that are not actually tradable. Without
it, phantom valuations appear.

**Where:** `@gw2efficiency/game-data/commerce/blacklist`.

**Scope correction:** their `game-data` package is narrow — commerce blacklist, home
cats, home nodes, cosmetic auras, mount skins. It does **not** contain salvage or
container data.

**Cadence:** pinned. Their README warns of breaking changes before 1.0, so pull
deliberately, diff, adopt.

### 3.9 gw2bltc historical price backfill

**Nature:** bounded **one-time** job, not an ongoing dependency.

**Why:** ongoing prices come live and free from the official API. What cannot be
self-generated is the **past** — years of price history that already exist on bltc.

**No public API.** bltc authenticates with GW2 API keys to read accounts but exposes
no endpoint. Their URL parameters, however, act as an accidental structured query
interface: `cust-search` takes a comma-separated column list, and filters include
`sold-day`, `bought-day`, `offers-day`, `bids-day`, `supply`, `demand`, `sell-ddp`,
`supply-ddp`, `profit-pct`.

**Method:** an explicit item list, one request every few seconds, resumable across
days, caching everything so a restart re-fetches nothing. Slow enough to be
indistinguishable from browsing. Throttling and disguise are alternatives, not
complements — go slow rather than attempting to look like something else.

**Tag every row `third-party-derived`**, never `observed`. bltc's sold-per-day is
itself derived by polling and differencing — the same method available here — so it
carries the same epistemic status as a computed figure, not a measurement.

**Resolution seam:** bltc history is daily aggregates; own recording is finer-grained.
A query spanning the handover date must not treat them as equivalent rows.

**Precedence rule:** prefer own observation where it exists, fall back to bltc where it
does not. Nuance — this is clearly right for prices and depth, but bltc's
sold-per-day is a measurement of whole-market throughput that own recording only
approximates. For velocity, treat both as derived.

**OWNER DECISION:** which items, how far back.

### 3.10 MumbleLink

**Nature:** local shared memory, not a web source. Real-time, no lag.

**Provides:** character position **x, y and z**, map id, camera vectors.

**CRITICAL — record z.** It is the same read. Storing only x and y permanently
discards the terrain sampling that could later support computed routing, and it cannot
be recovered without re-walking every map. Same principle as unrecorded market days.

**Locality:** MumbleLink is local to the machine running the game. Under the
per-machine-full-copy architecture this is not a problem — Compass on the gaming PC
reads it directly.

**Optional future import:** public TacO/Blish trail packs (`.trl` files) are simply a
map id followed by a raw list of x/y/z floats — thousands of pre-recorded terrain
samples. Teh's Trails covers map completion; Fast Farming covers farming routes. Not
phase one.

---

## 4. Fetch pipeline

Every source follows the same lifecycle. Implement once, configure per source.

```
plan → fetch → validate → stage → diff → adopt → record
```

1. **plan** — is a refresh due per cadence? Is a manual pull requested?
2. **fetch** — with timeout, retry and backoff (reuse the policy from document 03: transient = 429/500/502/504/timeouts; never retry 400/404; 503 means disabled, not a blip). Throttle politely.
3. **validate** — parse, check structure, check record counts are plausible. **A count that collapses is a failure, not an update.** If vendors drop from 2,212 to 3, reject.
4. **stage** — write to a temp location. Never overwrite the live copy in place.
5. **diff** — compare against the current copy: record counts, content hash, and a sample of changed rows.
6. **adopt** — atomic swap (write to temp name, then rename). For sources marked `auto_adopt: false` — Black Lion odds, gw2efficiency, Mystic Crafting — stop here and mark `needs_review` instead.
7. **record** — update the manifest with version, hash, timestamp, counts, status.

**On failure:** keep the existing copy, mark `stale` in the manifest with the failure
reason and timestamp, log it, and continue. Never leave the store empty because a
fetch failed.

**Atomicity:** write-temp-then-rename, always. A half-written reference file is worse
than a stale one.

**Never verify by writing.** A prior incident destroyed a good 789MB snapshot by
triggering a backup to prove a migration had worked. Verify by reading.

---

## 5. Cadence summary

| Source | Cadence | Auto-adopt |
|---|---|---|
| ArenaNet static | On `/v2/build` change | yes |
| Mystic Crafting DB | Monthly version check | **no** |
| Estreya events | Weekly | yes |
| Wardrobe Analyser | Monthly | yes |
| Wiki drop rates | Monthly | yes |
| Wiki salvage rates | Monthly | yes |
| Wiki NPC coordinates | Monthly | yes |
| BL Disclosure of Odds | Weekly hash check | **no** |
| Gem store | Daily | yes (retain change history) |
| gw2efficiency blacklist | Pinned | **no** |
| gw2bltc backfill | One-time | n/a |
| MumbleLink | Real-time | n/a |

All cadences belong in config, not in code.

---

## 6. Practical requirements

Stated explicitly because the owner is not a developer and cannot supply the defaults
a professional would assume.

**Secrets**
- The API key is never written into source and never committed.
- Read from `config.local.json` or an environment variable. Add it to `.gitignore` **before the first commit**.
- Ship `config.example.json` with placeholders.
- Never log the key; redact to last four characters if it must appear.
- The repository is private; treat it as if it were not.

**Configuration, not constants** — all of this belongs in config: source URLs, cadences, auto-adopt flags, throttle rates, retry policy, storage paths, retention.

**Logging**
- Log every fetch: source, outcome, duration, bytes, record counts, version.
- Log every diff and every adoption decision.
- Log to a rotating file, not only the console, so an overnight failure is visible in the morning.
- Do not log full response bodies by default.

**Documentation for a non-developer**
- Plain-English README: what this does, how to run a refresh, how to tell whether it worked.
- Every config option explained in ordinary language with its default and effect.
- Troubleshooting for the common failures: network down, source moved, parse failure, disk full.
- Error messages that state what failed and what to do, not stack traces.

**Operational basics**
- Fail safely on startup: missing or malformed config says exactly what is wrong and stops.
- Resumable: an interrupted wiki pull continues rather than restarting.
- A visible health signal — the manifest is that signal; surface it.
- No unattended destructive operations. Nothing deletes stored reference data without an explicit instruction.

**Dependencies** — few, well-established, version-pinned. Note the runtime version in the README.

---

## 7. Test cases worth writing first

1. Fetch failure → existing copy retained, manifest marked `stale`, reason logged
2. Record count collapse (2,212 vendors → 3) → rejected as invalid, not adopted
3. Estreya JSON containing `//` comments → parses successfully
4. Mystic Crafting extraction → row counts match the manifest exactly
5. Auto-adopt disabled source changes → `needs_review`, live copy untouched
6. BL odds hash mismatch → flagged with diff, not silently adopted
7. Wiki category pagination → all 1,154 drop-rate pages retrieved, none duplicated
8. Interrupted wiki pull → resumes without re-fetching completed pages
9. Adoption interrupted mid-write → live copy still valid (atomic rename)
10. Every stored record carries source, fetched_at, upstream version and confidence
11. Wiki-sourced rates carry `estimated` and their sample size
12. Startup with every external source unreachable → app still runs from cache

---

## 8. Open decisions

| # | Question | Notes |
|---|---|---|
| 1 | gw2bltc backfill scope — which items, how far back | Bounded one-time job |
| 2 | Wiki research parsing depth — full per-entry samples or just the computed averages | Full detail allows re-deriving; averages are far smaller |
| 3 | Retention for gem store change history | Small; probably keep everything |
| 4 | Whether to import public TacO trail packs for terrain sampling | Deferred; not phase one |
