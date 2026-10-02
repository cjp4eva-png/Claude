# Design notes

**Looking for how to run this? See the [README](../README.md).** This file is
the developer-facing companion: why the pieces are shaped the way they are.

A Guild Wars 2 API client built to the behaviour spec in
[`api-client-spec.md`](api-client-spec.md). It is the layer everything else sits
on, so its failure modes matter more than its features: getting this wrong
corrupts every number downstream silently rather than loudly.

Zero runtime dependencies (stdlib `urllib` by default, any HTTP library plugs in
through the `Transport` protocol). Python 3.9+.

## The four non-negotiables

| | How it is enforced |
|---|---|
| **Pin the schema version** on every request | `?v=` is added in one place, `Config` refuses a pin older than `2022-03-23` (below which recipes with currency ingredients vanish from the index), and a caller passing their own `v=` cannot override it |
| **Never let a failed fetch look like a zero** | Every hole - including the 206 that *looks* like success - becomes a `Gap` row. `BulkResult.missing_ids` is a first-class part of the result, and `complete` is False whenever it is non-empty |
| **Only the hub talks to ArenaNet** | One `RateLimiter` per process, priority-ordered, with per-class reserves. The rate limit is per IP, so edges ask the hub rather than holding their own client |
| **Every stored record carries provenance** | `Record.to_dict()` emits `observed_at`, `game_build`, `schema_version`, `source`, `confidence`, `request_id` alongside the payload |

## Usage

```python
from gw2api import GW2Client, Endpoints, Priority, SQLiteGapStore

api = GW2Client(api_key=os.environ["GW2_API_KEY"], gap_store=SQLiteGapStore("gaps.sqlite"))

# Fail at startup, specifically, instead of 403-ing three hours into a sync.
api.validate_permissions(["account_sync", "trading_post_history"])

gw2 = Endpoints(api)
prices = gw2.commerce.prices.sweep(item_ids)      # chunked, rate limited, retried

for record in prices:                              # payload + provenance
    store_row(record.to_dict())
for gap in prices.gaps:                            # holes, recorded as facts
    store_gap(gap.to_dict())

if not prices.complete:
    log.warning("%d ids did not come back", len(prices.missing_ids))
```

`../examples/hub_sweep.py` runs the whole flow against a fake transport - no key,
no network:

```console
$ python3 examples/hub_sweep.py
sweeping 250 items (~2 requests at 5/s)
  observed : 248
  missing  : ['7', '42']  <- gaps, not zeroes
```

## Module shape

```
gw2api/
  client        auth, schema pinning, headers, bulk chunking, 206 handling
  ratelimit     token bucket, priority queue, budget accounting
  retry         backoff policy, transient classification, key health
  gaps          gap recording and query (in-memory + SQLite stores)
  cache         static data cache, build-change invalidation
  availability  known-disabled endpoints, weekly re-probe
  provenance    the envelope every stored record carries
  enums         unknown-value bucketing
  permissions   feature -> scope map, startup validation
  transport     HTTP protocol + stdlib implementation
  clock         injectable time (real / virtual)
  testing       FakeTransport and friends, shipped for downstream tests
  endpoints/    thin typed wrappers per endpoint family

  settings      config file loading, validation, secret resolution
  observability rotating logs, secret redaction, request lines
  storage       JSONL observations, sweep progress, health, retention
  sweep         resumable sweeps, heartbeat
  cli           the operator's commands
```

Everything above `endpoints/` is unaware of rate limits and retries. That is the
deal: get the bottom layers right once and no caller has to think about them.

The five modules below the blank line are the operational layer added for §12:
they turn the library into something a non-developer can run, without the
library itself gaining a dependency on any of them.

## Behaviour worth knowing

**206 is the dangerous one.** It looks like success. `get_ids` diffs the
requested id set against the returned one and records the difference:

```python
result = api.get_ids("commerce/prices", [1, 2, 3])   # API returns only 1
result.records        # [Record(id=1, ...)]
result.missing_ids    # ('2', '3')
result.complete       # False
api.gaps.is_gap("commerce/prices", 2)                # True - a hole, not a zero
```

A 200 that quietly drops ids is treated identically, because the caller cannot
tell the difference and "missing never means zero" has to hold either way. A 404
saying *all ids provided are invalid* is the opposite case - the API looked and
there is nothing there - so those ids land in `invalid_ids`, not in gaps.

**Three states stay distinguishable.** `observed value` (a record), `known gap`
(a `Gap` row), `never looked` (no row at all). Valuation must treat a gap as
unknown, never as zero; anything crossing one inherits reduced confidence.

**A gap that later succeeds is resolved, not deleted.** Both records are
retained, so "we had a hole here between 14:05 and 14:11" stays answerable.

**Keys have health, not a death switch.** A 403 whose body says *invalid key* is
documented as intermittent, so it is retried and the key becomes `suspect`. It
only becomes `failed` after repeated failures spread across a long window
**and** a `/v2/tokeninfo` verification - `mark_failed(verified=False)` raises on
purpose.

**503 is not a retry case.** `/v2/vendors`, `/v2/gemstore/catalog`, `/v2/events`,
`/v2/account/mail`, `/v2/pvp/rewardtracks`, `/v2/wvw/rewardtracks`,
`/v2/adventures`, `/v2/characters/:id/dungeons` and `/v2/achievements/daily` are
on the known-disabled list and are never called. A 503 seen at runtime adds the
endpoint to the same registry; it is re-probed weekly rather than retried.

**Unknown enum values never crash and are never dropped.** ArenaNet adds enum
values without a schema bump, so unknown values parse to `"unknown"` with the
raw string preserved under `unknown_enums`, and the sighting is counted in
`client.status()["unknown_enum_values"]`.

**The schema pin is load-bearing, verified against the live API.** Fetching the
recipe index at both schemas is a two-request experiment anyone can repeat:

```
recipe index @2022-03-23 : 13371
recipe index @2019-12-19 : 13183
recipes only visible with the pinned schema: 188   # every one has a Currency ingredient
```

188 recipes - the legendary-crafting ones - simply do not exist as far as an
under-pinned client is concerned, and nothing about the response says so. That
is why the floor is enforced in `Config` rather than left to a comment.

**The build id dates everything.** Static reference data is cached until
`/v2/build` reports a new build, at which point entries become suspect and are
revalidated (with `If-Modified-Since` where the API offered a `Last-Modified`).
If the build cannot be determined at all the cache fails *closed*: entries go
stale and records minted meanwhile are downgraded from `confirmed` to
`estimated`. Market data is never cached - the snapshot is the point - except
that `commerce/transactions` is server-cached for five minutes, and the wrapper
refuses to re-poll inside that window unless forced.

**Budget is split by job class.** Strict priority with per-class reserves, so a
market sweep cannot spend the burst an interactive question will need:

| Job | Priority | Reserve it must leave |
|---|---|---|
| `INTERACTIVE` (a user asked) | highest, preempts | 0 |
| `ACCOUNT_SYNC` | medium | 30 |
| `MARKET_SWEEP` (~135 requests) | low | 60 |
| `BACKFILL` | lowest | 120 |

A 429 drains the bucket and holds it for `Retry-After`; queued work keeps its
place and resumes rather than being discarded.

## Operations (§12)

