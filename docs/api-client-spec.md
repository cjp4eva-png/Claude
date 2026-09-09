# GW2 API Client — Behaviour Specification

The layer everything else sits on. Small, and getting it wrong corrupts every number downstream
silently rather than loudly.

---

## 1. Non-negotiables

1. **Pin the schema version** on every request.
2. **Never let a failed fetch look like a zero.** A gap is a recorded fact.
3. **Only the hub talks to ArenaNet.** The rate limit is per IP, shared across your machines.
4. **Every stored record carries provenance.**

---

## 2. Schema version

Always send `?v=` as a query parameter. Never the `X-Schema-Version` header — it triggers CORS and
has a known bug returning the wrong version.

```
GW2_SCHEMA_VERSION = "2022-03-23T19:00:00.000Z"   # config, not a literal
```

**Why this matters more than it looks:** with no `v` parameter the API serves the *earliest* schema
for backward compatibility. Consequences:
- `characters` omits `buildtabs` and `equipmenttabs` (need `2019-12-19` or later)
- `characters` omits `last_modified` (needs `2019-02-21` or later)
- Equipment `location` / `count` / `tabs` fields absent (need `2019-12-19`)
- **Recipes with currency ingredients vanish from the index entirely** (need the 2022 schema)

That last one is the dangerous one — legendary crafting is exactly where currency ingredients occur,
so an unpinned client has holes in the recipes the project planner cares about most.

**Pick a version at or after 2022-03-23** to get currency ingredients, and record which version
produced any stored data. If you later bump it, that's a data-provenance event, not just a config
change.

**Enum defensiveness:** ArenaNet does not consider adding enum values a breaking change. New values
appear without a schema bump. Parse unknown enum values into an `unknown` bucket with the raw string
preserved — never crash, never silently drop.

---

## 3. Rate limiting

```
Bucket size (burst): 300
Refill rate:         5 tokens/second (300/minute)
Scope:               per IP
```

Implement a token bucket client-side. Target ≤5 req/s sustained and the API is reliable.

**Budget allocation.** One shared budget across hub, gaming PC, and laptop. Edges must not call
ArenaNet directly — they request from the hub. Within the hub, split the budget by job class:

| Job | Priority | Notes |
|---|---|---|
| Interactive (user asked a question) | highest | preempts batch work |
| Account sync | medium | gate on `last_modified` |
| Full market sweep | low | ~135 requests, runs to completion |
| Backfill / bulk | lowest | yields to everything |

**Full market sweep math:** ~27,000 tradable items ÷ 200 ids per request ≈ 135 requests ≈ 27 seconds
at 5/s. A full price snapshot every few minutes is comfortable. `commerce/listings` is far heavier
per item — decide whether depth snapshots cover the full market or a watchlist.

---

## 4. Request construction

- **Bulk always.** `?ids=a,b,c` up to **200 ids** per request. Never loop single ids.
- **`?ids=all`** where supported, but not all endpoints allow it — fall back to chunked ids.
- **Paging** via `?page=N&page_size=200`; read `X-Page-Total` and `X-Result-Total` to know when done.
- **Auth via header** `Authorization: Bearer <key>` for a native app (no CORS concern).
- **`/v2/characters/<name>`** returns an aggregated summary — one call instead of a dozen
  sub-endpoint calls. It excludes quests, heropoints, sab, and the `/active` variants; fetch those
  separately only when needed.

---

## 5. Response handling

| Status | Meaning | Action |
|---|---|---|
| 200 | Full success | process |
| **206** | **Partial — some ids invalid** | **process what returned; record the missing ids as explicit gaps** |
| 400 | Bad request | log, do not retry, surface as a bug |
| 403 | Bad key or missing permission | see §6 — may be transient |
| 404 | Endpoint gone, or all ids invalid | do not retry; if all ids invalid, that's data, not an error |
| 429 | Rate limited | back off, resume; should not happen if the bucket is honoured |
| 500 | Server error | retry with backoff |
| 502 | Bad upstream | retry with backoff |
| 503 | **Endpoint disabled** | persistent state, not a blip — do not retry-loop; mark unavailable |
| 504 | Gateway timeout | retry with backoff |

### 206 is the dangerous one

It looks like success. Some ids came back, some didn't. If the missing ones silently become absent
rows, you get items valued at zero and flip recommendations built on holes.

```
requested = set(ids)
returned  = set(r.id for r in response)
missing   = requested - returned
for id in missing:
    record_gap(id, endpoint, timestamp, reason="206_partial")
```

### 503 is not a retry case

`/v2/vendors`, `/v2/gemstore/catalog`, `/v2/events`, `/v2/account/mail`, `/v2/pvp/rewardtracks`,
`/v2/wvw/rewardtracks`, `/v2/adventures`, `/v2/characters/:id/dungeons`,
`/v2/achievements/daily` are disabled — some for years. Keep a known-disabled list, don't call
them, and re-probe rarely (weekly) rather than retrying.

---

## 6. Retry policy

**Transient — retry with exponential backoff and jitter** (suggested: 1s, 2s, 4s, 8s, 16s, max 5
attempts):
- 429, 500, 502, 504
- Network timeouts and connection resets
- **403 with an "invalid key" message** — the wiki explicitly documents that valid keys
  intermittently return invalid, and advises retrying rather than marking the key dead

**Never retry:**
- 400 (malformed request — fix the code)
- 404 (nothing there)
- 503 (disabled — different handling)

### Key health, not key death

```
key_state: healthy | suspect | failed
```

