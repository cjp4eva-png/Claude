# gw2api-client

A Guild Wars 2 API client built to the behaviour spec in
[`docs/api-client-spec.md`](docs/api-client-spec.md). It is the layer everything
else sits on, so its failure modes matter more than its features: getting this
wrong corrupts every number downstream silently rather than loudly.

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

`examples/hub_sweep.py` runs the whole flow against a fake transport - no key,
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
```

Everything above `endpoints/` is unaware of rate limits and retries. That is the
deal: get the bottom layers right once and no caller has to think about them.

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

Time is injected, so the full backoff ladder and the weekly re-probe window run
in virtual time:

```console
$ python3 -m unittest discover -s tests -t .
Ran 95 tests in 0.054s
OK
```

`pytest` works too, if you have it.