**The key is never in the code.** `settings.py` resolves it from the config
file, an environment variable, or a key file, and records *where* it came from
so the status line can say so without saying what it is. `config.local.json` is
gitignored by name; `config.example.json` ships with a placeholder that the
loader explicitly rejects, so nobody accidentally sends `PASTE-YOUR-API-KEY-HERE`
to ArenaNet. A `SecretFilter` on every log handler rewrites the key to `****`
plus its last four characters if it ever reaches a log record by another route.

**One option table, three outputs.** `settings.OPTIONS` is the single source of
truth: it drives validation, generates `config.example.json`, and generates the
settings table in the README. Tests assert all three agree, so a new setting
cannot be added without documentation appearing alongside it.

**Failing safely at startup.** A missing config file, malformed JSON, an unknown
setting, a wrong type or a bad logging level each stop startup with a sentence
naming the file, the setting, and the fix — including a "did you mean?" for
misspellings. It never falls back to silent defaults.

**Resumability is per chunk, not per sweep.** `SweepRunner` saves progress after
every chunk of 200 ids, keyed by a fingerprint of the id list and chunk size. An
interrupted sweep resumes at the next chunk and appends to the same file under
the same `request_id`, so a resumed sweep is still one sweep. If the watchlist
changes, the fingerprint changes and it starts fresh rather than stitching two
different jobs together.

**Nothing deletes itself.** Retention is a listing by default. Deletion needs
`storage.allow_delete` in the config *and* `--yes` on the command line — two
locks on the same door, so an operator who has not thought about deletion cannot
lose data by running one command.

**`Clock.wait`.** The daemon loop needs to sleep for five minutes and still stop
instantly on Ctrl+C. A plain sleep ignores the stop request; a plain
`Event.wait` ignores the injected clock and makes the loop untestable. The clock
protocol owns both, so `run_forever` is exercised in the test suite in
microseconds.

## Tests

The eight cases the spec asks for first, each in a named test:

| Spec case | Test |
|---|---|
| 1. 206 -> gaps recorded, present ids processed | `tests/test_partial_206.py` |
| 2. 403 "invalid key" -> retried, not failed | `tests/test_key_health.py` |
| 3. 429 -> backs off, resumes, queue intact | `tests/test_ratelimit.py` |
| 4. Unknown enum -> `unknown`, raw preserved | `tests/test_enums.py` |
| 5. Build id change -> static cache invalidated | `tests/test_cache.py` |
| 6. 201 ids -> split into two requests | `tests/test_request_construction.py` |
| 7. Missing permission at startup -> actionable error | `tests/test_permissions.py` |
| 8. Gap then success -> resolved, both retained | `tests/test_gaps.py` |

And for §12:

| Requirement | Test |
|---|---|
| Key from file / env / key-file, never in code, redacted everywhere | `tests/test_settings.py` |
| Malformed config stops startup with an actionable message | `tests/test_settings.py` |
| Example config and README table stay in step with the code | `tests/test_settings.py` |
| Requests, gaps and retries logged; bodies withheld | `tests/test_logging.py` |
| Interrupted sweep resumes instead of restarting | `tests/test_sweep.py` |
| Health signal written every cycle | `tests/test_sweep.py` |
| Nothing deleted without config permission *and* confirmation | `tests/test_sweep.py`, `tests/test_cli.py` |
| Failures print advice, never a stack trace | `tests/test_cli.py` |

Time is injected, so the full backoff ladder and the weekly re-probe window run
in virtual time:

```console
$ python3 -m unittest discover -s tests -t .
Ran 166 tests in 0.40s
OK
```

`pytest` works too, if you have it.


## Reference store (`compass` package)

Build-order step 1 of the scope spec: everything that is *not* the ArenaNet
API - addon databases, third-party JSON, wiki research - fetched once, stored
locally, refreshed on a schedule, versioned. Built to
[`external-data-layer-spec.md`](external-data-layer-spec.md).

```
compass/
  manifest      reference/manifest.json: one entry per source, atomic writes
  pipeline      plan -> fetch -> validate -> stage -> diff -> adopt -> record
  jsonc         JSON with // comments (the Estreya file, some versions)
  sources/      one class per dataset: how to fetch, how to validate, how to diff
    localfile   copies a hand-obtained file from reference.local_files_directory
    mysticcrafting, wardrobe, estreya
  cli           init / status / refresh / review / adopt / reject
```

**The pipeline is written once.** A source contributes `fetch` (put a file in
staging), `validate` (parse it, return record counts and problems) and an
optional `diff`. Everything the spec says must never be skipped lives in
`ReferenceStore.refresh`, not in the sources: the existing copy survives a
failed fetch and is marked `stale`; record counts that fall below
`reference.collapse_threshold` of the current copy are rejected; the live file
is replaced with `os.replace`, never written in place; a source with
`auto_adopt: false` stops at `needs_review` with the new copy held beside the
old one until the operator runs `adopt`.

**Settings are the same file, the same option table.** The `reference.*`
options sit in `gw2api.settings.OPTIONS`, so validation, `config.example.json`
and the README table stay in step for free. Per-source maps (`cadence_days`,
`auto_adopt`) are validated against `KNOWN_REFERENCE_SOURCES`, and a test
asserts the sources the package registers are exactly that list.

**Never verify by writing.** Validation opens the Mystic Crafting database
read-only through a `file:` URI with `mode=ro`, so it cannot leave a journal
file beside the operator's copy on the NAS. A test checks the folder is
untouched.

Spec §7 cases, each in a named test:

| Spec case | Test |
|---|---|
| 1. Fetch failure -> copy retained, `stale`, reason logged | `tests/test_reference_pipeline.py` |
| 2. Record count collapse -> rejected | `tests/test_reference_pipeline.py` |
| 3. Estreya JSON with `//` comments parses | `tests/test_reference_sources.py` |
| 4. Mystic Crafting row counts match the manifest | `tests/test_reference_sources.py` |
| 5. Auto-adopt off -> `needs_review`, live copy untouched | `tests/test_reference_pipeline.py` |
| 9. Adoption interrupted mid-write -> live copy still valid | `tests/test_reference_pipeline.py` |
| 10. Every entry carries source, fetched_at, version, confidence | `tests/test_reference_pipeline.py` |
| 12. Every source unreachable -> still runs from cache | `tests/test_reference_pipeline.py`, `tests/test_compass_cli.py` |

Cases 6, 7 and 11 (Black Lion odds hash, wiki pagination, wiki sample sizes)
belong to the network sources, which come next. Case 8 (an interrupted pull
resumes) is covered for the ArenaNet loads in `tests/test_reference_arenanet.py`.

### ArenaNet datasets (`compass/sources/arenanet.py`)

Twenty-five `/v2` families, each a `ReferenceSource` built from an
`EndpointSpec` (endpoint, walk mode, first-load floor). They ride on the
document-03 client at `Priority.BACKFILL`, so a running market sweep or an
interactive question always wins the rate-limit budget.

**Walk modes.** `chunks` (items, recipes, skins, achievements): index, then
200 ids per request, progress saved after every chunk in the staging folder
under a fingerprint of endpoint + schema + build + id list - a changed build
starts over, an unchanged one resumes. `all`: `?ids=all` with the client's
own fallback to index + chunks. `index`: id-only endpoints (dailycrafting,
mapchests, worldbosses). `continents`: each continent plus every floor,
which is where waypoints and points of interest live.