A single 403 moves the key to `suspect` and schedules a retry after a delay. Only after N
consecutive failures across a longer window (say 3 attempts over 15 minutes) does it become
`failed` and surface to you. **Never disable a key on one error.** Verify with `/v2/tokeninfo`
before declaring it dead — that also tells you which permissions it actually carries.

### Startup validation

On startup, call `/v2/tokeninfo` and compare against the permissions each enabled feature requires.
Fail loudly and specifically — "trading post history needs the `tradingpost` scope, this key doesn't
have it" — rather than letting a feature 403 mysteriously later. Permissions cannot be added to an
existing key, so this is a "generate a new key" prompt, not a bug.

---

## 7. Gap recording

**The core rule: a failed fetch produces a recorded gap, not an absent row.**

```
Gap {
  endpoint, ids | query, attempted_at, http_status,
  reason,            // 206_partial | timeout | 5xx | disabled | rate_limited
  attempts, resolved_at | null
}
```

Downstream, this makes three states distinguishable that a naive store collapses into one:
- **observed value** — we looked and saw X
- **known gap** — we looked at time T and got nothing
- **never looked** — no record at all

Valuation must treat gaps as **unknown**, never as zero, and any path crossing a gap inherits
reduced confidence. This is "missing never means zero" made concrete.

---

## 8. Caching and change detection

**Static reference data** (`items`, `recipes`, `skins`, `currencies`, `professions`, `traits`,
`achievements`): changes only on game updates. Poll `/v2/build`; when the build id changes, treat
cached static data as suspect and revalidate. Otherwise cache indefinitely.

This is the fail-closed-on-unknown-build principle from Black Box, and `/v2/build` is a single cheap
request.

**Account data:** use `last_modified` on characters (schema 2019-02-21+) to skip unchanged
characters instead of refetching everything.

**Market data:** never cache — the point is the snapshot. But note `commerce/transactions` is
**server-cached for 5 minutes**; polling faster wastes budget for no new data.

**HTTP caching:** the API supports `Last-Modified` / `If-Modified-Since`. A 304 costs a request but
no parsing and confirms nothing changed. Worth using on static endpoints.

---

## 9. What every stored record carries

```
{ ...payload,
  observed_at,          // when the request completed
  game_build,           // from /v2/build at time of fetch
  schema_version,       // the v= parameter used
  source,               // gw2_api | gw2bltc | gw2efficiency | curated | user_observed
  confidence,           // confirmed | estimated | unknown
  request_id            // ties rows from the same sweep together
}
```

`source` and `confidence` are what let third-party backfill sit alongside your own observations
without the seam disappearing. `request_id` lets you reconstruct exactly which items were in a given
sweep — and therefore which were missing from it.

---

## 10. Suggested module shape

```
gw2api/
  client        — auth, schema pinning, headers, bulk chunking
  ratelimit     — token bucket, priority queue, budget accounting
  retry         — backoff policy, transient classification, key health
  gaps          — gap recording and query
  cache         — static data cache, build-change invalidation
  endpoints/    — thin typed wrappers per endpoint family
```

Everything above `endpoints/` should be unaware of rate limits and retries. Get the bottom four
right once and no caller ever has to think about them.

---

## 12. Practical requirements

These are assumed defaults for an experienced developer. Stated explicitly because they must not be
skipped.

### Secrets

- The API key is **never written into the source code** and never committed to the repository.
- Read it from a config file (e.g. `config.local.json`) or an environment variable.
- Add that config file to `.gitignore` before the first commit.
- Ship a `config.example.json` with a placeholder so the required shape is obvious.
- Never write the key into logs, error messages, or crash dumps — redact it to the last four
  characters if it must appear at all.
- The repository is private, but treat it as if it weren't.

### Logging

- Log every request: endpoint, status code, duration, and how many ids were requested vs returned.
- Log all gaps and retries at a level that stays on in normal operation — these are the records that
  make failures diagnosable later.
- Do not log full response bodies by default; they are large and may contain account data.
- Log to a rotating file, not only to the console, so a failure overnight is still visible in the
  morning.

### Configuration, not constants

Everything below goes in a config file rather than being written into the code, because these will
need changing without a developer present:

- API key location, schema version, base URL
- Rate limit numbers (burst, refill rate)
- Retry policy (attempt count, backoff timings)
- Sweep interval and which endpoints are swept
- Storage location and retention settings

### Documentation for a non-developer

The person operating this is **not a developer**. The build must include:

- A `README` in plain English: what it does, how to set the API key, how to start and stop it, how
  to tell whether it's working
- A summary of every config option in ordinary language, with its default and what changing it does
- A short troubleshooting section covering the common failures: bad key, missing permission, rate
  limiting, network down
- Error messages written for a human: state what failed and what to do about it, not a stack trace

### Operational basics

- Fail safely on startup: if config is missing or malformed, say exactly what's wrong and stop —
  don't run with silent defaults.
- Make it resumable. A sweep interrupted halfway must be able to continue rather than restart.
- Provide a visible health signal — a status line or log entry confirming it's alive and working.
- No unattended destructive operations. Nothing deletes stored data without an explicit instruction.

### Dependencies

- Prefer a small number of well-established libraries over many small ones.
- Pin versions so a future install produces the same behaviour.
- Note the runtime version required (e.g. .NET version) in the README.

---

## 13. Test cases worth writing first

1. 206 response → missing ids recorded as gaps, present ids processed
2. 403 "invalid key" → retried, not marked failed
3. 429 → backs off and resumes without losing the queue
4. Unknown enum value → parsed to `unknown`, raw preserved, no crash
5. Build id change → static cache invalidated
6. 201 ids requested → split into two requests automatically
7. Missing permission at startup → specific, actionable error naming the scope
8. Gap then later success → gap marked resolved, both records retained
