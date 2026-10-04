# Guild Wars 2 data collector

This program collects prices and account data from the Guild Wars 2 API and
saves it to your computer, on a schedule, without ever quietly turning a failed
request into a wrong number.

That last part is the whole point. If it asks for the price of 200 items and
only 198 come back, it does **not** record the other two as zero — it records
that it looked and got nothing, so that later on you can tell the difference
between *"this item is worthless"* and *"we never managed to check"*.

There is nothing to install beyond Python itself, and it uses no third-party
libraries.

---

## Contents

- [What you need](#what-you-need)
- [Setting it up](#setting-it-up)
- [Running it](#running-it)
- [How to tell whether it's working](#how-to-tell-whether-its-working)
- [Where your data goes](#where-your-data-goes)
- [Every setting explained](#every-setting-explained)
- [When something goes wrong](#when-something-goes-wrong)
- [Keeping your API key private](#keeping-your-api-key-private)
- [GW2 Compass reference data](#gw2-compass-reference-data)
- [GW2 Compass market recorder](#gw2-compass-market-recorder)
- [GW2 Compass: what is it worth, what does it cost](#gw2-compass-what-is-it-worth-what-does-it-cost)
- [GW2 Compass: the item screen](#gw2-compass-the-item-screen)
- [GW2 Compass: the window](#gw2-compass-the-window)

---

## What you need

- **Python 3.9 or newer.** Check by running `python3 --version` in a terminal.
  (Built and tested on 3.11.) Nothing else needs installing — no libraries, no
  database, no account with anyone.
- **A Guild Wars 2 API key**, but only if you want your *own* account's data
  (bank, characters, trading post history). Prices, items and recipes are public
  and need no key at all.

Get a key at **https://account.arena.net/applications** → *New Key*. Tick the
permissions you want; `account` and `tradingpost` are the usual pair.

> One important thing about keys: **permissions cannot be added to a key after
> you make it.** If you forget to tick a box you have to create a new key. This
> program checks for that at startup and tells you exactly which box was missed.

---

## Setting it up

Open a terminal in the folder containing this project, then:

**1. Create your settings file**

```
python3 -m gw2api init
```

This creates `config.local.json`, a plain text file holding your settings.

**2. Put your API key in it**

Open `config.local.json` in any text editor. Near the top you will see:

```json
"api_key": "PASTE-YOUR-API-KEY-HERE",
```

Replace `PASTE-YOUR-API-KEY-HERE` with your key, keeping the quote marks:

```json
"api_key": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",
```

Save the file. If you only want public price data, delete that whole line
instead — everything still works, minus account features.

**3. Check everything works**

```
python3 -m gw2api check
```

You should see something like this:

```
Configuration
  config file            /home/you/gw2/config.local.json
  API key                ****EEEE (from the config file)
  features               account_sync
  schema version         2022-03-23T19:00:00.000Z
  sweep every            5 minutes
  items swept            every tradable item

Checks
  [ ok ] configuration file is valid
  [ ok ] reached the Guild Wars 2 API (game build 205780)
  [ ok ] API key works (named "my key", 3 permissions)
  [ ok ] the key has every permission your features need
  [ ok ] 0 unfilled gap(s) in stored data

[ ok ] Everything looks healthy. Start collecting with:  python3 -m gw2api run
```

Note that your key is shown as `****EEEE` — only the last four characters. It is
never printed in full and never written to the log files.

If any line says `[fail]`, jump to
[When something goes wrong](#when-something-goes-wrong). Every failure comes
with a "What to do" line.

---

## Running it

### Collect once

```
python3 -m gw2api sweep
```

Takes about a minute for the whole trading post. It prints what it collected:

```
[ ok ] commerce/prices: finished
       collected 26983 of 27011 using 136 requests in 41.2s
       28 item(s) did not come back and were recorded as gaps
       written to C:\Users\you\GW2Compass\archive\commerce-prices\2026-09-09\e3b355d000a0.jsonl
```

### Collect continuously

```
python3 -m gw2api run
```

It collects, waits five minutes, collects again, and keeps going.

**To stop it: press `Ctrl+C`.** It finishes what it is doing and saves its
place. Nothing is lost or corrupted by stopping it at any moment — if you stop
it halfway through a collection, the next run *continues* from there rather
than starting over.

### Leaving it running in the background

On Linux or macOS:

```
nohup python3 -m gw2api run > /dev/null 2>&1 &
```

To stop it later: `pkill -f "gw2api run"`.

On Windows, use Task Scheduler to run `python -m gw2api run` at logon. Either
way, set `"console": false` under `logging` in your settings file — everything
still goes to the log file.

---

## How to tell whether it's working

Four ways, from quickest to most detailed.

**1. Ask it.**

```
python3 -m gw2api status
```

```
Last run
  last checked in        2026-09-09T19:42:41+00:00
  sweeps completed       12
  requests made          1633
  unfilled gaps          3
  API key                healthy
  game build             205780

  commerce/prices: finished
    collected            26983 of 27011
    missing              28
    requests used        136
    took                 41.2s
    written to           C:\Users\you\GW2Compass\archive\commerce-prices\2026-09-09\e3b355d000a0.jsonl
```

`API key: healthy` and a recent `last checked in` mean it is alive and well.

**2. Watch the log.** `logs\gw2api.log` inside the GW2Compass folder gets a line for every request:

```
2026-09-09 19:42:38  INFO    sweep start endpoint=commerce/prices items=27011 requests_needed=136
2026-09-09 19:42:40  INFO    endpoint=commerce/prices status=200 ids=200/200 seconds=0.281
2026-09-09 19:42:41  INFO    endpoint=commerce/prices status=200 ids=198/200 seconds=0.264
2026-09-09 19:43:19  WARNING gap endpoint=commerce/prices ids=2 reason=206_partial status=206
2026-09-09 19:43:19  INFO    sweep done endpoint=commerce/prices items=27011 collected=26983 missing=28
```

`ids=198/200` means "asked for 200, got 198 back". The `WARNING gap` line
immediately after is the record of the two that did not arrive. Warnings like
that are normal and expected — they are the program doing its job, not a fault.

`INFO heartbeat alive=yes ...` appears between collections. If the newest line
is hours old, it has stopped.

**3. Check what is missing.**

```
python3 -m gw2api gaps
```

Lists everything it looked for and did not get, with the reason. Gaps fill
themselves in automatically when a later collection succeeds.

**4. Read `state\health.json`** inside the GW2Compass folder. The same information as `status`, in a format
another program can read, rewritten after every collection.

---

## Where your data goes

Three folders, all created automatically, all under
`C:\Users\<you>\GW2Compass\` — never next to the settings file,
so the program's output stays out of whatever folder you keep your config in.
(Not under AppData on purpose: the tooling used to build and run Compass
keeps writes under AppData in a private copy of the disk, invisible to you.)

| Folder | What's in it | Safe to delete? |
|---|---|---|
| `archive\` | Everything collected, one file per collection, plus the gap database | It's your data — no |
| `logs\` | What happened, one line per request | Yes, anytime |
| `state\` | Progress and health, so it can resume | Yes, but an interrupted collection then restarts |

Data files are **JSONL** — one record per line, readable by Excel (via import),
Python, or a text editor. Each line carries the observation *and* the story
behind it:

```json
{"id": 24, "buys": {"unit_price": 121}, "sells": {"unit_price": 195},
 "observed_at": "2026-09-09T19:42:41+00:00", "game_build": 205780,
 "schema_version": "2022-03-23T19:00:00.000Z", "source": "gw2_api",
 "confidence": "confirmed", "request_id": "e3b355d000a0..."}
```

The last five fields are what let you trust the number later:

- **`observed_at`** — when this price was true.
- **`game_build`** — which version of the game was live. Prices from before and
  after a patch are not really comparable.
- **`schema_version`** — which version of the API answered.
- **`confidence`** — `confirmed` normally; `estimated` if something about the
  circumstances was uncertain. Never a guess dressed up as a fact.
- **`request_id`** — which collection run this came from, so you can see exactly
  which items were in a given sweep, and which were missing from it.

**Nothing is ever deleted automatically.** Even with a retention limit set, the
`prune` command only *lists* old files unless you both turn on
`storage.allow_delete` and add `--yes`:

```
python3 -m gw2api prune              # just shows what is old
python3 -m gw2api prune --delete --yes
```

---

## Every setting explained

Settings live in `config.local.json`. It is ordinary text — edit it in any
editor, save, and restart the program. Every setting is optional; anything you
leave out uses the default below.

Two rules for editing it: keep the quote marks, and put a comma after every
line except the last one in a group. If you get it wrong the program tells you
which line to look at and why.

<!-- settings-table:start -->

#### Top level

| Setting | Default | What it does |
|---|---|---|
| `api_key` | _empty_ | Your Guild Wars 2 API key. Leave it out and the key is read from the environment variable named by api_key_env instead. |
| `api_key_env` | `GW2_API_KEY` | Name of the environment variable to read the key from when api_key is not set. |
| `api_key_file` | _empty_ | Path to a file containing only the key, if you would rather keep it outside this config file entirely. |
| `features` | `["account_sync"]` | Which features you intend to use. At startup the key is checked against the permissions these need, so a missing permission is reported immediately instead of failing hours later. |

#### `api` — which API and which version of it

| Setting | Default | What it does |
|---|---|---|
| `schema_version` | `2022-03-23T19:00:00.000Z` | The API schema version to pin. Do not lower this below 2022-03-23: older versions silently hide every recipe that uses a currency ingredient. Changing it means newly stored data is not directly comparable with older data. |
| `base_url` | `https://api.guildwars2.com` | The web address of the Guild Wars 2 API. There is no reason to change this unless ArenaNet moves it or you are testing against a stand-in server. |
| `language` | _empty_ | Language for names and descriptions (en, de, fr, es, zh). Leave empty for the API default. |
| `timeout_seconds` | `30` | How long to wait for a single request before treating it as a timeout and retrying. Raise it on a slow connection. |

#### `rate_limit` — how fast to ask

| Setting | Default | What it does |
|---|---|---|
| `burst` | `300` | How many requests can be made back-to-back before throttling begins. 300 is the published limit; lowering it is polite, raising it will get you rate limited. |
| `refill_per_second` | `5` | How many requests per second are allowed once the burst above is used up. 5 is the published limit; going higher will get you rate limited. |
| `max_wait_seconds` | `300` | How long a job will queue for a free request slot before giving up and recording a gap. |
| `reserves` | `{"interactive": 0, "account_sync": 30, "market_sweep": 60, "backfill": 120}` | How many requests each kind of job must leave unspent for more important jobs. Raising a number makes that job yield sooner; interactive should stay at 0 so your own questions never queue. |

#### `retry` — what to do when a request fails

| Setting | Default | What it does |
|---|---|---|
| `max_attempts` | `5` | How many times a failing request is tried before it is recorded as a gap. |
| `first_delay_seconds` | `1` | How long to wait before trying a failed request again. Each further retry waits longer, up to max_delay_seconds. |
| `delay_multiplier` | `2` | How much longer each retry waits than the one before (2 gives 1s, 2s, 4s, 8s...). |
| `max_delay_seconds` | `16` | The longest wait between retries, however many times a request has already failed. |
| `jitter` | `true` | Adds a little randomness to retry timing so several jobs do not all retry at the same instant. Turn it off only when reproducing a problem. |

#### `key_health` — deciding whether your key is broken

| Setting | Default | What it does |
|---|---|---|
| `failures_before_failed` | `3` | How many consecutive failures it takes before the key is considered dead rather than merely flaky. |
| `window_minutes` | `15` | Those failures must also be spread over at least this long. Together these two stop a brief outage from retiring a perfectly good key. |
| `recheck_after_seconds` | `60` | How long to wait before re-testing a key that has started failing. |

#### `cache` — reusing data that has not changed

| Setting | Default | What it does |
|---|---|---|
| `build_poll_seconds` | `60` | How often to ask which game build is live. A new build is what makes stored item and recipe data suspect, so this is checked regularly. |
| `transactions_cache_seconds` | `300` | The trading post history endpoint is cached by ArenaNet for five minutes; asking more often spends requests for identical data. |
| `disabled_reprobe_days` | `7` | How often to re-test endpoints that ArenaNet has switched off. |
| `enabled` | `true` | Whether to reuse item and recipe data between runs. Turning this off makes everything slower and spends far more requests. |

#### `sweep` — what to collect and how often

| Setting | Default | What it does |
|---|---|---|
| `interval_minutes` | `5` | How long to wait between price sweeps when running continuously. |
| `endpoints` | `["commerce/prices"]` | Which endpoints each sweep collects. commerce/listings is much heavier per item - use a watchlist if you add it. |
| `watchlist` | `[]` | Item ids to sweep. Leave empty to sweep every tradable item (about 27,000 items, roughly 135 requests, under a minute). |
| `ids_per_request` | `200` | How many ids go in one request. 200 is the API maximum and there is no reason to lower it. |
| `resume_interrupted` | `true` | If a sweep is interrupted, continue it on the next run instead of starting over. |

#### `storage` — where data goes and how long it stays

| Setting | Default | What it does |
|---|---|---|
| `directory` | `%UserProfile%/GW2Compass/archive` | Folder where collected data is written, as one file per sweep. %UserProfile% is filled in automatically (on Windows it is C:/Users/<you>). Forward slashes are fine in a path. Point this at a drive with room to grow if you sweep the whole market. |
| `gap_database` | `%UserProfile%/GW2Compass/archive/gaps.sqlite` | File recording every hole in the data - what was missing, when, and why. |
| `state_directory` | `%UserProfile%/GW2Compass/state` | Folder holding progress and health files. Deleting these loses the ability to resume an interrupted sweep, nothing more. |
| `nas_directory` | `N:/GW2 Compass/archive/market` | Only while storage.raw_days is empty: where the market recorder moves its raw order books and prices (listings, listings-watch, prices) once a day folder is more than seven days old. Every file is copied and its size and hash checked before the folder on this PC is removed; while this folder cannot be reached nothing is removed. The price series, the gap database and the account files stay on this PC. |
| `published_directory` | `N:/GW2 Compass/published` | Where the market recorder, the gw2.app puller and the refresh job keep a mirror of what a Compass window on another PC needs: the reference data, the newest snapshots, the price series, the position and their health. Only changed files are copied, each one whole. Empty turns publishing off. On a PC that only views (no recorder, puller or refresh job), point this at the same folder and point storage.directory and reference.directory inside it: the window then reads everything from there and writes nothing of the other PC's. |
| `keeper_directory` | _empty_ | Where the market recorder keeps, for ever, every record Compass cannot make again: the positions and the other PCs' tracks, the game's sessions, the drop record, the karma record, his trails, projects and Command Center files, and what he wears and holds, the gem exchange and his trades. Each file is copied when it changed, whole, and checked (its size and sha256) after; nothing there is ever removed or made shorter. Not named, or empty: no keeper - nothing is kept on the NAS, and the recorder, the health window and 'check' say so. DEDICATED-PC's names N:/GW2 Compass/archive. |
| `raw_days` | `14` | How many days of raw order books and prices (listings, listings-watch, prices) the market recorder keeps on this PC. Every hour, between sweeps, each whole day folder more than this many days old is removed - a listings day only once the fold has folded every book in it, a prices day once the price series has. The price series, the index, holdings, account, transactions and exchange stay for ever; nothing moves to the NAS while this is set and nothing on the NAS is touched. What went is written to archive-diet.json in the state folder. Empty keeps every day and moves days older than seven to storage.nas_directory, as before 24 September 2026. |
| `retention_days` | _empty_ | How many days of collected data to keep. Empty means keep everything forever. Nothing is ever deleted automatically - see allow_delete. |
| `allow_delete` | `false` | Must be turned on before the 'prune' command will delete anything. Left off, old data is only ever listed, never removed. |

#### `logging` — what gets written down

| Setting | Default | What it does |
|---|---|---|
| `directory` | `%UserProfile%/GW2Compass/logs` | Folder where log files are written. This is the first place to look when something has gone wrong overnight. |
| `level` | `INFO` | How much detail to log: DEBUG, INFO, WARNING or ERROR. INFO records every request; WARNING records only problems. |
| `console` | `true` | Also print log lines to the screen while running. Turn this off when running in the background; the log file still records everything. |
| `max_file_size_mb` | `5` | How large one log file grows before a fresh one is started. Older files are kept according to keep_files below. |
| `keep_files` | `7` | How many older log files to keep before the oldest is discarded. Seven files of five megabytes covers a normal week. |
| `log_response_bodies` | `false` | Log the full contents of every response. Off by default: the files are enormous and can contain your account data. |

#### `reference` — the curated datasets Compass loads from files and websites

| Setting | Default | What it does |
|---|---|---|
| `directory` | `%UserProfile%/GW2Compass/reference` | Folder holding the local copy of every reference dataset (vendors, Mystic Forge recipes, unlock pools, event schedules) plus the manifest that records which version of each is loaded and when. Replaceable: if it were deleted, a refresh rebuilds it. |
| `tiles_directory` | `%UserProfile%/GW2Compass/reference/tiles` | Folder holding the map tiles fetched from ArenaNet's tile service, and the note of which zoom each floor is really drawn at. Its own setting, not a folder inside reference.directory: a window whose reference.directory points at another PC's data must not write its tiles into that PC's store. Set it somewhere of this PC's own whenever reference.directory is not this PC's own. Replaceable: if it were deleted, the map fetches the tiles again. |
| `local_files_directory` | `N:/GW2 Compass` | Folder holding the files you obtained by hand - the Mystic Crafting database, the wardrobe unlock file and the event schedule. A refresh copies them from here. If the folder is unreachable (the NAS is off), the copies already loaded keep serving and the manifest marks them stale. |
| `cadence_days` | `{}` | How many days between automatic refreshes of each data source, for any source you want to differ from the built-in clock. Leave it out and every source uses its own: the gem store daily, the Pact agents and the Black Lion odds weekly, the wardrobe and the drop-rate research monthly, the ArenaNet datasets when the game build changes. 0 means a source is only refreshed by 'refresh --force'. |
| `auto_adopt` | `{}` | Whether a changed dataset is put into use automatically, for any source you want to differ from the built-in answer. Leave it out and every source adopts itself under its data contract and its golden questions. Set one to false and its new copy is held aside as 'needs review' until you run 'adopt' - which under an automatic refresh means it is never put into use at all. |
| `web_sources` | `["estreya", "wardrobe", "wiki-drop-rates", "wiki-salvage-rates", "wiki-requirements", "wiki-acquisition", "wiki-promotions", "wiki-events", "wiki-spots", "wiki-metas", "wiki-unlocks", "wiki-ranks", "wiki-achievement-parts", "legendaries", "blacklion-odds", "gemstore", "gemstore-catalogue", "wiki-gemstore-history", "peu-research", "map-icons", "maps-without-tiles", "metabattle-rotations", "guildjen-rotations", "aw2-rotations", "snowcrows-rotations"]` | Which datasets to download from websites and the wiki. Leave it out to load every one, including any added later; list them to pin the set, and then a name added to the code will not load until you add it here too. |
| `urls` | `{"estreya": "https://files.estreya.de/blish-hud/event-table/v1/events.json", "wardrobe": "https://immortius.xyz/wardrobe-unlock-analyser/data/content.json", "blacklion-odds": "https://help.guildwars2.com/hc/en-us/articles/26106005230611-Disclosure-of-Odds", "gemstore-catalogue": "https://www.thatshaman.com/tools/gemstore/gemstore.json"}` | Where each downloaded dataset comes from. Change one only if the site moves. Set one to an empty string to stop downloading it; a copy in the hand-obtained files folder is then used instead, if there is one. |
| `wiki_api_url` | `https://wiki.guildwars2.com/api.php` | The Guild Wars 2 wiki's API address, used for drop rates, salvage rates and the gem store listing. There is no reason to change this. |
| `throttle_seconds` | `1` | The minimum gap between two requests to the same website. One second is polite for the wiki; lowering it gains nothing and risks being blocked. |
| `http_timeout_seconds` | `60` | How long to wait for a website to answer one request before giving up on that attempt. Downloads are retried a few times before failing. |
| `user_agent` | `GW2Compass/0.1 (+https://github.com/cjp4eva-png/Claude)` | How this program introduces itself to websites. The wiki asks for a real, identifiable name here rather than a browser's. |
| `arenanet_sources` | `["api-items", "api-recipes", "api-skins", "api-minis", "api-achievements", "api-achievement-categories", "api-achievement-groups", "api-currencies", "api-continents", "api-maps", "api-professions", "api-specializations", "api-traits", "api-skills", "api-masteries", "api-itemstats", "api-materials", "api-legendaryarmory", "api-quests", "api-stories", "api-story-seasons", "api-dailycrafting", "api-mapchests", "api-worldbosses", "api-dungeons", "api-raids", "api-wizardsvault-listings", "api-wizardsvault-objectives", "api-wizardsvault", "api-worlds", "api-outfits", "api-gliders", "api-mailcarriers", "api-finishers", "api-novelties", "api-emotes", "api-jadebots", "api-skiffs", "api-mount-skins", "api-mount-types", "api-colors", "api-titles", "api-pvp-heroes", "api-home-cats", "api-home-nodes", "api-homestead-decorations", "api-homestead-glyphs", "api-legends"]` | Which datasets to load from the Guild Wars 2 API itself (items, recipes, skins, maps and so on). They refresh when the game build changes, not on a calendar. Leave it out to load every one, including any added later; list them to pin the set, and then a dataset added to the code will not load until you add it here too. |
| `refresh_interval_minutes` | `60` | How often the refresh job wakes to ask whether the game has updated and whether any source is overdue. One request an hour answers the first question; the second costs nothing. Lower it and you ask the same question more often for the same answer. |
| `refresh_requests_per_second` | `1.5` | How fast the refresh job may ask the Guild Wars 2 API, in requests a second. Well under the recorder's five, on purpose: whatever the job is loading, the five-minute price sweep must never find the budget empty when it starts. |
| `check_contracts` | `true` | Refuse to adopt a dataset that does not satisfy its data contract, or that no longer answers the golden questions written about it. The contract counts what must be present; the questions ask what it is for, because a count can hold while the answer quietly changes. On by default and meant to stay on - with the refresh running by itself, these two are the only things standing between a bad pull and the plans. Turn it off only to load a deliberately small dataset, as the tests do. |
| `collapse_threshold` | `0.8` | A refreshed dataset whose record counts fall below this fraction of the copy already loaded is rejected as broken instead of adopted. 0.8 means a drop of more than a fifth is treated as a failure, not an update. |

#### `market` — the market recorder: how often to snapshot prices, order books and holdings

| Setting | Default | What it does |
|---|---|---|
| `gw2app_enabled` | `true` | Run the gw2.app puller: its own program, a slow background queue that copies each item's acquisition and use page from gw2.app into reference/gw2app, once, and again after each game update. false: that program pulls nothing and the health window says "switched off in the settings"; it still keeps the refresh job running. No price history comes from gw2.app: an item's prices over time are Compass's own history store and the recorder's series. |
| `gw2app_rate_per_second` | `1.5` | How many requests a second the gw2.app puller may make. The site is one person's project: keep this between 1 and 2. It backs off on its own when the site says so. |
| `prices_interval_minutes` | `5` | How often to snapshot the best buy and sell price of every tradable item (about 27,000 items, 135 requests). Five minutes is comfortable within the rate limit; going below two starts to crowd out the other jobs. |
| `listings_interval_minutes` | `60` | How often to snapshot the full order book (every buy and sell tier) of every tradable item. Heavier per item than prices, and the biggest use of disk. Hourly was chosen so a year fits comfortably on the NAS; check 'python -m compass market status' after a week and adjust. |
| `watchlist_interval_minutes` | `5` | How often to snapshot the full order book for the fast lane: the watchlist plus everything the account currently holds. These go first whenever the rate-limit budget is contested. |
| `book_levels` | `200` | How many price levels of each side of an order book are recorded, best price first (both lanes, the hourly full book and the five-minute one). What lies deeper is kept as a count - how many more levels and how many units - and a screen whose walk reaches that edge says so. Empty (or 0) keeps every level, as before. Measured 2026-09-24 on his own books with tools/measure_book_walk.py: the deepest walk was 265 levels, buying 935 Reclaimed Torch for Astralaria; twice that is 530, past the cap of 200 - so 200. |
| `holdings_interval_minutes` | `10` | How often to read what the account holds - material storage, the bank, the shared slots, every character's bags - and the wallet, in minutes. These move with every hour he plays, and a plan built on a half-hour-old bank offers to buy things he is already carrying. The game's API updates bags and the bank about every five minutes, so reading more often than that spends requests for identical data. Needs a key with the account, inventories, characters and wallet permissions; without one, the watchlist is the manual list only. |
| `account_interval_minutes` | `30` | How often to read what the account has unlocked, trained and finished - story progress, hero points, masteries, achievements and collections, known recipes, the Legendary Armory - in minutes. These move a few times a week, and story and hero points cost two requests per character, so they are read on their own slower cycle rather than with the holdings. |
| `transactions_interval_minutes` | `6` | How often to read your own trading-post activity: completed buys and sells (the API only keeps 90 days of these, so they are recorded from day one), open orders, and the delivery box. The server refreshes these every five minutes, so six means every fetch lands after a refresh and none is wasted; below five changes nothing. Needs the tradingpost permission. |
| `record_transactions` | `true` | Whether to record your own trading-post transactions at all. They are what the cost basis on the item screen is built from; without them it stays empty. |
| `record_holdings` | `true` | Whether to read and snapshot holdings at all. Turn off only if you never want the recorder touching account data. |
| `compress` | `true` | Compress each finished snapshot (gzip). Roughly a tenth of the size; the cost is a moment of CPU when a sweep ends. There is no reason to turn it off. |
| `watchlist_file` | `%UserProfile%/GW2Compass/config/watchlist.json` | The file holding the items you added to the watchlist by hand. Edit it with 'python -m compass watch add' and 'watch remove' rather than directly. |

#### `drops` — where GW2 Black Box's drop archive is

| Setting | Default | What it does |
|---|---|---|
| `archive_path` | `\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db` | GW2 Black Box's drop archive, which Compass reads and never writes. The default is the combined copy Black Box publishes to the NAS, which is a few hours behind; point this at the archive on the computer you play on and the drop feed becomes live. |
| `live_archive_path` | `%LocalAppData%\BlackBoxArchive\archive.db` | GW2 Black Box's live archive on this computer - the file it is writing as you play. Where it exists, the Drops tab shows this computer's own drops from it within a few seconds, and everything other computers recorded from the combined copy above. Read, never written. |
| `backups_directory` | `\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives` | The NAS folder GW2 Black Box backs each computer's archive up into, one folder per computer. The health window reads it to say when each computer last backed its drops up. Read, never written. |

#### `graph` — the conversion graph: what you choose to override

| Setting | Default | What it does |
|---|---|---|
| `currency_values` | `{}` | Manual gold values for wallet currencies, in copper per unit, by currency name (for example {"Karma": 0.02}). Overrides the rate the program derives from the vendors; nothing is pre-filled, so a currency with no derived rate and no entry here stays unknown rather than being guessed. |

#### `window` — the Compass window: which engine opens it, which port the local server uses

| Setting | Default | What it does |
|---|---|---|
| `browser` | _empty_ | Leave empty to open the Compass window through the Windows web engine (the WebView2 runtime, which Windows keeps updated on its own; the Edge browser is not needed). To use an installed browser in app mode instead, put its full path here, for example C:\Program Files\Google\Chrome\Application\chrome.exe. |
| `position_port` | `41327` | Compass's own position port (block 16): the window on the PC you play on sends the game's position there once a second while the game runs, and the recorder listens on it beside Black Box's 41326. The same number on both PCs. |
| `position_send_to` | `255.255.255.255` | Where the window sends the game's position: the home network's broadcast address, as Black Box does, or the recording PC's name or address. |
| `port` | `0` | The port the local server listens on, on this computer only (127.0.0.1). 0 lets Windows pick a free one each time; set a number if you want the address to stay the same. |

#### `drf` — DRF's live feed: the token that lets Compass listen to your drops

| Setting | Default | What it does |
|---|---|---|
| `token` | _empty_ | Your DRF token (drf.rs, the page that shows your own live feed). With it, the recorder and the window on the PC you play on listen to your drops themselves (block 17). Leave it empty and Compass does not listen: the health window says so, and looks again every 30 seconds. Never logged, never printed. |

#### `viewer` — a PC that only views what another PC publishes: the copy it keeps on its own disk

| Setting | Default | What it does |
|---|---|---|
| `local_copy_directory` | `%UserProfile%/GW2Compass/copy` | On a PC that only views what another PC publishes (storage.published_directory and reference.directory point at the mirror): a copy, on this PC's own disk, of exactly what the window reads from the mirror - the reference data, the gw2.app bundles, the newest snapshots, the price series, the health files - and the window reads only the copy. It is refreshed from the NAS once a minute, only where something was published since, and stays about 1.1 GB: a snapshot leaves it when a newer one takes its place. Empty turns it off and the window reads the mirror on the NAS directly, which is much slower. Not used on a PC that records. |

#### `karma` — the karma add-on's files and ArcDPS's creature list on the PC you play on

| Setting | Default | What it does |
|---|---|---|
| `addon_directory` | _empty_ | The folder the karma add-on (arcdps_karma.dll) writes its day files in, on the PC you play on. Leave it empty and the window finds it the way the add-on does: Guild Wars 2\addons\karma under your Documents folder. The window copies each new line to the NAS once a minute, and DEDICATED-PC keeps them in the karma record for the Diminishing returns tab. Read, never written. |
| `arcdps_ini` | _empty_ | ArcDPS's own settings file on the PC you play on, whose creature list decides which fights it saves a log of. Leave it empty for the game's usual place: C:\Program Files\Guild Wars 2\addons\arcdps\arcdps.ini. When the game closes, the window adds to that list every creature you killed that day and ArcDPS does not know yet (see add_new_creatures). |
| `add_new_creatures` | _empty_ | Whether the window adds the creatures you killed that day to ArcDPS's list when the game closes - never while it runs, a backup kept (the newest two), the file read back after the write. Leave it empty: on where you play (a PC that views), off on DEDICATED-PC. false turns it off; true turns it on. |

#### `door` — the phone's door: how many rows one answer carries

| Setting | Default | What it does |
|---|---|---|
| `rows_per_answer` | `500` | How many rows one answer of the phone's door carries at most - a page. Every question takes 'start' and 'rows' to read the rest page by page, and an answer that leaves rows out always says so, for example: 'Rows 1 to 500 of 1,234; ask again with start=501 for the next.' Totals are always worked out over every row, never a page. The default is the most trade rows that fit one answer the phone's assistant takes, measured on your own trades; a smaller number gives shorter answers, a larger one is still cut to fit (and the answer says so). |

<!-- settings-table:end -->

---

## When something goes wrong

Every failure prints what went wrong and what to do about it. The common ones:

### "No configuration file was found"

You have not run `python3 -m gw2api init` yet, or you are running from a
different folder than the one holding `config.local.json`. Either `cd` to that
folder, or point at the file directly:

```
python3 -m gw2api --config /full/path/to/config.local.json check
```

### "is not valid JSON: Expecting ',' delimiter at line 7"

A typo in the settings file — almost always a missing comma at the end of a
line, or a missing quote mark. Go to the line number named. If you get stuck,
delete `config.local.json`, run `init` again and re-enter your key.

### "is not a setting … Did you mean …?"

A setting name is misspelled. The message names the correct spelling.

### "The Guild Wars 2 API refused the API key"

Check the key in `config.local.json` is the whole thing (they are long, with
dashes, and paste badly from some websites), and that it still exists at
https://account.arena.net/applications.

A *single* refusal is not treated as a dead key — ArenaNet's own documentation
says valid keys occasionally report as invalid, so the program retries and
carries on. It only gives up after repeated failures spread over 15 minutes,
and it re-checks the key before saying so.

### "the key is missing permissions"

The message names the feature and the permission, like:

```
trading post history needs the `tradingpost` scope, this key doesn't have it
```

Permissions cannot be added to an existing key. Make a new key at
https://account.arena.net/applications with that box ticked, and paste it into
`config.local.json`. (Or remove that feature from the `features` list if you do
not want it.)

### "The Guild Wars 2 API is rate limiting this computer"

The API allows about 300 requests per minute *per internet connection*. This
program stays under that on its own, so if you see this, something else on your
network is also calling the API — another copy of this program, a browser
extension, or an overlay. Run only one copy.

### "Could not reach the Guild Wars 2 API"

Usually your internet connection. If that is fine, the API itself may be down —
it happens, sometimes for hours. Nothing is lost: the program records the
attempt as a gap and fills it in on a later run.

### It says an endpoint is "disabled"

ArenaNet has switched some parts of the API off, several of them for years.
Those are known and skipped without wasting a request. If one you asked for is
disabled, remove it from `sweep.endpoints`.

### "collected 26983 of 27011"

Not a fault. Some items genuinely do not answer on any given sweep. Those 28 are
recorded as gaps rather than as zeroes, and the next sweep usually gets them.
Run `python3 -m gw2api gaps` to see them.

---

## Keeping your API key private

- The key is **never written into the program's code** and never committed to
  version control. `config.local.json` is excluded from git by name.
- It is **never written to the log files.** Anywhere it might otherwise appear —
  a log line, an error message, a crash report — it is replaced with `****` plus
  its last four characters.
- If you would rather not keep it in a file at all, delete the `api_key` line
  and set an environment variable instead:

  ```
  export GW2_API_KEY="AAAAAAAA-BBBB-..."      # Linux/macOS
  setx GW2_API_KEY "AAAAAAAA-BBBB-..."        # Windows
  ```

  Or point `api_key_file` at a file containing just the key.
- Treat this repository as public even if it is private. If you ever think a key
  has leaked, delete it at https://account.arena.net/applications and make a new
  one — that immediately makes the old one useless.

---

## GW2 Compass reference data

Compass needs a lot of data that the Guild Wars 2 API does not provide: which
vendor sells what and for which currency, Mystic Forge recipes, which skins a
Guaranteed Wardrobe Unlock can hand out, and the meta event timetable. That
data comes from files and websites maintained by other people. Compass keeps
its **own local copy** of each one, refreshes it on a schedule, and keeps a
record (the *manifest*) of which version is loaded and when it was fetched.

Three rules, all enforced by the program rather than by remembering:

- **A failed refresh never removes what is already loaded.** If the NAS is off
  or a website is down, the copy you have keeps working and is marked *stale*.
- **A broken download is rejected, not adopted.** If a refreshed dataset has
  far fewer records than the one already loaded, it is treated as a failure.
- **Some sources are never adopted automatically.** The Mystic Crafting
  database changes prices and recipes; a new version is held back until you
  look at the differences and say yes.

### Where the data comes from

**From the NAS** (`N:\GW2 Compass`, changeable with `reference.local_files_directory`):

| Source | What it holds | Refreshed | Adopted automatically? |
|---|---|---|---|
| `mysticcrafting` — `mysticcrafting-data.db` | 2,212 vendors, their prices in the right currency, purchase caps, 2,117 Mystic Forge recipes | every 30 days | **No** — held for review |

**From websites** (addresses in `reference.urls`; the wiki through its API,
never by scraping pages):

| Source | What it holds | Refreshed | Adopted automatically? |
|---|---|---|---|
| `estreya` | 130 meta events with timings, waypoints and map-chest codes | every 7 days | yes |
| `wardrobe` | 13,138 cosmetic unlocks with how to get them; 7,498 obtainable from a Guaranteed Wardrobe Unlock | every 30 days | yes |
| `wiki-drop-rates` | 1,150 community research pages on what containers and loot bags give — **estimates**, with their sample sizes | every 30 days | yes |
| `wiki-salvage-rates` | 35 pages of salvage research — **estimates** | every 30 days | yes |
| `blacklion-odds` | ArenaNet's official Disclosure of Odds for Black Lion Chests, dye kits and mount licences | checked weekly | **No** — a changed number is shown to you first |
| `gemstore` | the wiki's list of what the gem store sells, with prices and availability, and the day the wiki page was last edited; every version is kept | daily | yes |
| `gemstore-catalogue` | the gem store as the game itself knows it: 2,036 things with their official store pictures and what is in each bundle, and the rotation schedule with its start and end days (thatshaman's gemstore.json, read from the game's data files); every version is kept, because the schedule is the only place a past rotation date survives | weekly, and daily for the week after a game update | yes |
| `wiki-gemstore-history` | every gem store thing's own wiki page: each period it was in the store with its discount and sale, a rename, a bundle's store text, and the wiki's icon file for a thing with no item of its own name. A full read first (about 80 requests), then each day only the pages the wiki has edited since (one request on a quiet day), and a full read again after a game update | daily | yes |
| `gw2efficiency-blacklist` | items the trading post lists that cannot really be traded: 469, of which the game's own flags bind 423 (account bound, soulbound on acquire); the other 46 are what the list alone says | **retired** — its package and repository are gone (both answered "not found" on 2 October 2026); the copy of 10 September stays in `reference\gw2efficiency-blacklist` and is read as it is, never downloaded again | — |
| `metabattle-rotations` | MetaBattle's raid, open world and WvW builds (block 49): its four lists (the two WvW lists both read as WvW; fractals not read - raid builds serve there) and every build page on them, one request a second - the page's own "last updated on ... and is up to date for the ... patch" words, the chat code, the bar, the weapon sets, "Low Intensity" in a title as the low intensity mark, and the rotation: the first way of playing it with an opener and named loops to its "Return to start", else a priority list. Each page is kept on this PC (`rotation-sources\metabattle`), so newer code makes the files again with no request; a read under half the builds, or half the readable rotations, of the copy in use is refused | once, and again at every game update - never on a clock | yes |
| `guildjen-rotations` | GuildJen's raid, open world and WvW builds (block 49): its three lists and every build page on them - the page's "Updated: ..." words, its chat code, its own skill bars, and its rotation's prose read where it names skills by exact name or by slot on the page's bars ("Torch 4", a bare "2", "F1", "Tool Kit 5"); a build whose prose reads no list whole is kept with "no rotation Compass can read". The site marks no low intensity build of its own | once, and again at every game update | yes |
| `aw2-rotations` | aw2.help's builds - low intensity builds, tagged lowcog / lowphys / lowrep (block 49): three requests (its tags list with each build's date, "Balance: ..." words and APM; its categories, group read as raid and solo as open world - the site has no WvW builds; its feed with every page's body), a page only where the feed lacks one; each build's rotation a PRIORITY - its opener and "use these off cooldown, in this order" | once, and again at every game update | yes |
| `peu-research` | Peu Research Center: what the community has measured - the gold an hour of node farms, a node's worth per gather, hero's choice chests, salvage, and what 17 currencies and 12 exchangeables are worth in gold - **estimates**; 33 pages, one every two seconds, read by the refresh job and nothing else; the same figures make the same file, so an unchanged read is never adopted as new | once, and again at every game update, then daily for the 7 days after it - never on a clock | yes |

For `estreya` and `wardrobe`, the copy on the NAS is used the first time if
the download fails, so a fresh install still works offline. After that a
failed download keeps the copy you have and marks it stale — it never
quietly falls back to an older file.

**From your own Blish HUD marker packs** (the route over known ground, block 44):

| Source | What it holds | Refreshed | Adopted automatically? |
|---|---|---|---|
| `blish-packs` | your marker packs (`.taco` / `.zip`) as Compass reads them: every trail with its map, its category and its kind - on foot by default; zipline, launch pad, portal, jumping puzzle, mount race as the category says; in the air when it names the griffon or the skyscale; heart outlines and boundaries are not a route - and every mount marker ("swap to raptor here"). The packs live in `reference\blish-packs` (the install puts your 28 September copy there once); the window on the PC you play on carries Blish's own `markers` and `gw2ei-markers` folders to the NAS whole (`peers\<PC>\markers`, one changed pack a minute), the keeper keeps every version, and this source copies the newest in before it reads. The copy follows your Blish folders (block 45): the window lists the packs they hold beside them on the NAS (`packs-in-blish.json`), and a pack you delete from Blish leaves the NAS, then the copy and the network at the next refresh - only once the read without it is accepted, and a read of exactly the packs your folders list, every one read whole, is never refused by a count floor (block 46). A list of no pack takes nothing out, ever (an emptied Blish folder is far more likely a reinstall of Blish HUD), and a list that loses half or more of the packs at once takes nothing out until it has stood a day (half too since block 47: a Blish reinstall caught half way); the health page's refresh row says which | when a pack's date changes, and at a game update | yes |
| `routes` | one walked network a map, `reference\routes\<map id>.bin`: 2 m points from every ground trail (each serves every ground mount), joined with your own on-foot positions (each step at a walking pace - at most 10 m a second, 2 m up or down - so gliding and falling never count as ground) and the map's waypoints - a waypoint is yours once you have been within 30 m of it; your saved trails are pieces of their own, never joined to anything; the mount markers kept as swap points; a dashed hop of up to 50 m between two pieces of it, for the middle of a way. About 400 maps, 10.4 MB; it reaches the PC you play on through the mirror as every dataset does. A network built from exactly the packs your Blish folders list, every one read whole, is never refused by the floors of its maps and nodes - deleting two big packs together (Lady Elyssa with Lady Elyssa AP) takes it under them; the waypoints' floor and the golden questions still stand, and a network from your walks alone is still refused (block 47) | after the packs, when they or your saved trails change, and at a game update | yes |

**The way** (block 44, section 3). The in-game overlay's needle gets the way to its target worked out over that
network - the cheapest in seconds: along the known ground at your own speed for the mount you ride, a zipline, launch
pad or portal at the foot speed over its length, a teleport (9 s, or 17 s from another map) only when it saves 30
seconds or more and only to a waypoint of yours, and a dashed straight line in the air only where you or the target
stand off the known ground - or, in the middle of a way, a dashed hop of up to 50 m between two pieces of the known
ground where it makes the way shorter in time than the two ends' rule would, every dashed stretch counted double as
the search always counts them (block 45). On a flying mount - the griffon or the skyscale - the way is one dashed air
leg, the straight line from you to the target at that mount's own speed, never the ground (block 45). A map you mark
"every waypoint here is yours" - one click on the row under the map's name in the Command Center's map box - counts all
of its waypoints as yours. The way is worked out again when you move 10 m, the target changes or you change mount; a
map with no network gets no way, and the overlay draws its straight line.

Your speeds (block 45) are measured from your own positions as you ride: for each mount, the metres over every steady
stretch - five moving seconds or more in a row - by their seconds. The PC where the game runs measures them when it
first works out a way and again every hour, and keeps them in `state\routes\speeds.json`, so a mount you ride for the
first time gets its own speed within the hour; a ground mount with no rows of yours yet goes at your own foot speed,
and a flying mount with none at the other flyer's measured speed - the griffon at the skyscale's, the skyscale at the
griffon's - until your own rows measure it (block 46). Until the first measure, Compass's own numbers stand: on foot
6.77 m/s, skyscale 15.64, skimmer 20.93, roller beetle 30.54, warclaw 16.38, the griffon the skyscale's 15.64, every
other mount the foot speed. The health page shows the table under the row of the window that measures them - "griffon:
the skyscale's 15.64 m/s until your own rows measure it" - and DEDICATED-PC's page under that PC's row.

The overlay feed carries the way in its ground part, in the shape the add-on reads (block 44 and overlay 5, word for
word): `"way": {"to": <the target's name>, "seconds": <whole seconds>, "metres": <whole metres>, "legs": [{"kind":
<foot | mount | zipline | launch | portal | teleport | air>, "mount": <only for kind mount>, "waypoint": "<name>
[&code]" and "waypoint_at": [x, z, y] <only for kind teleport; no points>, "metres", "seconds", "points": [[x, z, y],
...] <every 2 m on the leg's own heights; an air leg its two ends>, "swap": <a mount, only where a swap marker stands at
the leg's start>}, ...], "near": [<leg>, <point>]}` - the legs in travel order, their points cut to those within 300 m
of you. "near" is written as a list of two whole numbers, [leg, point] (block 45): the first leg that starts within
300 m of you (a teleport starts at your feet) and the index of its first near point among the points sent; null when
no leg starts within 300 m of you. Standing on the target, "legs" is empty; a target whose map has no network,
`"way": null`.

On the PC where the game runs, the Command Center's map box says the same way under the name of the map you stand on
(never under another map the box is showing), in the overlay's own words leg by leg ("the way: 85 m, about 13 s -
43 m in the air, then 42 m on foot"), two legs of one kind in a row said as one and a swap marker named ("... then
171 m on foot, then swap to Griffon, then 1115 m on foot" - block 45), a piece under 10 m between two pieces of
one kind folded into them ("... then 584 m on foot, then 12 m in the air, then 463 m on foot" - block 46; in the
words only: the overlay still draws every hop) - but a teleport, a swap, a portal, a zipline or a launch pad piece is
never folded and nothing folds across one ("100 m on foot, then through a portal, then 50 m on foot" - block 47), and
it moves with you. RULE 7 - when the way's whole metres are 0 (every piece a teleport, or nothing to walk), the line
opens "the way: about <s> s - " without the metres; otherwise "the way: <m> m, about <s> s - " as today ("the way:
about 17 s - teleport to Harvest Den Waypoint" from another map - block 48). Standing on the target (within 3 m) it says
"you are there" and the
feed's way has no leg, so the overlay draws nothing; where the target's map has no network it names that map - "no
routes known for Victory or Death yet" - and after a target off every known path it adds "the target lies off every
known path: the last stretch is through the air". The box has room for every line it holds - the
map's name, the way on two lines, "every waypoint here is yours", your position, the timed row, the pin and the trails
(block 45) - so nothing scrolls and nothing is cut; the column grew for the box, the gauges keep their height, and a
map with more timed rows grows the box for them. The health page's refresh job row names both datasets with their
counts - "marker packs: 18 packs, 14,559 trails, 6,741 mount markers, read 3 Oct 03:13" and "routes: 406 maps, 10 MB,
rebuilt 3 Oct 18:48" (10.4 MB with the hops; from 10 MB on the row says whole megabytes). After a read that took packs
out of Compass's copy, the packs line names them after its counts - "marker packs: 16 packs, 7,985 trails, 2,006 mount
markers, read 3 Oct 21:53; taken out at the last read: LadyElyssa, LadyElyssaAP" (the archives' names without .taco;
nothing when the last read took none out - block 48). While a network built after the one in use is refused, the
routes line says so and why, in the refresh log's words - "routes: the network built at 3 Oct 22:00 was refused: below
the contract's floor: nodes 882,520 of 1,000,000; the network in use stays (406 maps, built 3 Oct 21:58)" - until a
build is accepted (block 48).

The local copies go under `C:\Users\<you>\GW2Compass\reference\`.

### Game data from the API itself

Items, recipes, skins, achievements, maps and waypoints, professions, traits,
skills, story chapters, the Wizard's Vault and more — 25 datasets in all —
are loaded straight from the Guild Wars 2 API into the same reference folder.
No API key is needed for any of them.

- **The first load takes up to ten minutes** (about 600 requests, mostly
  the 74,000 items, asked for one at a time because the rate limit is shared
  with everything else on your connection) and needs internet access.
- **After that they refresh only when the game updates.** Each refresh asks
  the API for the current game build; if it matches the build the data came
  from, nothing is downloaded.
- **An interrupted load resumes.** Progress is saved every 200 items, so if
  the connection drops or you press Ctrl+C, the next `refresh` carries on
  from where it stopped rather than starting over.
- **Holes are recorded, not hidden.** If the API leaves out a few ids, they
  are listed in the file's header and in the gap database, and `status`
  shows a `missing` count. If it leaves out more than 5% the file is
  rejected and the previous copy stays.

Sources are named `api-items`, `api-recipes` and so on. Three shortcuts:

```
python -m compass refresh api          only the API datasets
python -m compass refresh web          only the websites and the wiki
python -m compass refresh curated      only the hand-obtained files
```

To skip a dataset, remove it from `reference.arenanet_sources` in the
settings file.

### Commands

**Create the settings file** (once):

```
python -m compass init
```

This writes `config.local.json` into `C:\Users\<you>\GW2Compass\config\`.
The API key is not needed for reference data, so the file is created without
one. When account features are added, you will put the key in that same file.

**Load or refresh everything that is due:**

```
python -m compass refresh
```

```
[ ok ] mysticcrafting: adopted - loaded
       version file dated 2026-09-10
       Vendor 2,212, VendorSellsItem 64,679, VendorSellsItemCost 82,430, Recipe 9,514, Ingredient 32,795, Item 73,922, ...
[ ok ] estreya: adopted - loaded
       version 3.3.0
       categories 44, events 130, with_waypoint 103, with_api_code 53
[ ok ] wardrobe: adopted - loaded
       version file dated 2026-09-10
       categories 16, records 13,138, gwu 7,498, vendors 887, cost_types 153

[ ok ] api-items: adopted - loaded
       version build 205780
       records 74,112, missing 0, invalid 0
...

[ ok ] Reference data is up to date.
```

Add `--force` to refresh even the sources that are not yet due, or name one
source to refresh only that: `python -m compass refresh estreya --force`.

**See what is loaded:**

```
python -m compass status
```

Each source shows its status, version, when it was loaded, when it was last
checked, and its record counts. The last line sums it up: either
`All 3 reference sources are loaded and current` or how many need attention.

**When an update is held for review:**

```
python -m compass review mysticcrafting     shows the old and new versions and what changed
python -m compass adopt mysticcrafting      puts the new copy into use
python -m compass reject mysticcrafting     discards it; the current copy stays
```

**Check the data against its contracts and the golden questions:**

```
python -m compass check
```

Every dataset is measured against what it must contain, and every golden
question is asked of the data actually in use. It ends with
`20 contract(s), 32 of 32 question(s) answered as written down.`
The copies in use are judged as the refresh judged them (block 48): your marker
packs read as exactly the packs your Blish folders list, every one read whole,
and the network built from them, pass the count floors the refresh set aside for
them, and their lines say so - "blish-packs: contract satisfied (4 checked; the
count floors set aside: the copy is exactly the packs his Blish folders list,
every one read whole)" and "routes: contract satisfied (3 checked; the count
floors set aside: built from exactly the packs his Blish folders list)"; every
other check stands (each count still required to be there, the routes' waypoints'
floor, the golden questions). `status` prints the same contract lines. A copy made
by older code than its source's (its builder moved on) is not failed for a count
its contract asks for since then: "contract not checked: this copy was made by older
code, before it counted accessibuilds - the refresh job makes it again at its next
pass" (block 49), and the rotations' golden question judges a pick list made before
block 49 by its own order.

**Your projects, one project's plan, and what to do next, as text:**

```
python -m compass projects list
python -m compass projects plan Conflux
python -m compass projects do-next
```

`do-next` prints the Command Center's Do next panel. The pre-commit hook prints
it beside the three plans, so a commit that changes one screen shows the other
before it can land.

**The health window's page, as text:**

```
python -m compass health
```

**The Compass Recorder** (block 23) - on the PC that records, `health` opens the
Compass Recorder: one program that keeps the market recorder, the gw2.app puller
and the refresh job running (it starts one that is not running, at once and every
30 seconds, and replaces one that has frozen) and shows their health. Double-click
`Compass Recorder.pyw` to start it. Closing its window hides it and the recording
goes on; double-clicking it again brings the same window back. "Stop recording" and
"Start recording" are in the menu at the top right of its page. Its one logon task,
"GW2 Compass Recorder", replaces the three tasks the jobs had:

```
python -m compass recorder-task --install
python -m compass recorder-task --remove
```

`--install` registers "GW2 Compass Recorder" and then removes "GW2 Compass Market
Recorder", "GW2 Compass gw2app Puller" and "GW2 Compass Health Window"; `--remove`
removes "GW2 Compass Recorder" only. "GW2 Compass Window" is never touched.

**The maps of the drop record's old lines** (block 26) - a drop that fell in a gap
between two readings of the same map was written "map not on record"; the listeners
place such a drop now, and this fills the old lines of this PC's record by the same
rule, from the tracks this PC keeps. It writes the record anew under its lock, beside
a copy of it as it was (the two newest copies kept), and prints the counts: lines,
without a map, filled, and why each of the rest stayed not known. `--dry-run` counts
and writes nothing. It reads and writes nothing outside the store its settings name.

```
python -m compass drops-fill-maps --dry-run
python -m compass drops-fill-maps
```

**The runs before the karma add-on, once** (block DR1, section 3) - before 27 September
17:41 his kills are known only from ArcDPS's saved fight logs, which hold only the
creatures on his ArcDPS list. This reads every saved log (.zevtc) under a folder and
writes its kills into the karma record on DEDICATED-PC - one line per log (its name
and size, the character that recorded it, its kills and every creature's name in it)
and one per kill - once: a log already in the record is skipped by its name and size,
and one that cannot be read is named. It prints how many logs it found, read, skipped
and could not read, and the kills by character. The Diminishing returns tab reads them
as the runs before the add-on. It refuses on a PC that only views.

```
python -m compass karma import-arcdps "C:\Users\Alvar\Claude\tools\kr\cache\logs"
```

**The price history store** (history 1) - every price row Compass cannot record
again, kept per item: GW2EI's eight weeks (28 July to 23 September 2026, by the day,
the hour, the minute and every reading) and DataWars2's daily rows back to 12 October
2012. One file per item and kind (`daily`, `hourly`, `minute`, `raw`), each line one
moment from one source with every field the source gave, and a manifest that says what
each file holds. The tools write only into the folder `--into` names, and a second copy
into `--nas` when it is given: every file is checked there by size and sha256 and never
removed or replaced by a file holding less - fewer lines, without a source's lines the
NAS copy holds, or fewer lines of any one source than the NAS copy (such a file waits as
"not there yet" until the other tool's line puts those lines back). The import and the
pull end, after their done line, with the lines `status` prints for a file set aside and
the line to run. `status` prints the store on one page: the
items per kind and source, the earliest and latest day, its size, what is missing, and
Glob of Ectoplasm's daily lines as the charts will read them (`compass.history.read`,
both sources side by side on the days both hold). `python -m compass check` holds the
store to its contract and asks it one question: Ectoplasm's first day in 2012 and its
day of 23 September 2026 from both sources.

```
python -m compass history status --into "C:\Users\Alvar\GW2Compass\state\market\history"
```

The Item tab's chart, the phone's averages and the CLI item screen read it through one
reading of an item's price over time (`compass/history/over_time.py`): the recorder's
own series wherever it reaches, this store before it. The market recorder publishes the
store's daily part and its item list to the NAS mirror (`state/market/history`, looked
at once an hour, on a lane of its own; never pruned), so the chart on a PC that only
views reaches back to 2012 too: it reads the one item's daily file from the mirror when
the chart asks for it, and never copies the whole - the daily part is 27,997 files and
4.84 GB of the store's 6.28 GB, measured on 2 October 2026. The hourly, minute and raw
figures stay on DEDICATED-PC; on a PC that only views, a range they would answer says
"this PC holds the daily history only".

`import-gw2ei` reads GW2EI's four price tables (PriceHistoryDaily, PriceHistoryHourly,
PriceHistoryMinute and PriceHistory) item by item through their index. The database is
opened read only and nothing is ever written beside it; so it refuses while a GW2EI
program runs or a `market.db-wal` file lies beside the database. It prints a line every
500 items and ends each table with its time and size; a stopped run continues where it
was, and an item already there is skipped. Its log is `logs\import-gw2ei.log` in the store.
Every file is on the disk before it takes its name. Should one still be damaged - a power
cut, a failing disk - the tool that meets it sets it aside beside itself
(`<name>.damaged-<time>`, every byte kept), says so on the screen and in the log, reads
the item again and goes on. When the file also held the other tool's lines, the sentence
says which line to run again to put them back, and `status` says it too until the item
is whole ("1 file set aside or unreadable: daily/2394 (GW2EI's lines): run the GW2EI
import line again to put them back.").

```
python -m compass history import-gw2ei --db "C:\Users\Alvar\AppData\Local\GW2EI\market.db" --into "C:\Users\Alvar\GW2Compass\state\market\history" --nas "N:\GW2 Compass\archive\history"
```

`pull-datawars2` loads DataWars2's daily history (from 12 October 2012) once - never
again on a clock. `--all` takes every item of the newest prices snapshot the recorder
wrote, so no site is asked for the list; `--items` names a few. It asks for two items at
a time, waits at least a second after every answer, and says who it is. An error or a
timeout is asked again after 5, 30 and 120 seconds, and five in a row stop it with a
plain line. An item that came back with no rows is asked once more, alone, when a run
reaches the end of its list, and one still empty then is named in the log ("DataWars2
had nothing for item 12345 (asked twice)."). Ctrl+C stops it; the same line continues
at the next item. It prints a line
every 100 items with the hours left, and its log `logs\pull-datawars2.log` has a line for
every item and every answer.

```
python -m compass history pull-datawars2 --all --into "C:\Users\Alvar\GW2Compass\state\market\history" --nas "N:\GW2 Compass\archive\history"
```

**The rotations read once per game build** (rotation 1) - which Snow Crows benchmark
build each character's active bar matches (or the sentence that says none does), which
builds the refresh job read, when and at which game build, and how many requests it made.
The refresh job reads them itself, inside its hourly pass, only when the game build
changes or a build that matters has no file yet; this prints what it read and asks
nothing. Each step's key slot comes from the page's bar: by the skill's number, by a
bar skill's flip, or - when both miss - by the skill's name (a page may write Sword of
Justice 9168 in its bar and 55027 in its opener - block 48); when how a build file is
made changes, every file is made again from the sources kept on this PC at the next
pass, with no request. Since block 49 every build carries its page's own words - Snow
Crows' "Updated <date>, <section> - <month year> Balance" read from the pages kept here -
and Snow Crows' AccessiBuilds (its low intensity builds: one list, and its page's own
load-more call when the list says it has more rows) are read beside the benchmark
builds, each a priority of its opener and its steps; three other sites are sources of
their own (`metabattle-rotations`, `guildjen-rotations`, `aw2-rotations`). A character's
pick list offers every build of its profession from the four sites: the low intensity
builds first, then the specialisations alphabetically (the core profession's last),
within each Snow Crows, MetaBattle, GuildJen, aw2.help - the builds its bar matches
first within their own; the WvW builds in a list of their own; each entry "<name> ·
<site> · <the site's updated words> · <n> apm" (the apm where the site states it), and
" · no rotation Compass can read" after a build with none. When another site's copy
changes, the next pass makes the lists again, asking nothing it has read.

The overlay feed carries them in THE FEED SHAPE (block 49, section 4; the add-on's overlay 10
reads it word for word): `"rotation": {"choices": [{"slug", "name", "site": "<Snow Crows |
aw2.help | GuildJen | MetaBattle>", "mode": "<raid | open world | wvw>", "specialisation",
"low_intensity": true | false, "updated": "<the site's words>", "apm": <n or null>, "ready":
true | false, "says": "<why not ready>", "words": "<the entry's words>"}, ...], "choices_wvw":
[<the WvW builds, the same shape>], "kind": "loop" | "priority", ...}` - for a pick of kind
"priority", `"opener"` (its steps, walked as a precast before combat), `"priority"` (its
skills in order, in the loop steps' shape) and `"words": "use these off cooldown, in this
order"`; for "loop", `"precast"` and `"loop"` as before. The way's ground part is untouched.
The health page's refresh row counts them by site - "rotations: Snow Crows 208 builds (196
read), aw2.help 73 (61 read), GuildJen 276 (150 read), MetaBattle 333 (280 read); read with
the reference data at a game update; last read 4 October, build 208039" (a site not read on
this PC yet: "GuildJen not read yet"); the window lists the builds nowhere - `rotations status
--lists` prints every character's pick list in the add-on's groups ("low intensity", then
one heading a specialisation, then "WvW"), each entry's words.

```
python -m compass rotations status
```

**What the other PC changed, folded in** - the market recorder does this once a
minute on its own; this runs the same pass by hand and prints what it merged. A
window on another PC never writes your files: it writes down what you changed
there and publishes that, and this PC folds it in. It refuses on a PC that only
views.

```
python -m compass merge
```

**One pass of the mirror's publisher, by hand** - every part of what a window on
another PC reads, brought up to date. The recorder, the puller and the refresh job
publish their own parts as they work; this is for a test, or after a long stop.

```
python -m compass publish
```

**The live map, in its own window** — the map you are on, where you are on it,
the fixed places out of the game's own map data, and the timed things that
start here. The picture is ArenaNet's own tiles at the zoom where the zone is
drawn, kept on this PC after the first view; the same map is in the Command
Center's right column. It remembers its size and placement, so it can live on
another monitor:

```
python -m compass map
```

**The refresh job** — the background job that watches for a new game build and
refreshes the reference data when one lands. It runs on this PC as the
scheduled task *Refresh Job (no window).pyw*; these are the same commands that
task uses:

```
python -m compass refresh-job status
python -m compass refresh-job start
python -m compass refresh-job run
```

`status` says whether it is running and when it last looked; `start` puts it
up if it is not; `run` is the job itself, in the foreground, which is what the
task calls.

### How to tell whether it's working

- `python -m compass status` says `[ ok ]` beside every source.
- `C:\Users\<you>\GW2Compass\reference\manifest.json` lists every
  source with `"status": "current"`.
- `C:\Users\<you>\GW2Compass\logs\compass.log` has a
  `refresh adopted` or `refresh unchanged` line for each source, with the time.

### When a refresh goes wrong

**"could not fetch: the folder for hand-loaded files … is not reachable"** —
the NAS drive is not connected, or `reference.local_files_directory` points at
the wrong place. The copies already loaded stay in use; `status` shows them as
*stale* until a refresh succeeds.

**"no file matching … in N:\GW2 Compass"** — the file has been renamed or
moved. Put it back, or update the setting.

**"rejected as invalid: record count collapsed"** — the new file has far fewer
records than the one already loaded. It was not adopted. Check the file on the
NAS; if the smaller count is genuinely right, delete the old copy from the
reference folder and refresh again.

**"needs review"** — not a fault. A source that is not adopted automatically
has a new version waiting. Run `review`, then `adopt` or `reject`.

**"'x' is not a data source"** — a spelling mistake in a command or in the
`reference` section of the settings file. The message lists the real names.

**"could not determine the current game build"** — the Guild Wars 2 API could
not be reached. Check the internet connection; the API itself is occasionally
down for a while. Everything already loaded stays in use.

**"chunk 12 of 371 failed … the next run resumes from there"** — the
connection dropped part-way through a large download. Run `refresh` again;
it continues from chunk 12.

**"could not download … gave up after 5 attempts"** — a website did not
answer. Check the internet connection, then try again later; sites go down
for a while. The copy you have stays in use.

**"the site reports it is unavailable (HTTP 503)"** — the website is
deliberately turned off for maintenance. Nothing to do but wait.

**"blacklion-odds: needs review"** — ArenaNet's odds page changed. Run
`python -m compass review blacklion-odds` to see exactly which words changed,
then `adopt` or `reject`. This is the one page whose silent change would
quietly corrupt every chest valuation, so it is never adopted on its own.

---

## GW2 Compass market recorder

The trading post API only ever answers "what is the market *right now*".
There is no history endpoint. Every price chart anyone has ever shown you was
built by polling and storing, and a day you did not record is gone for good.
The market recorder is that polling, running continuously.

It records five things, on two speeds, sharing one rate-limit budget:

| What | Scope | How often | Goes first? |
|---|---|---|---|
| Order-book depth (every buy and sell tier) | the **fast lane**: your watchlist plus everything the account holds | every 5 minutes | **yes** |
| Best buy and sell price | every tradable item (~27,000) | every 5 minutes | |
| Order-book depth | every tradable item | hourly | |
| What the account holds (materials, bank, shared slots, every character's bags) | the account | every 30 minutes | yes |
| Your own trading-post activity: completed buys and sells, open orders, the delivery box | the account | every 6 minutes | yes |

Your own transactions matter more than they look: the API only keeps **90
days** of them, so a purchase older than that is gone for good - and with it
the cost basis of whatever is still in the bank. Only *new* completed trades
are written (each carries the API's transaction id, so nothing is ever
counted twice, on this PC or when snapshots from several PCs are merged);
open orders and the delivery box are snapshotted whenever they change. A
quiet ten minutes writes no file at all. Needs a key with the `tradingpost`
permission; without it the job says so and everything else still records.

After every prices sweep the snapshot is also folded into a small **price
series** under `state\market\series\` - one line per five minutes holding
only the items whose price or depth changed - so the item screen can show a
day's history without reading 288 archive files. It is derived data: delete
it and the recorder rebuilds it from the archive.

Depth is recorded for the whole market on purpose: it cannot be backfilled,
and disk is cheaper than discovering in a year that an item you never thought
to watch has no history. Snapshots are compressed. Everything lands under
`C:\Users\<you>\GW2Compass\archive\market\`, one file per sweep, in a folder
per day.

### Running it

Double-click **`Start Market Recorder.cmd`** in the project folder, or run:

```
python -m compass market run
```

Leave the window open. Press Ctrl+C (or close the window) to stop; a sweep
that was half done continues from where it stopped the next time.

For the logon task use **`Market Recorder (no window).pyw`** instead: Windows
runs it with `pythonw.exe`, so nothing opens on the desktop, at logon or at a
remote login. If a copy is already running, the second one exits at once with
one line in the log ("market recorder not started: another copy is already
running").

To start it by hand without a window, and without tying it to the window you
typed in:

```
python -m compass market start
```

That launches the windowless launcher detached, in its own process group and
out of the calling program's job object. It matters: on 2026-09-10 the
recorder had been started from inside another program, and when that program
updated itself the recorder was closed with it. Started this way, or by the
scheduled task, it belongs to nobody.

The recorder does ArenaNet fetches and folds the price series. Nothing else
runs in it - no currency pricing, no gw2.app.

To run a single pass and exit:

```
python -m compass market run --once
```

The recorder needs the API key for the holdings part (the `account`,
`inventories` and `characters` permissions). Without it, everything else
still records and the fast lane is just your manual watchlist.

### The watchlist

Everything the account holds is in the fast lane automatically. To add items
you do not hold yet:

```
python -m compass watch add "Glob of Ectoplasm"
python -m compass watch add 19721 --note "watching for a dip"
python -m compass watch remove "Glob of Ectoplasm"
python -m compass watch list
```

Names must match exactly (capitalisation does not matter) and need the item
data to be loaded (`python -m compass refresh api-items`). Additions take
effect from the next cycle. Project-driven additions come later.

### How to tell whether it's working

```
python -m compass market status
```

Shows, for each of the four jobs, what the last run recorded, how long it
took, when the next one is due, and two warnings that must never be silent:
**OVERRAN its interval** (a sweep took longer than the gap between sweeps,
so snapshots are further apart than planned) and **rate limited** (the API
pushed back - usually something else on the network is also calling it).

It also shows disk use per kind of snapshot, per day, and what a year would
cost at that rate. **Check it after the first week** and adjust the intervals
in the settings file if the estimates were off.

### When something goes wrong

**"holdings: the API key cannot read holdings"** — the key lacks the
`inventories` or `characters` permission. Everything else records; the fast
lane is the manual list only. Make a new key with those boxes ticked.

**"OVERRAN its interval"** — normal once in a while (the API was slow). If it
is every time, the interval is too short for your connection: raise
`market.prices_interval_minutes` or `market.listings_interval_minutes`.

**"rate limited N time(s)"** — the API's limit is shared by everything on your
connection. Run only one recorder, and check for other tools polling the
API (overlays, browser extensions, a second copy of this program).

**A sweep says "interrupted"** — the recorder was stopped mid-sweep. It
continues automatically on the next run; nothing is lost.

---

## GW2 Compass: what is it worth, what does it cost

Two questions, answered from the data already on this PC (no network):

```
python -m compass value "Glob of Ectoplasm" --qty 250
python -m compass cost  "Deldrimor Steel Ingot"
```

**`value`** is what a stack is worth *if you sold it right now*: it walks
down the buy orders in the latest recorded order book, takes the 15%
trading-post fee off every unit, and sends whatever the buy orders cannot
absorb to a vendor. That is the honest number - for a large stack it can be
far below "best buy price times quantity", and the output says exactly
where the buy orders ran out. It also shows what *listing* at the current
lowest sell price would net, clearly marked as not guaranteed and slower.

**`cost`** is the cheapest known way to obtain something: buying up the sell
listings versus crafting it, recursively through the recipe tree, with the
active crafting time. Every ingredient shows how it would be obtained, and
the more expensive routes are listed underneath as "instead".

Both print the age of the market data they used. Both mark anything that is
not fully known: an item the last sweep failed to fetch is **unknown**, not
zero; a recipe that needs a currency (karma, research notes) is **unknown**
until currency valuation is built; a route marked unknown is never presented
as the recommendation.

### It knows your account

The recorder's holdings job also records your characters' crafting levels,
the recipes unlocked on the account, your wallet, and which daily-limited
crafts are done today. `cost` uses all of it:

- **What you already have comes first, priced both ways.** "Need 250, have
  96 (materials 90, bank 6), the other 154 cost X" - and the 96 you use up
  are shown at what they would fetch if sold instead. The recommendation
  ranks on that true cost (gold plus materials used up), so craft-versus-buy
  agrees with `value`. One ledger for the whole plan, so the same stack is
  never set against two needs.
- **Missing never means zero here either.** If the recorder could not read
  an area (wallet, unlocked recipes, today's dailies, the bank, one
  character's bags), the answer says so - "wallet not recorded since 09:51,
  cannot say" - and the areas that *were* read still answer: "you have 96
  (materials 90, bank 6); character bags not recorded since 09:51".
- **Every crafting step names who can do it** - a character with the
  discipline active first; otherwise one who has it inactive, with "swap it
  in at a crafting station"; otherwise who is closest and how far off: "no
  character has Weaponsmith 400; closest is Babyrasta (Weaponsmith 300, 100
  short)".
- **A recipe that must be learned** is checked against your unlocks.
- **Currency ingredients** (research notes, karma) are covered from your
  wallet where they can be; a shortfall says how many you have.
- **Daily-limited crafts** say how many days the plan needs and which item
  sets that - "at least 4 day(s), set by Lump of Mithrillium" - counting one
  craft of each such item per day, plus a day if today's is already done.

A blocked step (nobody can craft it, recipe not unlocked) is never the
recommendation while an unblocked route exists; it is shown underneath,
marked `[BLOCKED]`, with the remedy. `python -m compass account` shows the
recorded account state in one screen.

### Vendors and the Mystic Forge

Two more ways to obtain things, both from the Mystic Crafting database on
the NAS (`python -m compass refresh mysticcrafting` loads it):

- **Buying from a vendor**, in whatever the vendor charges: gold, karma,
  laurels, map currencies, or other items. Gold is priced as gold; another
  currency is covered from your wallet when you have enough ("paid from your
  wallet (1,048,502 Karma there)") and otherwise says how short you are; an
  item price is costed like any other ingredient. Purchase caps become days
  ("daily cap 5: 3 day(s)") or a block ("only 2 purchases per account").
  Every vendor step says **where**: the vendor, the map, and the nearest
  waypoint's chat code, plus a closer point of interest when there is one.
  The same offer at many vendors is shown once, with a count.
- **The Mystic Forge**, from the same database. A recipe the database marks
  "(random)" carries its **whole outcome distribution** - success and every
  failure result - read from the wiki's research page already in the
  reference store (with the number of recorded attempts behind it), and the
  materials that failed attempts hand back are valued and **netted off** the
  true cost. Outcomes the page cannot pin to an item (a random lodestone) are
  listed as not priced, never guessed. Marked **estimated**.
- **Every vendor step says where**, looked up within the vendor's own map
  only. A vendor whose area is not in the map data says "map not on record"
  rather than pointing at a waypoint from somewhere else.
- **Mastery requirements are checked.** The recorder now snapshots your
  masteries; a vendor offer that needs one says "(you have it)" or is
  blocked with "not trained on this account". Requirements the program
  cannot interpret stay visible as "(not checked)"; festival-only offers are
  blocked because the festival cannot be verified.
- **Fastest route.** The cheapest route is on top, ranked on true cost. When
  a different route is quicker it appears directly beneath: "Fastest: buy on
  the trading post, under a minute, about 4g more".

These routes are **curated** - assembled from the wiki by the addon's
author, not published by ArenaNet - and the output says so. A route through
one is never labelled confirmed.

### Containers: what a bag or chest is worth opened

`value` on a container now compares selling it unopened with **opening
it**, and the higher figure wins:

    python -m compass value "Heavy Moldy Bag" --qty 100
    [ -- ] Realisable now: 2g 00s 07c  (2s 00c each)  (opened)  [estimated]
           Open them: contents worth about 2g 00s 07c against 1g 73s 55c sold unopened.
           contents per opening (GW2 Wiki: Heavy Moldy Bag/Drop rate (15,829 recorded openings)):
                       3c  Silk Scrap  - about 0.363 per opening; sold on the trading post
                       ...

- **Where the numbers come from.** The wiki's drop-rate research pages
  (1,150 of them, already in the reference store) give what each container
  gave across recorded openings; the program divides by the number of
  openings and shows that number, because 30 recorded openings and 30,000
  are not the same claim. Where a page records level-80 openings
  separately, only those are used. Everything from the wiki is **estimated**.
- **The Black Lion Chest uses ArenaNet's own odds** (the Disclosure of Odds
  page, **confirmed**), in a curated table that is checked against the page
  on record every time it loads: if the page changes, the table is refused
  and the wiki estimate is used with a note. The rotating item, the dye kits
  and the exclusive skins are not on record, so they are listed as not
  priced rather than guessed. The key each chest needs has no gold price yet
  (it comes from the gem store), so the chest's figure says "before keys" and
  does not replace the selling price.
- **Each content is valued at the quantity you would actually get**, walking
  the buy orders, so opening a thousand bags does not pretend the market
  absorbs a thousand of everything at today's best price.
- **Account-bound contents go through what they buy.** A claim ticket,
  statuette or miniature ticket cannot be sold, but the vendor that takes
  them sells things that can: the program finds the best such purchase and
  values the token that way, showing the route ("buy 1x ... for 5 Black Lion
  Statuette ..., sold on the trading post"). These outputs are also listed
  **in kind** - "0.159 Black Lion Claim Ticket Scrap per opening" - so the
  gold figure never hides what you would really be holding.
- **What it will not price** it says so, with the reason: random gear pieces
  ("valued at the salvage step"), the Guaranteed Weapon / Armor / Wardrobe
  Unlocks ("valued at the skins step"), wallet currencies ("not decided
  yet"), and names on a page that match no item.
- **Opening as a way to obtain something.** `cost` also considers opening a
  container you can buy, buy from a vendor, or already own - enough openings
  for the expected yield, with everything else the openings give valued and
  netted off as "comes back". Only the six best-yielding obtainable
  containers are considered, and only near the top of the route tree.

### Gems, keys, and routes that pay for themselves

- **Gems have a live gold price.** With every prices sweep the recorder
  also records the gem exchange in both directions, at several amounts
  (the rate depends on how much you convert). A Black Lion Chest Key then
  costs its gem price converted at that rate, and gems you already hold are
  worth gold - the amount they would sell for - when a route spends them.
  The freshness line shows how old the recorded rate is ("gem rate 4 min
  ago").
- **What you own is valued through every road to gold**, not only the
  trading post: sold, vendored, opened, redeemed at a vendor, or used (a key
  is worth what opening a chest with it yields, less the chest's price).
  "Cannot be sold, so nothing is given up" now appears only for something
  with no road to gold at all. When the value of something you own is
  unknown, the route that would use it is unknown too, and it cannot rank
  first.
- **A route can cost less than nothing.** When what comes back is worth
  more than everything that goes in, the headline says so plainly: "pays
  for itself: this route returns about 12g more than it costs, and the
  Charged Quartz Crystals come with it". Such routes rank first only when
  every input, owned ones included, has a known value. Each one is written
  to `state/graph/pays-for-itself.jsonl` (and the log) so the market scanner
  can pick them up later.

### Salvage: what a drop is worth taken apart

`value` now also compares **salvaging** with selling, vendoring or opening:

    python -m compass value "Piece of Rare Unidentified Gear" --qty 100
    [ -- ] Realisable now: ...  (salvaged)  [estimated]
           Salvage them: salvage with Silver-Fed Salvage-o-Matic (Silver-Fed Salvage-o-Matic at 60c a use), worth about ... against ... sold as it is.

- **Where the numbers come from.** The wiki's salvage-research pages (35
  of them, already in the reference store): globs of ectoplasm by kit, both
  unidentified-gear pieces by kit and whether they were identified first,
  every rune, sigil and relic, ascended gear, and the Research Note tables.
  Each figure shows the recorded salvages behind it. Everything is
  **estimated**.
- **The kit is part of the price.** A curated table
  (`compass/curated/salvage_kits.json`) gives each kit's uses and the fee
  of the endless ones; vendor kits are priced from their vendor offer. The
  best priced kit wins. A kit whose use cannot be priced (Black Lion,
  Mystic, ascended kits) is never chosen over a priced one, and if it is
  the only one on record the result is honest "unknown".
- **Salvaging as a way to obtain something.** `cost` considers salvaging an
  item you can buy, buy from a vendor, or already own - the six best-yielding
  ones - with the kit's use added and everything else that comes out netted
  off. "Lucent Motes by salvaging cheap runes" falls out of this.
- **What it will not price** it says so: the random charm or symbol a rune
  gives (one of three kinds), wallet currencies such as Research Notes
  (until the currency step), and gear the pages only count.

Random gear pieces from containers are still not priced: the wiki's salvage
research covers named items, not "a masterwork level-80 rifle", and the
program says so rather than guessing.

### Salvage kits you hold

The best kit on true cost is always shown first, with whether you hold it
(shared slots, bank, bags) and, if not, where to get it and for what.
Beneath it comes the best result with a kit you do hold: "with a kit you
hold: ...". Ownership is information, not a filter. A Mystic Salvage Kit is
priced from its Mystic Forge recipe divided by its 250 uses.

### Currencies: what karma, badges and the rest are worth in gold

    python -m compass currencies
    python -m compass currencies --only "Karma,Volatile Magic"

Every wallet currency is rated from **every live vendor offer paid in it**,
valuing what the offer buys through the full model (sold, opened, salvaged,
redeemed, used, crafted, forged). The result is a **ladder**, not one number:

    Karma  (you hold 1,048,502, worth about 1,035g 50s 75c)
          1,000: worth about 19s 72c (19s 76c per 1,000)
          via 2x Branded Mass for 910 Karma at Dredge Supplier Yuliya, crafted for 18s 49c (5 a day)
          via 3x Sun Bead for 63 Karma at Cuadinti, crafted for 83c
         10,000: worth about 1g 78s 82c (17s 89c per 1,000)
          via 1x Zunja's Necklace for 4,669 Karma at Stablemaster Unja, sold on the trading post for 85s 09c
          ...
      1,000,000: worth about 989g 29s 61c (98s 93c per 1,000)
          via 22x Recipe: Bowl of Sweet and Spicy Butternut Squash Soup for 554,400 Karma at Pact Supply Network Agent, sold on the trading post for 580g 71s 47c

- **Each rung spends that amount where the next purchase earns most**, at
  the quantity actually bought (walking the buy orders), within each offer's
  caps ("5 a day", "1 per account"), and names the routes. The best route
  changes with quantity, and the ladder shows it.
- **Passes until stable, in one run.** Offers paid in one currency give
  rates; offers mixing a rated currency, gold or a priced item with one
  unrated currency resolve on the next pass; a mixed offer is never split
  between two unrated currencies by guesswork.
- **The dead-end log** lists every currency with no priced route, by name,
  with what its offers are waiting on ("needs Magnetite Shard (unrated)",
  "96 offers buy things worth nothing in gold"). Such a currency is
  **unknown, never zero**.
- **Once saved** (`state/graph/currency-rates.json`), `cost` and `value`
  use the ladder: when a plan spends N of a currency, its cost is what the
  first N would have earned, read from the bottom of the ladder up; a wallet
  that is short blocks the route ("short of Karma: needs 5,000, you have
  1,000 - earn the rest in game"), because currencies cannot be bought with
  gold.
- **Override per currency** in settings (`graph.currency_values`, copper per
  unit). Nothing is pre-filled.
- **Spent today.** Each rung is what that amount is worth spent today: a
  route limited per day or per account counts once, so a million karma does
  not pretend the same daily offer can be bought forty times.
- **Routes are kept apart from prices.** The search for routes is the slow
  part (about two minutes on the owner's data), so it has ONE owner: the
  refresh job on the recording PC searches them once each time the reference
  they rest on changes - at its start, and after a pass that adopted
  something they depend on - in a process of its own, and saves them to
  `state/graph/currency-routes.json`. Its health row says "currency routes
  worked out 06:12, 131 s", or that they are behind and why. By hand:

      python -m compass currency-routes

  A window, a typed command and `check` read the saved routes; where they are
  missing or rest on an older reference, they are worked out in memory and
  kept for the life of that program, never written. A viewer never searches
  what it can read: the recording PC's routes arrive with its published files
  and are taken whenever a new copy is published. The prices on the routes
  are worked out on demand, when a plan or a walk needs them, never on a
  timer; `cost` and `value` show their age. (Block 13, section 1c.)

### The Pact Supply Network Agents

The vendor database carries no cap and no rotation for the six agents, so
the program adds what is known:

- **One item per agent per day** (a curated rule on every Pact Supply offer).
- **Where they stand today and on the coming days**, from gw2.app's
  seven-day schedule (fetched weekly, kept like the event schedule; they
  move at 08:00 UTC), each with its waypoint: "Lady Derwena at Altar Brook
  Trading Post [&BIMAAAA=] (Queensdale)".
- **What they sell** is drawn daily from the recipe pool gw2.app lists (by
  rarity, from the item data), one per agent; no source exists for today's
  draw, so nothing is pulled daily and the six purchases are valued at their
  expected best - the better of the fixed offers and the day's draws.

### Forge and craft routes for account-bound items

When an account-bound item is valued through the recipes that consume it,
the candidates are chosen by a cheap estimate of the result (output at its
price, other ingredients at theirs), and the best few are then run through
the full model. An ingredient gets only what is left after every other
ingredient is paid at its own price, never less than nothing. The dead-end
log tells "no road to gold exists" apart from "a road exists but loses money
at today's prices", and the second is re-checked on every run.

---

## GW2 Compass: the item screen

"What is this, and what's my position in it?" - one screen, from the data on
this PC, no network:

```
python -m compass item "Glob of Ectoplasm"
python -m compass item 19721 --qty 500 --roi 15
python -m compass item ecto --search
```

`--search` lists every item whose name contains the text, with ids, and stops
there: the program never guesses which one you meant. Names must otherwise
match exactly (capitalisation does not matter), or give the id.

The screen shows, top to bottom:

- **Market now** - best buy order with demand, lowest listing with supply,
  the spread.
- **Position** - owned across the whole account (by location), listed for
  sale, buy orders open, waiting in the delivery box, reserved for projects
  (none until the projects step), and **safe to sell**.
- **Cost basis** - FIFO from your recorded trades: units tracked, average
  cost, the basis, the **break-even listing price** after the 15% fee, and
  what you have realised so far. It is reconciled against the account: units
  the ledger tracks that are no longer in the account "left another way";
  units in the account with no recorded purchase have **no** cost basis -
  never zero.
- **History** - the price over 1 h / 6 h / 24 h / 7 d / 30 d / 1 y / all
  time, from the one reading of an item's price over time that the Item tab's
  chart and the phone read too (`compass/history/over_time.py`): the
  recorder's own series wherever it reaches (it began on 10 September 2026),
  and before it the price history store - GW2EI's figures by the minute for a
  window of two days or less and by the hour for ninety days or less (28 July
  to 23 September 2026), and the daily figures for the rest (DataWars2's back
  to 12 October 2012, GW2EI's on a day DataWars2 lacks). Each window says
  which source answers it and the period it really covers; a window with
  nothing in it says so ("Compass has no prices of it yet"). gw2.app's price
  pages are read by nothing.
- **The order book, walked** - the ten best levels each side with cumulative
  columns; then, for `--qty` units (default: what you can safely sell):
  *sell now* into the buy orders (what fills, at what, net after fees, what
  finds no buyer at all); the **flip** - a buy order one copper over the top
  bid and a listing one copper under the lowest listing (or "match and queue
  behind N" when the spread is already one copper) beside **immediate
  execution** walking both sides; and the **target** - the listing price a
  chosen return on your FIFO basis needs, whether that is at or above the
  lowest listing, and how many units the buy orders would take at or above
  it *today*. Quantity is always a walk down the book, never a multiplier.
- **Worth realised / cheapest to get** - the value and cost models for the
  same quantity (`--no-routes` skips them when you only want the book).
- **How to get it / where it is used** - vendors, forge and crafting recipes,
  and what gw2.app lists.
- **Transactions** - the latest trades behind the summary, so a number that
  looks wrong can be checked.
- **Caveats** - queue position, fills not guaranteed, the depth is a snapshot.

### Trades the API cannot see

Vendor trades, Mystic Forge inputs, player trades, guild bank movements:
enter them by hand and they fold into the same cost basis.

```
python -m compass ledger add "Glob of Ectoplasm" --bought 250 --each "24s 50c" --note "player trade"
python -m compass ledger add "Glob of Ectoplasm" --left 50 --note "forged into clovers"
python -m compass ledger add "Glob of Ectoplasm" --arrived 30 --when 2026-09-08
python -m compass ledger list "Glob of Ectoplasm"
```

`--bought` / `--sold` need `--each` (the price per unit); `--arrived` /
`--left` do not. Entries are appended to `state\ledger\manual.jsonl` and the
program never edits or deletes one; a mistake is cancelled by entering its
opposite.

## GW2 Compass: the window

The screens are pages served by Compass itself, on this computer only
(127.0.0.1), and opened in an app-style window - no address bar, no tabs -
through the web engine Windows keeps updated on its own (the WebView2
runtime). The Edge browser is not needed. Everything the screens read stays
loaded in the server, so opening an item takes a fraction of a second; the
first load after the window opens takes a few seconds and says so.

```
python -m compass window
python -m compass window "Glob of Ectoplasm"
```

Close the window to stop. The window remembers where you left it, so it
stays on the second monitor. Sounds may play without a click, and the page
keeps updating while the game has focus.

The first time, Compass fetches the small loader library the engine needs
(from Microsoft's published package, checked against a pinned hash) into
`reference\webview2\`. If the engine is not installed at all, the command
says so and where to get it; or set `window.browser` to a browser's full
path to open the page there in app mode instead (Chrome-like browsers only;
Firefox gets a plain window).

```
python -m compass serve
```

runs the server without a window, for a browser tab of your own.

```
python -m compass mcp
```

answers questions for the Claude app: a Model Context Protocol server over
standard input and output, started by the app itself from `.mcp.json` in the
chat's folder, never by hand. 19 tools, each answering in plain words to be
read aloud and then in rows:

- `whats_next_today` - What do I do today
- `project_status` - How are my projects
- `next_steps` - Next steps on a project
- `plan_goal` - Plan a goal that is not a project
- `do_i_hold` - Do I hold this
- `where_am_i` - Where am I
- `market_now` - What is the market doing
- `health` - Is Compass working
- `about_item` - Tell me about an item
- `account` - Anything about my account
- `find` - Find anything by name
- `item` - Everything about one item
- `trades` - My trading post trades
- `trades_totals` - My trading post trades added up by item
- `market` - The market for an item
- `drops` - My drops
- `unlock` - What do I need to unlock this
- `story` - My story progress
- `game_api` - Read any address of the game's API

Every tool only reads:
the data it answers from sits on a copy of the state folder that goes when
the server goes, and it holds no API key. `tools\ask_compass.py` asks it a
question by hand.

**Every answer is whole, or says what it left out.** Each tool answers with
every row it found, and Compass hands them over a page at a time: every
tool takes `start` (the first row's number, 1 when left out) and `rows` (how
many, the page when left out, never more), and every answer with rows
carries `rows_shown` (from, to, of). When an answer stops before its last
row its words say so, for example "Rows 1 to 500 of 1,234; ask again with
start=501 for the next." The page is the setting `door.rows_per_answer` (500:
the most trade rows that fit one answer, measured on your own trades - see
"Every setting explained"). An answer still too long for the phone's assistant
is cut to fit, and its words then say the rows it holds - "Rows 1 to 250 of
1,234; ask again with start=251 for the next." - while the number of rows
the cut left out rides in `rows_left_out`. A sum or a count in the words is
always worked out over every row, never over a page.

**Your trades have two tools.** `trades` gives the trades themselves, one
row each, newest first - the game's servers for their newest 200 a side
within their 90 days, Compass's own record of your trades for everything
else - and its first sentence sums every trade of the range.
`trades_totals` adds them up, one line per item (its name and id, how many
trades, the quantity, the coins in all and the average each), largest coins
first, with a grand total over every item that is never paged and is always
the same sum the `trades` sentence says for the same question: it is the
one for "how much did I spend on X" and anything else that adds up. Both
say aloud the days the trades found really cover ("the last 730 days" can
hold fewer days of trades than it names). Both take a range (days back, or
from and to dates), a side (bought, sold or both) and the same filters,
combined: `item` (a name or an id), `items` (a list of ids), `type` (the
game's item type: Weapon, Armor, Trinket, Consumable, CraftingMaterial and
the rest) and `rarity` (Junk to Legendary); type Weapon with rarity Exotic
is every exotic weapon. An unknown type or rarity is refused with the known
ones; a name that matches several items asks which.

```
python -m compass door setup
python -m compass door off
python -m compass door on
python -m compass door status
python -m compass door run
```

**The door** is the same 19 questions over HTTP, for the claude.ai site and
its phone app, on this computer only: it listens on 127.0.0.1:8800 and
nowhere else, and nothing in Compass writes, installs or starts a tunnel to
it. `door setup` turns it on in its own file, `state\door\door.json` - nothing
in the settings file changes - and prints a one-time setup code of eight words,
valid for 24 hours. The login page asks for that code once, then lets you set
a pass phrase; after that it asks for the pass phrase only. Five wrong tries in
a minute lock it for ten minutes; a login lasts 30 days and renews itself;
changing the pass phrase (on the page, with the old one) ends every login.
`door off` and `door on` flip it, `door status` says what its files say, and
`door run` is the door process itself. Its files beside the state are
`door.json`, `login.json` (the pass phrase's hash, the clients, the logins,
each only as a hash), `questions.jsonl` and `health.json`, which the health
window reads for its Door row: closed, open and waiting for the tunnel, or
open with the last question. `questions.jsonl` is the question log: one line
per question - when (in UTC and your own clock), which tool, what it looked
for (`start` and `rows` included), your question in your own words when
Claude passed it, where the answer came from and how old it was, how long it
took, how many rows it carried and which login asked; never an answer,
never the key. `judged\` holds the drop days the door has judged, kept
between its starts so the first drops question after a start takes them
rather than judging every day again. They count only for the code that
judged them, so the first start after an install empties the folder and
judges every recorded day again behind the scenes: the Door row then says
"warming the drops record: 4 of 23 days", and a question asked meanwhile
answers from the days that are ready and says which days it leaves out.
The folder is derived, never a record; removing it costs one warming. Every
other start warms too: the kept days are read into memory behind the scenes,
and the few whose looked-at prices moved are judged again - last, the Door row
saying "judging 6 days again: a price moved" while it does, as it does when a
question judges such a day - so the first question after a start is as fast
as a later one. `copy\` is the door's copy
of your state, which its answers are read from: kept between its starts
(out of Windows' temporary folder, whose week-old files Storage Sense
deletes), each start looks at every file of it against yours - one missing or
changed is copied again, one you no longer have is taken away - and the copy
is topped up every 30 seconds while the door runs. Nothing in it is yours to
keep: removing it costs one whole copy at the next start.

**Words on the screens are the game's words.** Buy orders and sell listings,
not an order book; cost of what you hold, not a basis; average cost, worth
now, up or down. Missing data is said in place ("not recorded since 09:51"),
never shown as a blank or a zero. Units that left the account for the forge,
a vendor or another player show as **Used** and never count as a loss.

**Colours** live in one file, `compass\web\tokens.css`, one named value
each; nothing else names a colour. A new scheme is applied by editing that
list alone.

**No list scrolls inside a panel.** A panel is read at a glance: its lists
show the rows that matter first (largest holdings, best prices, latest
trades), five to ten of them, and everything past that folds into one line
such as "5 other characters: 1,240" with a *show* control that expands it in
place. A long list you went to read, such as every trade, grows the page
instead.

**My position** (the third tab) shows the cost of what you hold (units
tracked of units held, average cost, total paid, break-even listing), where
the units are (material storage, each character holding some, bank, shared
slots, the other characters checked, listed to sell, the delivery box, and a
total - a place that cannot be read says "not recorded since", never 0),
and what is committed: reserved by projects (none until Projects exists),
**held back by you** (a number you set on the item, with a note), and
**safe to sell**, which is where the Market tab's quantity box starts.

**Get more** (the fourth tab) is the `cost` command on the screen. It asks
how to obtain a quantity *more*, so what you already hold is not counted
against the need - though materials you own that a route would eat still
count, because the route really does use them up. **Cheapest** shows the
true cost (gold, plus what would be used up, less what comes back) with the
route in one line; **Fastest** shows a quicker route with its time and what
it costs extra, or says *same route*. *Show the steps* opens the whole tree
in place, each leg carrying its waypoint code to copy and the character who
can do it. **Other ways** lists every other route the engine knows, best
first: blocked ones (a festival vendor out of season) and ones that cost
more than the item yields today stay on the list with their reason, never
hidden. Five are shown and the rest fold behind a *show*.

Walking every road can take half a minute on a heavily-sourced item, so the
window works it out in the background and the tab says so; the answer is
kept until new prices arrive, and is then quietly worked out again.

## gw2.app: the slow background copy

It runs in **its own process** (since 2026-09-11), so a slow or stuck puller
can never hold the recorder up and neither can take the other down:

```
python -m compass gw2app start
python -m compass gw2app
```

The first starts it with no window, detached; the second reports what has
arrived, how fast, its memory, and anything the site had nothing for. There is
a windowless launcher beside the recorder's, `gw2app Puller (no window).pyw`,
for a scheduled task. A second copy exits at once with one line in the log.
The cache is the resume point: stopping and starting costs only the time it
was not running.

gw2.app holds data the reference store lacks: every item's acquisition and
use lists (vendors with their own waypoints, guaranteed container contents,
Mystic Forge expectations, Wizard's Vault prices). The site is one person's
project with its own rate limiting and no published terms, so **all pulling
goes through this one background program**:

- about one and a half requests a second (`market.gw2app_rate_per_second`),
  backing off at once on a 429 or any 5xx, resuming where it left off, never
  re-fetching what is cached; it never blocks the recorder;
- what it pulls: each item's page, once - the items you hold or watch first,
  then every tradable item, then the rest - and every page again after a
  game update, because the pages change with the game; a full pass is sized
  for about a day;
- what it never pulls again: prices. An item's price over time is Compass's
  own - the price history store on DEDICATED-PC (see "The price history
  store" above) and the recorder's own series. The price files it pulled
  before, under `reference/gw2app/prices` and `reference/gw2app/hourly`, stay
  on the disk and nothing reads them; its small daily feeds went the same way
  earlier;
- with `market.gw2app_enabled` set to false the program pulls nothing and
  the health window's row says "switched off in the settings"; it still
  keeps the refresh job running;
- every record carries source `gw2app`, confidence `curated`, when it was
  fetched and the request id, under `reference/gw2app/`.

    python -m compass gw2app        what has arrived, the request rate, errors, the backoff

The graph uses whatever has arrived and treats the rest as "not pulled yet":
the Black Lion Chest's Guaranteed Rotating Item is the item the chest's
gw2.app page named when the puller last read it - that page is read like
every other item page, once and again after each game update, so the item
can be days old, and the chest's line says when the page was fetched;
statuettes and claim tickets redeem through the merchant's full catalogue; a vendor's own waypoint is preferred
over the nearest-by-coordinates guess, with the difference logged; guaranteed
container contents are deterministic edges; a Mystic Forge expectation that
disagrees with the wiki research is logged, never adopted; Wizard's Vault
listings rate astral acclaim. Difference logs live under `state/gw2app/`.

The health window's puller row says what it does: how many item pages it keeps,
each read again after a game update, how many pages it has read since it started,
how many items gw2.app has no page for, and its memory - or, with the setting off,
"switched off in the settings".

## For developers

- [`docs/DESIGN.md`](docs/DESIGN.md) — architecture, behaviour guarantees, and
  why each piece is shaped the way it is.
- [`docs/api-client-spec.md`](docs/api-client-spec.md) — the specification this
  was built to.
- `python3 -m unittest discover -s tests -t .` — the test suite (no network needed).
- `python3 tools/render_docs.py` — regenerates `config.example.json` and the
  settings table above from the code, so documentation cannot drift.