**Freshness is the game build, not the calendar.** `is_due` asks the client
for `/v2/build` (poll-limited to once a minute) and compares it to the build
recorded in the manifest. If the build cannot be read the source is *due* and
the fetch then fails properly - "could not determine the current game build" -
rather than a quiet "not due" hiding an outage.

**"Unchanged" means the game data, not the bytes.** Every row carries the
provenance envelope (`observed_at`, `request_id`, ...), which differs on every
refetch, so `content_hash` strips the envelope and hashes the payloads in id
order. A rebuild that changed nothing reads as `unchanged`; one that changed
twelve items reports `records changed: 12 (e.g. ...)`.

**A whole chunk failing every retry is a failed fetch, not a hole.** The
client's `get_ids` records gaps and carries on; for a reference dataset that
would quietly adopt a file with 200-item holes. The loader raises instead,
keeps its progress, and the manifest says which chunk failed. Genuine 206
partials (a few ids) are accepted and counted as `missing` in the header and
the manifest; more than 5% missing is rejected.

**File shape.** JSONL: a `{"_compass": {...}}` header line (endpoint, build,
schema, request id, requested/returned, missing and invalid ids), then one
record per line via `Record.to_dict()`. `read_rows()` skips the header.

### Website sources (`compass/http.py`, `compass/sources/web.py`, `wiki.py`, `blacklion.py`, `gw2efficiency.py`)

**One polite downloader.** `HttpClient`: a real User-Agent, a minimum gap
between requests to the same host (`reference.throttle_seconds`, 1 s), and
the document-03 retry policy reused verbatim - `classify()` and
`BackoffPolicy` from `gw2api.retry` - so 429/5xx/timeouts back off, 400/404
never retry, and a 503 is reported as "the site says it is unavailable"
rather than hammered. Injectable transport and clock: the whole layer is
tested against `gw2api.testing.FakeTransport` in virtual time.

**Downloaded files** (`HttpFileSource`): one URL into staging. The URL comes
from `reference.urls`; an empty string means "do not download" and the
hand-obtained copy is used. The NAS copy is otherwise a *first-load-only*
fallback - once a live copy exists, a download failure marks it stale rather
than silently adopting whatever older file is on the NAS. The store tells the
source whether a live copy exists (`has_live_copy`) just before `fetch`.

**The wiki, through its API.** `WikiClient` does the two calls the store
needs: `list=categorymembers` paginated with `cmcontinue`, and
`prop=revisions` for 50 titles per request (`formatversion=2`, missing pages
flagged). `WikiCategorySource` walks a category resumably - progress and a
partial JSONL in staging, keyed by a fingerprint of the title list - and
stores each page's **raw wikitext** with `source: wiki, confidence:
estimated`. Parsing the drop-rate tables (rates *and* sample sizes) is left
to the step that builds container edges, so the stored form is the evidence
rather than an interpretation of it. `content_hash` is over `(title,
revid)`: a revision id changes exactly when a page changes.

**The gem store is structured on the wiki.** `Gem Store/data` is a list of
`{{Gem store entry |item |availability |cost |section |subsection}}`
templates, parsed with a brace-depth scanner so nested templates and
`[[links]]` inside values survive. `GemStoreSource` stores the parsed entries
plus the wikitext; `diff` *is* the change feed - `new`, `removed`, `price
change`, `availability` lines - and `keep_history` archives every outgoing
version under `history/` and appends each adoption's changes to
`changes.jsonl`. Retention: everything, as the spec suggests.

**The Disclosure of Odds is evidence, never adopted alone.** The article
body is found by walking nested `<div>`s from `class="article-body"`, split
into headed sections, and stored as text (plus the HTML fragment). The
content hash covers the text only - a styling change is `unchanged`, a
changed number is `needs_review` with a word-level `was:`/`now:` diff. The
structured pool tables the chest EV model needs are curated from this
snapshot in a later step.

**gw2efficiency's blacklist is an npm package.** The registry's `latest`
document gives the version and tarball; `commerce/blacklist/index.js` inside
is parsed for `{ id, name }` pairs. Pinned: cadence 0 and `auto_adopt`
off, so a new version is fetched only on `--force` and then reviewed.

Spec §7 cases 6, 7, 8 and 11 are covered in `tests/test_reference_web.py`.
Not built: NPC coordinates from the wiki's semantic properties (scope spec
§7.6 fallback chain) - deferred to the step that resolves vendor locations.


## Item screen (`compass/screens/item.py`, `graph/book.py`, `position.py`, `transactions.py`, `series.py`)

Build-order step 6: "the merged order-book/exit view" (scope spec §8.2; tab
review: Order Book and Exit Planner are one feature, the Exit Planner's
quantity-as-multiplier was exactly the wrong answer). The screen is a
*view* built by `screens.item.build()` from data already on this PC and a
`render()` that prints it; the command line is the first surface, a
windowed one renders the same view later (open decision #7: layout mock-ups
before building it).

**Order-book engine (`graph/book.py`).** Pure functions on `Book`:
`cumulative` columns; `walk` (fills level by level, reports what is left);
`sell_now` (nets the fee per level); `buy_now`; `competitive_buy` /
`competitive_sell` (one copper inside the spread; when the spread is already
one copper the order matches the top and queues behind N units - it never
crosses); `flip` (projected: order then listing; immediate: walk both sides;
immediate profit is not claimed when the book cannot fill it); `target`
(`price_for_net` finds the smallest listing price whose payout after fees
reaches the goal; then how many units the buy orders take at or above it
today). `CAVEATS` are constants and always printed.

**Transactions (`transactions.py`; recorder job `transactions`).** The API
keeps 90 days of `commerce/transactions/history`, so recording starts from
day one like the market. History pages are walked newest-first and stop at
the first page holding nothing new; only new rows are written, keyed by the
API's transaction id (the dedup key that makes multi-PC merges idempotent,
§4.1). Open orders and the delivery box are written whenever their
fingerprint changes; area rows say what was read, so a failure is never
"no orders". A quiet run writes no file. Known ids live in
`state/market/transactions-known.json`, pruned past 100 days. Transaction
ids never reach the log (§7.8). The `Ledger` reads every snapshot, dedups,
takes the open orders from the latest, and folds in manual entries from
`state/ledger/manual.jsonl` (append-only; `bought`/`sold`/`arrived`/`left`).

**Cost basis (`position.py`).** FIFO over the ledger, oldest first;
trading-post sells net the fee, manual sells are taken as entered. Reconciled
against the account (holdings + listed + delivery): tracked beyond held means
units *left another way* and the oldest lots go (FIFO); held beyond tracked
means no basis for those units - never zero. Sells with no purchase behind
them are counted, not profited. `Position` carries owned by location, listed,
on order, in delivery, reserved (0 until projects), safe-to-sell.

**Series (`series.py`).** A derived per-item store the recorder fills after
every prices sweep (`SeriesStore.fold`, idempotent via `folded.json`):
`state/market/series/<day>/<id % 64>.jsonl`, one line per snapshot holding
only the items whose best buy/sell/demand/supply changed (~4% per five
minutes), a full anchor on the first fold of each day, finished days
gzipped. Measured on the real archive: 161 snapshots folded in 28 s, 6.5 MB
for a day uncompressed. Since block 41 (section 4) every price over time -
the Item tab's chart, the phone's averages, the CLI item screen - is read
through ONE function, `compass.history.over_time.price_over_time`: this series
wherever it reaches, the price history store before it (minute lines for a
window of two days or less, hourly for ninety days or less, daily for the
rest; DataWars2's line on a day both sources hold). `local_ranges` and
`gw2app_ranges` went with it; gw2.app's price pages are read by nothing.

Not in this step: project reservations (step 7), the windowed surface, a
price *chart* (the CLI prints ranges), alerts on a required price (the
watchlist merge from the tab review).


## Data contracts and golden questions (`compass/contracts/`)

**The standing rule, set by the owner 2026-09-11: no loader or walk is rewritten
until its contract and its golden questions exist and pass on the data currently
adopted. Write the guard first, then change the thing it guards.**

Why it exists: four properties vanished from the wiki pull during a rewrite and
nobody noticed. What caught it was a count guard firing on a *different*
property, by luck. A fifth was still missing after that. A list of names that
lives only in the code cannot catch its own omissions.

**A contract** is one plain file per dataset in `compass/contracts/`, naming what
must be present - each property, table or field - with a floor taken from a real
load, and for a fact which side it is keyed on. The contract is the
specification; the loader is tested against it. `test_contracts.py` fails when
the code's query list and the contract differ by one name, in either direction.

Adoption checks the contract first, item by item, naming what is missing
(`contract_problems` in `pipeline.py`). It owes nothing to a previous copy, so a
first load on a fresh machine is protected exactly as the hundredth here is. The
count-against-previous check stays behind it as a second net. `status` prints
"contract satisfied" or exactly what is short, beside each dataset's freshness.
`reference.check_contracts` turns it off, which only the test worlds do, because
their floors come from the real account.

**Golden questions** (`golden-questions.json`) are facts the data must still
answer, asked of the data itself after every load and every code change. They
test the purpose rather than the plumbing: the acquisition pull kept its row
count exactly while being filed under the wrong page, and could not say who sells
a Mystic Clover at all. A question needing a load that is not adopted yet reports
as waiting rather than being silently skipped.

## The window (`compass/server.py`, `window.py`, `webview.py`, `web/`)

**Decided by the owner (2026-09-10):** screens are pages served by Compass,
opened in an app-style window on the second monitor through the WebView2
runtime; a setting (`window.browser`) opens them in a chosen browser in app
mode instead; never a dependency on the Edge browser. Screen *layouts* come
from the owner's design session, approved piece by piece - never proposed
from here.

**Server.** `ThreadingHTTPServer` on 127.0.0.1 (`window.port`, 0 = free
port). `AppState` holds the graph (reference data, prices, depth), the trade
`Ledger` and the `SeriesStore`, built once in a background thread (the page
shows the loading stage until then) and rebuilt only when the latest snapshot
of any kind changes (checked every 30 s, swapped under a lock). The depth
snapshots are indexed at load, so the first book lookup goes through the
index (§7.7: nothing recomputes per request). Measured on the real folder:
load 4 s, first item request 119 ms, later ones ~30 ms, history 9 ms. Routes
are listed in the module docstring; the item screen's data is
`item_payload`, all copper integers, formatted by the page.

**Engine host (`webview.py`).** No third-party code: ctypes drives the
engine's COM interfaces by vtable position, the positions taken from
`WebView2.h` of the pinned SDK version (a test pins them). The loader DLL
(`WebView2Loader.dll`, BSD) is fetched once from the published package into
`reference/webview2/` and checked against a pinned SHA-256; the runtime
itself is whatever Windows has under `Program Files (x86)\Microsoft\EdgeWebView`.
Started with `--autoplay-policy=no-user-gesture-required` and the
background-throttling switches off, so sounds play without a click and the
page keeps ticking behind the game. Window placement is saved to
`state/window/placement.json` and restored when that monitor is present.

**The page (`web/`).** One shell, one script, one stylesheet, one token
file. Rules from the owner: game words on every label (never "order book",
"FIFO", "basis"); a control used in more than one place is one function
(`rangeBar`) producing identical DOM; missing data is said in place, never a
blank or a zero; consumption shows as Used and is outside every gain or loss;
every colour is a token in `tokens.css` and nothing else names a colour (a
test greps the stylesheet and script for literals); no list scrolls inside a
panel - `fold()` (one function) caps a list at five to ten rows sorted by
what matters and collapses the rest into one line with a show control
(buy orders, sell listings, trades, characters). Tabs not yet designed
show only their agreed placeholder text.

**Get more** (`getmore_payload`, `/api/item/<id>/getmore`): the cost
engine's answer, called with `count_owned=False` so the finished units held
are not set against the need - the tab's question is how to get *more* -
while every other holding still counts as opportunity cost. The quantity
box starts at 1 when none is held, otherwise at safe-to-sell. Rows carry the
true cost (`total + opportunity - recovered`), the confidence with its
source pulled from the step note (`estimated, from 52,207 recorded
salvages`), the blocked reason, or - when the cost exceeds what `value()`
says the item yields - *a road exists but costs more than it yields today*;
blocked and losing routes are ranked last but never dropped. Steps come
from `Step.to_dict()` with the waypoint code lifted out of `where`.

**Worked out off the request thread.** A walk takes ~30 s for an item with
many salvage and container sources, so `AppState.getmore` starts one worker
and answers `{"working": true}` until it lands; answers are cached per
(item, quantity, data version) and dropped when the data reloads. One
`_engine_lock` serialises walks: the engine keeps a running ledger on the
graph and two at once would tread on each other. The read-only
mysticcrafting database is opened `check_same_thread=False` for the same
reason (Python's sqlite3 is built serialized, and nothing can write through
a `mode=ro` handle).

**My position** (`position_payload`): cost of what you hold from the FIFO
walk (tracked of held, unpriced units named, average, total paid,
`price_for_net(average)` as the break-even listing, recorded-since); where
they are, one line per place that can hold the item (material storage only
for ids in `api-materials`; characters holding some largest first, tagged
`kind: character` so the page folds past five; bank; shared slots; the other
characters checked; characters whose bags were not re-read as "not recorded
since"; listed to sell and the delivery box for tradable items from the
ledger, or "not recorded since" when that area failed) and a total;
committed and free: reserved by projects (0 until step 7), held back by the
owner (`state/ledger/holdbacks.json`, set through `POST /api/holdback`,
zero removes it), safe to sell = held - reserved - held back, which is the
Market tab's quantity default.

**Launchers.** `Market Recorder (no window).pyw` runs the recorder under
`pythonw.exe` with no console for the logon task; a refused second copy
logs one line and exits 0. `Start Market Recorder.cmd` stays for manual use.


## Market recorder (`compass/market.py`, `archive.py`, `holdings.py`, `watchlist.py`)

Build-order step 2. Four repeating jobs on one `GW2Client`, so the rate
limiter's priority queue is the arbiter: the fast lane (`listings-watch`,
`holdings`) runs at `ACCOUNT_SYNC`, the full-market sweeps (`prices`,
`listings`) at `MARKET_SWEEP`. Within a cycle, due jobs run fast lane first;
each job's next run is measured from its *finish*, so an overrun delays the
next snapshot rather than queueing a burst. The overrun itself is logged and
written to `state/market/market-health.json` - scope spec §4.4: a silent
slowdown must never look like fresh data.

**Owner's decisions (2026-09-10):** depth for the full market, not a
watchlist (cannot be backfilled; disk is cheap); two speeds; watchlist
auto-populated from holdings plus manual additions; compressed; report
disk growth after a week.

**Snapshot files.** `archive/market/<kind>/<day>/<HHMMSS>-<run>.jsonl.gz`.
A header line carries what every row shares (request id, game build, schema,
source, confidence, scope, machine, ids requested); rows carry the payload
plus their own `observed_at`; a trailer line says how the sweep ended -
`missing_ids`, requests spent, whether it resumed. A `.jsonl.part` is the
plain file while a sweep runs; `finish()` compresses it in one piece and
swaps it in. `iter_snapshot` reads either, flags a `.part` as incomplete,
and flags a truncated `.gz` rather than raising.

**Resume.** `SweepState` from `gw2api.storage`, keyed by a fingerprint of
the id list and chunk size, saved after every chunk alongside the in-flight
missing ids. A restart with the same id list continues the same part file
and run id. The watchlist changes often, so a watch sweep more usually
starts over - it is three requests.

**Holdings** are read from `account/materials`, `account/bank`,
`account/inventory` and every character's bags via the bulk characters
endpoint, each area on its own so one failure names itself without losing
the others. Zero counts are dropped. The permission check runs once against
`/v2/tokeninfo`; a key without `inventories`/`characters` disables holdings
with the scope named, and the fast lane is the manual list. Holdings ids
persist in the schedule file so the fast lane is right immediately after a
restart.

**Disk accounting.** `growth_report` sums per kind and per day folder,
excludes today (still filling) from the per-day average, and projects a
year. `market status` prints it. The manual watchlist is
`config/watchlist.json`; holdings are folded in at run time, never stored
in it.

Not addressed: coordinating the per-IP rate limit across machines (scope
spec open decision #8). One recorder runs, on the dedicated PC; the
`machine` field in every header keeps merges honest later.


## Conversion graph, confirmed edges (`compass/graph/`)

Build-order step 3; document 01 steps 1-3. Nodes are items (from the
reference store's `api-items`), currencies and gold. Edges built so far:
`craft` from `api-recipes` (both the 2022 ingredient schema and the older
item-only one), `tp_buy` / `tp_sell` from the recorder's latest order-book
snapshots, `vendor_sell` from `vendor_value`. Tradability is corrected
against the gw2efficiency blacklist and the item's binding flags.

**Loaders.** `ReferenceData.load` reads items (1.5 s for 74k), recipes,
currencies and the blacklist; `find()` resolves an id or an exact name and
lists candidates on ambiguity. `MarketData.load` reads the latest complete
`prices` snapshot in full (small) and loads order books lazily: one line
filter over the latest full `listings` file and the latest `listings-watch`
file for the ids a query touches, the newer observation winning per item.
The trailer's `missing_ids` become "depth unknown" for that item - a gap,
not a zero.

**Valuation.** `net_after_fees` applies the 5% listing and 10% exchange fee
(each at least 1c) once, at the edge. `value(item, qty)` walks the buy
tiers, then vendors the remainder (or reports it unsellable); the marginal
unit at volume realises the vendor price, which is the quartz answer
without any special case. A list-price estimate is computed separately and
never summed in. `cost(item, qty)` compares walking up the sell tiers
against every recipe for the item, recursing with a depth bound, a cycle
guard and a `(item, qty)` memo; a currency ingredient other than Coin, a
book that runs out, or a missing depth makes the route `unknown`, and an
unknown route is chosen only when no known one exists - and then labelled.

**Confidence** is the minimum along the route. `freshness()` reports the
age of every snapshot used and the game build, and the commands print it.

Not built here: constraints from account data (step 4), curated edges
(step 5), time discounting and velocity (needs history), the full-graph
opportunity scan (last).


## Account state (`compass/account.py`; graph step 4)

The recorder's holdings job makes one characters request and writes two
snapshots from it: `holdings` (items, as before) and `account` (per
character: level, profession, crafting disciplines and ratings,
last_modified; plus `account/recipes`, `account/wallet`,
`account/dailycrafting`, each area on its own so a missing scope names
itself without losing the rest). `AccountState.load` reads the latest of
each; the graph never calls the API.

**One ledger per walk.** `Graph.cost` starts a `_Ledger` from the account's
holdings and wallet. Every node takes what it can from the ledger before
costing the shortfall; options (buy, each recipe) are evaluated on a
snapshot of the ledger and only the chosen option's consumption is kept, so
evaluating a rejected craft never uses up materials the direct need wanted.
The memo is disabled when account data is present - a node's cost then
depends on what earlier branches consumed.

**Constraints never delete an edge.** A craft step with no capable character
or an unlocked recipe carries `blocked` with the remedy (closest character
and how far, or "learn it from its recipe sheet"). Selection prefers known
and unblocked, then known but blocked, then unknown; a blocked route is
chosen only when nothing else exists, and then labelled.

**Time gates.** `/v2/dailycrafting` ids are slugs of item names
(`charged_quartz_crystal`); `ReferenceData.daily_gated` matches by slug, the
ledger counts runs per gated item, and `gated_days` is the largest - two
different daily crafts can happen on the same day.

**Areas, not just rows (owner review, 2026-09-11).** Every holdings and
account snapshot carries one `{"kind": "area", "area": ..., "observed":
bool}` row per area (material storage, bank, shared slots, characters as a
group, each character's bags; characters, recipes, wallet, dailycrafting).
`AccountState` keeps three states per area - observed, not observed since T
(found by looking back through older snapshots), never looked - and the
graph words itself accordingly: a missing wallet is "cannot say", missing
recipes never block a step, a missing holdings area is named while the
observed areas still answer. Nothing pretends an unread area is empty.

**Two prices for owned materials.** Every owned unit set against a need is
also valued through `value()` (buy-order walk, after fees) as
`Step.opportunity`; `CostResult.economic` is gold plus opportunity and the
route ranking uses it, so using up materials you could have sold is never
free, and craft-versus-buy stays consistent with the value model.

**Daily gates by table.** `/v2/dailycrafting` ids are matched to item ids
through the fixed `DAILY_CRAFT_ITEMS` table (`lump_of_mithrilium` -> 46742,
one L versus two, and same-named container items excluded); ids the table
does not know are surfaced by `compass account`, never guessed. Days are per
account per day: for each gated item, crafts needed plus one if today's is
already done (only when the dailies area was observed), and the plan's
count is the largest, named by its item.

**Crafter choice** is active discipline at the rating first, then inactive
with a swap note, then the closest character and how far short.

Not here: material *reservations* across saved projects (step 7), and the
`last_modified` gating of detailed character fetches (the bulk summary is a
single request for 27 characters, so it is not worth it yet).


## Curated edges, part 1: Mystic Forge and vendors (`compass/graph/curated.py`, `places.py`)

Build-order step 5, first two edge types, from the Mystic Crafting SQLite
in the reference store, opened read-only and queried per item as the walk
touches it (`lru_cache`), so nothing is loaded that a question does not
need.

**Vendor offers.** `VendorSellsItem` joined to `Vendor`, live rows only
(`IsHistorical = 0` on both, availability `Current` or blank); every
`VendorSellsItemCost` row of an offer is a *combined* cost (100 karma **and**
96 copper), currency ids matching `/v2/currencies`. Identical offers at many
vendors fold into one, represented by a vendor that has coordinates, with a
count. In the graph, coin costs are gold; other currencies go through the
same wallet ledger as recipe ingredients (covered -> confirmed-as-curated,
short -> unknown with the shortfall named); item costs recurse. Caps:
daily/weekly become gate days on the ledger (named "item at vendor"), a
total cap below the purchases needed blocks with the remedy, a character
cap is a note. `Requirement` has its wiki markup stripped.

**Where (scope spec §7.6).** `Places.load` indexes 3,525 waypoints and the
landmarks from `api-continents` (deduplicated across floors, in continent
coordinates - the same space the vendor database uses). A vendor with
coordinates gets the nearest waypoint's name and chat code, and the nearest
landmark when it is closer; `{0,0}` means "not on record", and the step says
so rather than pointing somewhere. WvW vendors resolve against the Mists.

**Forge recipes.** `Recipe.IsMysticForgeRecipe = 1` with `Ingredient` rows;
the database's own "... Average" pseudo-recipes (output 0) are skipped; an
ingredient with `ItemId = 0` (a "Symbol", a token) is an unknown child, not
a free one. A recipe named "(random)" is priced as expected attempts from
`compass/curated/forge_chances.json` (chance, source, note - version
controlled, as document 01 §8 wants) and marked `estimated`; without an
entry it is `unknown`. Confidence for the rest is `curated`.

Run for real: the reagent a vendor sells at 1s 50c against a 1s 76c listing,
Mystic Clovers at ~31% per attempt with Philosopher's Stones bought from
Miyani for spirit shards from the wallet, obsidian shards for karma.


### Owner review of part 1 (2026-09-11): what changed

**Maps, not continents.** `Places` indexes maps with their `continent_rect`
and sector names. A vendor's area name (a sector, occasionally a map name)
resolves to candidate maps; coordinates disambiguate; several instanced
copies of an area prefer the largest rect (the open-world one). The nearest
waypoint and point of interest are searched *within that map only*. No
candidate map -> "map not on record". This is what stops a Super Adventure
Box waypoint being offered for a vendor in the Hall of Memories.

**Random forge recipes carry their distribution** (`graph/research.py`).
The wiki research pages the store already holds use `{{SDRH}}` /
`{{SDRL}}` tables; each line's fields are *how many attempts* produced each
outcome, so summing them gives the distribution and the sample size, which
the output shows. Per-outcome quantities are prose on the page and live in
`compass/curated/forge_outcomes.json` with the source; ranges use their
midpoint; outcomes with no item (a random lodestone) are unpriced and named.
The forge step costs the expected attempts' inputs, values every failure
outcome at the quantity actually expected (walking the book), and carries it
as `Step.recovered`; `CostResult.economic = gold + opportunity - recovered`
and the ranking uses it. The earlier single-chance table is gone.

**Fastest route.** At the top level, among known and unblocked options, the
quickest by (gate days, crafting time) is reported as `CostResult.fastest`
with its extra true cost when it differs from the cheapest. No ranking rule
on time - the owner's decision.

**Masteries.** `account/masteries` is a new area in the account snapshot
(`level` = index of the highest trained level). `ReferenceData.find_mastery`
matches a vendor requirement against every mastery level and track name
from `api-masteries` (longest match wins; a track name plus a roman numeral
picks that level). Trained -> noted; untrained -> blocked with the remedy;
masteries not recorded -> "cannot say"; unrecognised text -> "(not checked)".


## Curated edges, part 2: containers (`compass/graph/drops.py`)

**Data.** `DropResearch.load` builds one `ContainerDistribution` per container
item from the stored `wiki-drop-rates` pages (archive, historical and header
sub-pages skipped): `contents` are `Content(kind, id, name, expected per
opening, note)` with kinds `item | currency | coin | gear | unknown`, plus the
sample size, source, level note and any `requires` (a key per opening).  Two
page formats are parsed:

* research tables (`{{SDRH}}` / `{{SDRL}}`, via `research.py`, whose argument
  splitter now honours nested braces and spaces in aliases - the earlier
  regex truncated "Thick Leather" to "Thick"): `count / Total` per slot; a
  page without `Total` fields is one-outcome-per-attempt (the forge case) and
  uses the sum of counts, exactly as before;
* individual-contents tables (`parse_contents_tables`): one wiki-table row per
  opening; cells parsed for `N {{item icon|X}}`, `{{token|X|N}}`,
  `{{coin|N}}`, `{{Container research icon|id}}`, a trailing item id, gear
  prefixes (`mw80` = masterwork, level 80), `X` for an unrecorded amount
  (counted as 1 and reported).  Summary sections ("Result", "Consolidated")
  and rows ("Total", "Average") are skipped; a page with research tables does
  not also have its summary tables parsed.  Where a page has level-80
  sections only their rows are used.

A page maps to its container through `item #NNN` in the table header (600
pages), else the title against item names with the rarity in the title or a
`{{rarity|x}}` tag choosing between same-named variants; when several same-
named, same-rarity items remain (level-scaling copies) the distribution is
attached to all of them.  World chests that are not items map to nothing.
Names resolve through `NameIndex`: exact item name, `(N)` stripped, the
`{{token}}` aliases (`tc`, `ss`, `Bloodstone Dust`), currencies, "Coin" ->
gold; equipment-shaped names ("Masterwork equipment", "Rifle (weapon)") ->
`gear`; anything else stays `unknown` with the page's wording.

**Black Lion Chest.** `compass/curated/black_lion_chest.json` holds the pool
structure from document 02 (guaranteed, pool A, pool B, fifth slot; fifth-slot
figures absolute).  At load every line's `text` must appear in the odds page
in the reference store, else the table is refused and the wiki page's
estimate carries a note.  Rotating item, dye kits, weapon sets, glyphs and
nodes are `unknown` contents; the key is a `requires` entry.

**Value side** (`Graph._value`, depth-bounded by `OPEN_DEPTH = 3`, loop-guarded
by a stack): `_open_value` values each content at `round(expected x quantity)`
units through `_value` (fractions below one unit value one and scale), coin
directly, `UNLOCK_NOTE` items and `gear` / `unknown` / `currency` as unpriced
with the reason; keys through `_buy_step` when tradable, else the result is
`usable = False` with the reason in `blocking`.  `_prefer_opening` makes
opening the method when it is usable and beats selling or vendoring; otherwise
a note says what opening would give and why it did not stand.  Account-bound
items get `_redeem_value`: over `MysticCraftingData.offers_costing(item)`
(live offers paid with the item, coin extras only, festival offers skipped)
the best `value(output, purchases x quantity) - coin` wins, fewer tokens than
one purchase scaling that purchase; shown as a `redeem` step with the route.
`ValueResult` gained `method`, `opened` and `alternatives`.

**Cost side:** `_open_candidates` = containers that give the item and are
obtainable (tradable and not blacklisted, owned, or sold by a live vendor),
best expected yield first, capped at `OPEN_CANDIDATES = 6` and only at depth
<= `OPEN_COST_DEPTH = 1`.  `_open_step` costs `ceil(need / expected)` openings
of the container (and keys) through `_cost`, values every other content at its
expected quantity and carries it as `recovered`; the `vendor_buy` step now
passes a child's `recovered` up, which it did not before.  `_preload_books`
adds the candidates' containers, keys and contents to the one listings pass;
`_preload_value_books` does the same for the value walk, including redemption
outputs of bound contents.

**Known gaps, on purpose.** Keys and gems have no gold value until the
currency step, so an owned key counts as "nothing given up" and a route that
opens chests with owned keys can show a negative true cost (the other
contents outweigh the route) - reported as it is, for the owner to rule on.
Wallet currencies among contents are unpriced until the currency step; gear
until salvage; unlock items until the skins step.


### Owner rulings after containers (2026-09-10): gems, opportunity, negative cost

**Gem exchange edge.** `MarketRecorder._record_exchange` runs after every
successful prices sweep: `commerce/exchange/coins` at 10g / 100g / 1,000g /
10,000g and `commerce/exchange/gems` at 100 / 1,000 / 10,000 gems, written as
an `exchange` snapshot (header carries the prices run id; a failure is logged
and noted on the prices run, never fatal).  `MarketData.exchange` (`Exchange`
in `loaders.py`) reads the latest ladder: `coins_for_gems(n)` uses the
sell-side rung at or below `n`; `coins_to_buy_gems(n)` the cheapest buy-side
rung whose purchase covers `n`.  `Graph._gem_step` (currency id 4) takes the
wallet first - those gems carry `opportunity = coins_for_gems(covered)` - and
buys the rest with gold at the recorded rate; no snapshot -> unknown, with the
remedy.  A vendor step now adds a currency child's gold to its own total.

**Opportunity through every edge.** `_opportunity` phrases by
`ValueResult.method` (if sold / vendored / opened / redeemed at a vendor /
used); "cannot be sold, so nothing is given up" only when the method is
`unsellable` or `unknown` with a zero total; an unknown value is an unknown
opportunity.  New `use` edge (`_use_value`): for an item that containers
require (`DropResearch.requiring`), the best of `open value of the containers
(requirements ignored) - cost of buying them`, only for containers that can
be bought; fractions of a purchase scale.

**Unknown inputs.** In `_cost`, an owned input whose value is unknown makes
its step (and so the route above it) `unknown`, so it can never rank on a
cost that treats that input as free.

**Negative true cost.** Kept and ranked (the owner's rule: honest, and the
scanner's signal).  `Graph.cost` marks `pays_for_itself` when the top-level
economic cost is below zero, the route is known and unblocked, and writes a
JSON line to the journal (`state/graph/pays-for-itself.jsonl`, path passed by
the CLI) plus a log line.  The CLI headline reads "pays for itself: this route
returns about X more than it costs, and the <item> come with it".


## Curated edges, part 3: salvage (`compass/graph/salvage.py`)

**Data.** `SalvageResearch.load` reads `wiki-salvage-rates` (user pages,
footers and pre-patch archives skipped) into `SalvageDistribution(subject,
kit, method, outcomes, samples, source)` per item, with a reverse index
`sources_for(item)`.  Four shapes:

* `{{Salvage research header}}` (`icon links` = columns, the first is the
  subject) + `{{Salvage research line|group|count|out...}}`; lines are
  summed per `group`.  A group that names a kit (`Salvage Kit` /
  `Salvage-o-Matic` / `Salvage Tool`) is the kit, the subject is the page's
  item; otherwise the group is the subject's shape: `Superior` on the rune
  page -> every `UpgradeComponent` named `Superior Rune of ...`, `Amulet` on
  the dark-energy page -> ascended trinkets, an amulet's name on the
  Salvaged Excellence page -> that item.
* research tables per section (the unidentified-gear pages): the tool slot
  with the largest count is the kit, a heading mentioning identifying (but
  not "no identify") sets `method = "after identifying"`, `Exotic
  equipment` becomes a `gear` outcome.
* the relic table: rows `[[Relic]] | qty | kit | motes | charms...` summed
  per relic.
* the Research Note tables: rows `Rarity Level | {{item icon}} | ... |
  Average`, the average notes per salvage as a `currency` outcome; `Asc` /
  `Master` / `MW` abbreviations and `#itemct` suffixes understood; zero-note
  and unsalvageable sections skipped.

**Kits.** `compass/curated/salvage_kits.json`: uses per kit and the fee of
the endless ones (with aliases as the pages abbreviate them).  `Graph._kit_cost`
prices a use from `per_use_copper`, else from the cheapest all-coin vendor
offer for the kit item divided by its uses, else "not priced".

**Value side.** `_salvage_value` runs for every item (unless `NoSalvage`,
depth-bounded, loop-guarded): each outcome valued at the expected quantity
through `_value`, the kit's use deducted, the best priced kit chosen; a kit
with no priced use is kept only when nothing priced exists, as an unknown.
`_prefer_salvaging` (inside `_prefer_opening`) makes `salvage` the method
when it beats the current figure, else notes what salvaging would give.

**Cost side.** `_salvage_candidates` (obtainable sources, one per source,
`OPEN_CANDIDATES`, depth <= `OPEN_COST_DEPTH`) and `_salvage_step`: sources
through `_cost`, kit use as a `currency` child (unknown when unpriced),
other outcomes as `recovered`.  Both preload walks include salvage outcomes.

`GEAR_NOTE` now reads "random gear - no salvage research on record, not
priced": the pages cover named items, not random drops by rarity.


## Currency valuation (`compass/graph/currencies.py`)

**Derivation** (`derive`): gold is rated 1:1 and gems from the exchange
ladder before the first pass; overrides from `graph.currency_values` are
rated as flat ladders.  For each unrated currency, `MysticCraftingData.
offers_paid_in` gives every live folded offer; `_candidates` keeps offers
whose other costs are all known (`_other_costs`: gold, gems, a rated
currency's `value_of`, an item's `_replacement_price`), values one purchase
through `Graph.value` and keeps those with a positive net; the rest are
grouped by what they wait on.  Passes repeat over the unrated currencies
until one adds nothing (`MAX_PASSES` as a guard).  Unresolved currencies get
their grouped reasons as `waiting` - the dead-end log - or "no live vendor
offer is paid in it".

**Ladder** (`_ladder`): for each rung amount, purchases go to the offer whose
*next* purchase has the highest marginal rate; a binary search finds the last
purchase whose marginal still beats the runner-up's (net values are memoised
per purchase count and monotone, so this is a valid search); then the next
offer takes over.  Caps bound purchases (`_cap`: the tightest of total, daily,
weekly, shown as its note).  A rung records what was spent, what it earned and
the routes with their method and value.  `CurrencyRate.value_of(n)` reads
the ladder from the bottom up: linear within a rung's span at that rung's
marginal, the last marginal continuing beyond the top.

**Value side additions** that the derivation needed: `_craft_value` (recipes
consuming the item, `CRAFT_CANDIDATES` best-priced outputs, other
ingredients at replacement price, crafter checked - blocked recipes stay
alternatives) and `_forge_value` (deterministic forge recipes consuming the
item, ranked the same way); `_batched` values a partial batch at its share of
the next batch so marginals are smooth (also applied to redeem and use); a
`_value` memo keyed by (item, quantity, stack); `preload_for_offers` for one
listings pass.

**Currency step** (`_currency_step` / `_currency_price`): coin 1:1; gems by
the exchange; override; derived ladder; else unknown with the remedy.  The
wallet covers what it can and carries `opportunity = value_of(covered)`; a
shortfall blocks the step ("cannot be bought with gold") rather than pricing
it, since currencies are earned, not bought.

**Files**: `state/graph/currency-rates.json` (loaded by every command) and
`currency-dead-ends.txt`.  The `currencies` command derives, prints ladders
with holdings, prints the dead-end log, and saves both.

### Owner's three fixes (2026-09-10)

Kits: `_kit_holding` checks holdings for the kit item (shared, bank, bags)
and gives the remedy from `_replacement_price` or the forge recipe; the best
kit ranks on cost, the best *held* kit rides along as a `salvage_held` child
and is printed beneath.  `_kit_cost` prices a forge-made kit from its recipe
(ingredients at replacement price) over its uses.  `ContainerDistribution.
requires_any` carries every item id that satisfies a requirement;
`DropResearch.requiring` indexes them all; `_requirement_lots` spends the
held ids first.  The pays-for-itself journal path is fixed under `state/`
and passed by every command that builds a graph.


### Keeping questions fast

Two guards, after a 2,000 Silk Scrap question took over seven minutes: 120
single-item scans of the listings file (4.7 s each) and a cost tree of some
25,000 calls with the same subtrees recomputed many times.

* **Ledger-free cost memo.** `_cost` keeps a result under `(item, need)`
  when nothing in it set anything owned or held against a need (`_uses_ledger`
  walks the steps for `have`) and no time gate was registered while it was
  built.  Such a result is the same wherever it appears, with or without an
  account.  Results that used the ledger are never kept.
* **Snapshot index** (`loaders.SnapshotIndex`).  The first request for books
  from a snapshot is a plain scan, as before - the preload asks for everything
  a question can touch in one go.  A *second* request for the same file means
  the walk found something the preload could not foresee; the file is then
  copied uncompressed under `state/market/index/<kind>/` with a table of each
  item's row offset (one more pass), and every later lookup is a seek.  The
  copy is a derived cache, rebuilt from the archive at will; older copies for
  the kind are removed when a newer snapshot is indexed.  With no index
  directory (tests, library use) nothing is written and every request scans.


### Owner's five changes after the first ladders (2026-09-10)

**Pact Supply Network Agents.** Since block 40 (section 5) from the game's
own data and the wiki on disk, never a gw2.app pull (the refresh job's weekly
`gw2app-psna` source is gone): `compass/graph/pact.py` reads the wiki's
Template:Pact Supply Network Agent row (`reference/wiki-pact-supply`: the day's
index, whole days since 29 October 2015 08:00 UTC modulo seven, and the place
of each of the six agents on each day), gives each place its map and chat code
from the game's map data (`api-continents`), and takes the recipe pool from the
wiki's recipe unlocks page, each sheet named to its item id by the item data.
No source exists for the recipe an agent sells today; the pool is split by
rarity from the item data.
`MysticCraftingData.vendor_offers` marks the agents' offers `pact_supply`
with `daily_cap = 1`.  In the currency search the agents' offers become one
`pact` route: per purchase the better of the fixed offers and one draw from
each rarity pool (`_expected_max` over independent uniform draws), `agents`
purchases a day.  The route text names the pools, the assumption and the
agents' places today with chat links; a vendor step says the same.

**Forge and craft shortlist.** `_cheap_estimate` ranks the recipes that
consume an item by output-at-best-buy minus other inputs at lowest sell (or
currency rate); the best `CRAFT_CANDIDATES` go through the full model.  Net
is floored at zero; a losing recipe is remembered as `ValueResult.losing`
and the currency search reports "a road exists but loses money at today's
prices" separately from "no road to gold at all".

**Routes kept apart from prices.** `find_routes` (search, passes until
stable, `KEPT_ROUTES` per currency, fingerprinted by game build and dataset
versions) writes `state/graph/currency-routes.json`; `price_routes` prices
kept routes in dependency passes and writes `currency-rates.json`.  The
recorder calls `_reprice_currencies` after every successful prices sweep
(setting `market.currency_reprice`): a search when the fingerprint changed,
a re-price otherwise; skipped for an hour when the last run took longer than
the prices interval.  `compass/graph/factory.py` builds the graph for both
the command line and the recorder.

**Help text.** The default settings folder contains `%UserProfile%`; argparse
reads `%` as a format code, so the help string escapes it.

**Ladder heading.** "Each rung is what that amount is worth spent today":
`describe` says "spent today" on every rung.


## The gw2.app puller (`compass/gw2app.py`) and its consumers (`compass/graph/gw2app_data.py`)

**Puller.** `Gw2AppPuller` owns one queue: `next_task` serves a due feed
first (`FEEDS`, cadence per feed), else the next item task from `build_plan`
(held/watched incl. the chest and the statuette first, then tradable, then
the rest; per item its `item` page - the `prices` and `hourly` lanes went in block 41, section 3), skipping
what the cache already holds (`_done` sets scanned from the folders at start;
`DAILY_ITEMS` refresh daily).  `step` makes one request through its own
`HttpClient` (throttle = 1/rate, no internal retries): 404/400/410 are
recorded as missing and skipped; 429, 5xx and transport faults back off at
once (30 s doubling to 30 min) and keep the task.  Records: item pages
compact JSON with the envelope; price history as gzip columns with a
`table` line naming it third-party-derived; feeds with their name.  Health
under `state/gw2app/health.json` (requests, rate over the filled window,
errors, cached counts, queue, ETA); progress in `progress.json`.  The
puller is its own program (`python -m compass gw2app run`, beside which it keeps the
refresh job running); with `market.gw2app_enabled` false it pulls nothing and its
health file says `switched_off` (block 41, section 3).

**Consumers.** `Gw2AppData` reads one page at a time (`page(item_id)`),
never the whole cache: `guaranteed_contents` / `rotating_item` (the chest's
`usedIn`), `vendor_offers` / `offers_costing` (vendoritem entries as
`VendorOffer`s, negative ids, vendor name suffixed "(per gw2.app)"),
`vendor_waypoint`, `forge_expected`, `wizard_vault_listings`, `timer_names`;
`log_difference` appends one JSON line per distinct key under
`state/gw2app/<kind>-differences.jsonl`.  `DropResearch.get` folds guaranteed
contents in lazily (`_with_guaranteed`), replacing the curated chest's
"Guaranteed Rotating Item" line with the named item.  `Graph._redemption_offers`
unions the vendor database with gw2.app's catalogue; `_vendor_step` prefers
gw2.app's waypoint and logs when the map data pointed elsewhere;
`_forge_step` logs an expected yield that differs by more than a tenth;
`_wizard_vault_routes` adds astral acclaim routes to the currency search;
`compare_timers` diffs names with the Estreya schedule (written by the
`gw2app` command).  The cost side's reverse container index stays wiki-only:
the cache is per item and is not scanned whole.
