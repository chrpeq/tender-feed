# tender-feed

Polls 14 free public procurement sources (RSS and OCDS feeds, search APIs, one CSV and three scraped HTML
lists), scores every notice against a keyword, CPV and country profile, and writes a dated digest for a
person to review. Every response is kept byte-exact with
a SHA-256 manifest. Python standard library only; no API keys.

## The problem

Public tenders are spread across many portals: national and state systems, development banks and
regional boards. Each has its own format (RSS, OCDS JSON, a search API, CSV, or an HTML list) and its own
quirks. Checking them by hand every day is slow, and it is easy to miss a notice or misread a closing
time in another zone. The author built tender-feed for his own daily tender discovery. It turns those
checks into one command and one reviewable digest.

## What it does differently

Paid tender aggregators (Australian Tenders, BidsFactory, TenderLink and others) already cover these
portals, and OCDS toolkits exist for the feeds that publish OCDS. tender-feed is a small, open alternative
for one operator who wants to see the raw evidence and the matching rule. Its choices:

- **No dependencies and no accounts.** It uses only the Python standard library and endpoints that need no key.
- **Failure isolation per feed.** HTTP errors, network errors, parse errors, an error page served in place
  of a feed, and adapter defects are all recorded against that feed. The other feeds still run, and the
  digest is still written.
- **Explainable matching.** Each candidate carries a reason such as `keywords: civil, road; CPV 71311000; close UNKNOWN`.
  Each rejected record carries one reject code.
- **Closing times in the source's own zone.** A close counts only when it falls on a calendar date after
  the run date, as the buyer states it. The zone label stays with every close.
- **Evidence you can check.** Raw bodies are stored as gzip (byte-exact when decompressed). The manifest
  records the URL, method, HTTP code, byte count, the SHA-256 of the body and the SHA-256 of the stored file.
- **Read-only towards your records.** It reads a register file to mark notices you already hold and
  never writes it. It also refuses to write into protected directories or a read-only output directory.
- **Recorded API quirks.** Each endpoint was probed with a real request before its parser was written.
  What was observed is written into the adapters (see [Feeds](#feeds)).

## How it works

```
adapters (one per feed)  ->  normalise  ->  match (profile)  ->  dedupe (register, earlier digests)  ->  output
      fetch.Fetcher: live HTTP, or a directory of recorded responses (--offline-fixture)
```

**Table-1 Modules**

| Module | Role |
|---|---|
| `src/tender_feed/adapters/` | One function per feed, grouped by region (`australia`, `pacific`, `multilateral`, `europe`, `canada`). `common.py` holds the parsers, which reject the wrong kind of document |
| `normalise.py` | Text, date, close-time and country normalisation; the record shape; `country.json` lookup |
| `fetch.py` | Request log and body store; offline mode reads `<dir>/<key>` (plus optional `.url` and `.error` sidecars) |
| `match.py` | Keyword, CPV, country and closing-date rules; score and reason |
| `dedupe.py` | `in register`, `seen yymmdd` or `new` |
| `output.py` | Write guard, read-only check, atomic writes, digest rendering, raw store and manifest |
| `config.py` | TOML config, flag overrides, profile loading and feed selection |
| `runner.py`, `cli.py` | One run end to end; exit codes |

Key decisions and their trade-offs:

- **Deterministic keyword matching.** You can audit every match from its reason string. The cost is that
  synonyms are missed unless the profile lists them, and the plural rule is simple (a trailing `s` or `es`).
- **Regular-expression parsing of four HTML sources.** Tenders Tasmania, NT, the AusTender detail pages
  and VendorPanel have no published feed, so their adapters break when the site layout changes. The
  Tasmania, NT and VendorPanel adapters check for a page marker first, so a layout change shows up as a
  failed feed, not as zero notices. An AusTender detail page that no longer parses leaves its RSS record
  without agency, close or location.
- **Raw evidence as gzip.** This keeps disk growth down, and no captured XML or HTML needs editing to carry
  provenance. For each run, the manifest is the authority on what was received.
- **One output directory per run date.** A same-day re-run replaces the files it writes. A file from an
  earlier same-day run that the new manifest does not list is left in place.

## Install and run

You need Python 3.11 or later on Linux. It was tested with 3.13.5 and 3.11.18. It reads zone data from the
system time-zone database. On an older Python, `pip install .` stops with pip's own message that the
package requires Python `>=3.11`, and running from source fails at `import tomllib`, which was added in 3.11.

The source is at `https://github.com/chrpeq/tender-feed`; the companion page
<https://rpeq.com.au/ai-system/tender-feed> carries the same release as a downloadable archive. From a clean
shell in the unpacked directory:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install .
tender-feed --version
```

Without installing, run it from the repository with `PYTHONPATH=src python3 -m tender_feed ...`.

Demo over the shipped fixture responses, with no network:

```sh
tender-feed --config examples/tender-feed.toml --offline-fixture tests/fixture/live \
    --now 2026-10-09T19:00:00+10:00 --output-dir /tmp/tender-demo
python3 scripts/verify_run.py /tmp/tender-demo/261009-feed
```

Live run with your own config:

```sh
tender-feed --config ~/tenders/tender-feed.toml
```

Each live request waits 0.3 s first, to be polite to small portals. A full live run took about a minute on 2026-10-09.

### Exit codes

**Table-2 Exit codes**

| Code | Meaning |
|---|---|
| 0 | Every requested feed succeeded |
| 1 | At least one feed failed; the digest is still written for the rest |
| 2 | Configuration error or refusal (protected path, register file, read-only output, bad profile, unknown feed); nothing fetched or written |
| 3 | A write failed part-way (for example, the disk is full); the run directory may be incomplete |

## Configuration

Settings come from a TOML file (`--config`), and flags override it. Relative paths in the file resolve
against `root`, and a relative `root` resolves against the file's directory. Relative paths given as flags
resolve against the current directory. See [examples/tender-feed.toml](examples/tender-feed.toml).

**Table-3 Configuration keys**

| Key | Flag | Default | Meaning |
|---|---|---|---|
| `root` | `--root` | config file's directory, else the current directory | Base for the relative paths below |
| `profile` | `--profile` | `<root>/feed-profile.json` | Profile JSON (see [Profile](#profile)) |
| `output_dir` | `--output-dir` | `<root>/digests` | A run writes `<output_dir>/<yymmdd>-feed/` |
| `register` | `--register` | `<root>/register.md` | Read-only register; a missing file is fine; `""` for none |
| `protected_dirs` | (file only) | `[]` | Directories, relative to root, that are never written (symlinks resolved) |
| `timezone` | `--timezone` | `UTC` | IANA zone for the run date, directory name and timestamps |
| `timeout` | `--timeout` | `90` | Per-request timeout in seconds |
| `user_agent` | (file only) | a desktop Firefox string | Sent on every request; every endpoint was verified with the default |
| `stats_header` | `--stats-header` / `--no-stats-header` | `false` | Starts `digest.md` with a Stats block and ends it with a History section (see [Output](#output)) |
| `provenance_sidecars` | `--provenance-sidecars` / `--no-provenance-sidecars` | `false` | Writes `provenance/<file>.md`, a Markdown record for `digest.json`, the manifest and each raw file (see [Output](#output)) |

These flags apply to a single run only:

- `--now ISO`: the run time (used for fixtures and tests).
- `--feeds a,b` or `--feeds all`: a subset of feeds, which runs even when the profile disables them.
- `--offline-fixture DIR`: read responses from DIR instead of the network.
- `--json`: print the run summary as JSON.

## Profile

A JSON file decides what counts as a candidate. Edit the profile to change scope; the tool itself needs no
change. [examples/feed-profile.json](examples/feed-profile.json) is an example for an imaginary
infrastructure and digital-services consultancy. The tests also run against it.

**Table-4 Profile keys**

| Key | Meaning |
|---|---|
| `include_keywords` | Case-insensitive whole-word phrases; a trailing `s` or `es` and hyphen/space variation match. Score is the number of distinct phrases hit, so overlapping phrases (`waste`, `solid waste`) both count |
| `exclude_keywords` | Any hit rejects the notice, whatever its score |
| `cpv_prefixes` | A matching CPV code adds 1 to the score and is named in the reason; it never qualifies a notice alone. It also builds the TED query |
| `include_countries` | ISO 3166-1 alpha-3 lowercase codes, plus `int` for regional notices; `aus` admits every Australian state code and `aus-unknown` |
| `min_keyword_hits` | Include-keyword hits needed to qualify (default 1) |
| `max_age_days_without_close` | A notice with no stated close that was published more than this many days ago is rejected as stale |
| `lookback_days` | Per-feed window for `uk-fts`, `uk-cf` and `ted` |
| `worldbank` | `regions`, `reoi_rows`, `consulting_rows` |
| `ted_max_pages`, `uk_fts_max_pages`, `austender_detail_limit` | Request caps; a capped TED result is flagged in each record's note |
| `feeds` | `enabled` per feed id, with an optional `note` shown in the status table; an unknown feed id is an error |

Checks run in this order, and each has a reject code: excluded keyword, no include keyword, country not in
profile, source shows closed, closes on or before run date, no close and older than
`max_age_days_without_close`.

## Output

`<output_dir>/<yymmdd>-feed/` contains:

- `digest.md`: run counts, a feed status table (feed, source, status, HTTP code, requests, items, matched,
  checked time with zone, note), then one table of matched candidates per feed (title, buyer, country,
  close with source zone, URL, score, reason, status).
- `digest.json`: run metadata (including the profile's SHA-256), counts, per-feed status, every candidate,
  and every rejected record with its reject code.
- `raw/<key>.gz` and `raw/manifest.json`: the evidence described above. `scripts/verify_run.py` checks it.
  A request key that repeats within a run (two notices with one id) is stored as `<key>-2.gz`, so every
  manifest entry hashes its own body.

Two options exist for workspaces that index their Markdown files by a front block; both are off by default:

- `stats_header`: `digest.md` starts with `## Stats`, a list of `Lines` (the file's line count, block
  included), `Created` (run stamp, `yymmdd-hhmmss` in the run's zone), `Created By` (`tender-feed`),
  `Role` (what the file is) and `Tags` (words to index it by), and ends with `## History`, one line naming
  the run that wrote it.
- `provenance_sidecars`: `provenance/<file>.md` for `digest.json`, `raw/manifest.json` and every
  `raw/<key>.gz`: the same Stats block, then a link to the file, one line saying what it contains (for a
  raw file: URL, method, HTTP code, byte count, response SHA-256 and checked time) and when the run wrote
  it.

Candidate status is one of three values:

- `in register`: its URL or external id appears in the register (any URL, or any token containing a digit).
- `seen yymmdd`: an earlier-dated digest in the same output directory listed it.
- `new`: anything else.

## Feeds

Every endpoint was checked with a real request on 2026-10-09.

**Table-5 Feeds**

| Feed id | Source | Request | Observed behaviour the adapter handles |
|---|---|---|---|
| `austender` | AusTender | RSS, then the ATM detail page of each keyword-qualified item | The RSS has no agency, close or location. Detail pages give the close with a zone label (ACT Local Time is Sydney time). A redirect to `ShowClosed` means closed |
| `vendorpanel` | VendorPanel | listing page for a session id, then the data endpoint, 100 rows a page | Lists every open tender, so the keyword screen does the filtering. The close zone is only on each tender's preview page |
| `buynsw` | buy.nsw | RSS | Closes are labelled AEST/AEDT, which the RFC 822 parser does not know; they are read as Sydney time |
| `tas` | Tenders Tasmania | open list page | Closes appear as group headings, in Hobart time; `/Tender/` pages are never requested (robots.txt) |
| `nt` | NT QTOL | the list page's own results request | Close with ACST/ACDT label |
| `worldbank` | World Bank | `procnotices` API, two queries per region | The region filter needs the exact value `East Asia And Pacific`. `countryshortname` is ignored, so the country comes from `project_ctry_name`. Deadlines carry no zone |
| `gets` | GETS (NZ) | RSS | Fields sit in an HTML table in each description; the close carries its offset |
| `aiib` | AIIB | RSS | `pubDate` is not RFC 822; there is no close; the country comes from the document path |
| `uk-fts` | Find a Tender | OCDS release packages, following `links.next` | Latest release per notice |
| `uk-cf` | Contracts Finder | OCDS search | No paging link, and `page` is ignored, so a 100-release response is flagged as possibly truncated |
| `ted` | TED (EU) | `POST /v3/notices/search` | Without a date clause and a sort, 2016 notices come first. Keywords match the original-language subject only, never the English CPV label |
| `vanuatu` | Vanuatu CTB | RSS | No close; the newest item was from June 2025, so the stale rule applies |
| `kiribati` | Kiribati | RSS | Closing time (UTC) and ministry from Drupal fields |
| `canadabuys` | CanadaBuys | open-notice CSV (6.2 MB) | Disabled by default; the close has no zone |

## Tests

The tests run offline against the fixture files under `tests/fixture/` ([tests/fixture/SOURCES.md](tests/fixture/SOURCES.md)).
For 7 of the 14 feeds (buy.nsw, World Bank, GETS, Find a Tender, Contracts Finder, TED, CanadaBuys) these
are trimmed real responses recorded on 2026-10-09, with personal contact data removed. For the other 7
(AusTender, VendorPanel, Tenders Tasmania, NT, AIIB, Vanuatu CTB, Kiribati) they are synthetic responses
in the portal's shape with invented notices, because the portal's terms do not permit redistribution of its
material or it publishes no reuse terms (see [Licence](#licence)). Each synthetic file carries the same
number of notices as the recording it replaced, so the counts below are unchanged. No test touches the
network.

```sh
python3 -m unittest -v      # from the repository root
sh scripts/check.sh         # tests, then a demo run over the fixtures and a hash check of its evidence
```

The tests cover:

- every adapter against its fixture response: counts, buyer, country, close and zone, URL and categories;
- the digest tables and manifest hashes against the stored gzip files;
- the opt-in Stats header and provenance sidecars;
- the matching rules: plurals, multi-word and whole-word matches, exclusions, score and reason, CPV never qualifying alone;
- country handling, and the closing rule including the same-day boundary and the stale no-close rule;
- failure isolation: an HTTP 503, a missing response, malformed XML and malformed JSON in one run; an
  HTTP 500 error page in place of each of the 14 feeds in turn, with the other 13 still producing rows;
  a network fault while a body is being read; a maintenance page with a table in place of the Tenders
  Tasmania list; a JSON null and an impossible date in a notice field; a repeated request key; an adapter
  defect; a failed detail page; a write failure part-way;
- register and earlier-digest dedupe;
- refusals: a protected directory (including through a symlink), the register file, non-portable names,
  and a read-only output directory (also when run as root);
- configuration errors and path resolution.

Recorded result, 2026-11-14 (AEST), run from a fresh copy of the release package on Linux with the fixture
set described above (7 recorded, 7 synthetic):

- `python3 -m unittest -v` inside a network namespace with no network (`unshare --net`) ran 32 tests: OK
  under Python 3.13.5. An earlier version of the suite (26 tests, all-recorded fixtures) was also OK under
  Python 3.11.18 on 2026-11-13; the current suite has not been run under 3.11 on the author's machine.
  No hosted CI is configured; results are recorded here from local runs.
- `sh scripts/check.sh` exited 0. In its demo run, the 13 default feeds were ok and 48 records were read,
  giving 24 candidates, the same counts as with the all-recorded fixtures. `scripts/verify_run.py` verified
  all 21 manifest entries against the stored files.
- `pip install .` into a clean virtual environment (2026-11-13) showed no runtime requirements, and the
  installed command ran the same demo from `/`.

## Known limitations

- The four HTML-scraped sources (Tenders Tasmania, NT, AusTender detail pages, VendorPanel) depend on
  page layout. A change makes the Tasmania, NT or VendorPanel feed fail visibly. A changed AusTender detail
  page only loses the enrichment for that record.
- Tenders VIC and Tenders ACT have no adapter. On 2026-10-09 both answered plain HTTP clients with a
  JavaScript challenge (HTTP 403).
- Endpoint behaviour and the recorded fixtures date from 2026-10-09, and the test suite does not exercise
  the live endpoints. A portal can change without any test noticing. For the seven feeds whose fixtures are
  synthetic, the tests prove the parser against the layout observed on that date, not against a recording
  of the portal's own output.
- World Bank, VendorPanel and CanadaBuys closes state no zone, so a close near midnight may be judged a
  day out.
- Register matching treats any digit-bearing token as an identity. A short reference that collides with
  another notice's id can mark it `in register` wrongly.
- When a write fails part-way (exit 3), the run directory is left incomplete. Re-run once the cause is fixed.
- Tested on Linux only. On Windows, `zoneinfo` needs the `tzdata` package, which is not declared because
  the runtime is standard-library only.

## Maintenance

Maintained as the author uses it. Issues and pull requests are read, but no response time and no release
cadence are promised.

## Authorship and AI role

Craig Harris set the requirement and decided the scope: free machine-readable feeds only, with no paid
aggregator. The code was written by an AI coding agent, Claude Opus 5.5 (Anthropic), working as a
delegated sub-agent under his direction. Every endpoint was probed with a real request before its parser
was written, and the offline test suite gated every change. Claude Opus 5.5 also prepared this public
extraction: configuration instead of fixed paths, the module split, document-shape checks, the read-only
refusal, redacted fixtures and the added tests. A Codex (GPT-6) agent edited only the original tool's
internal documentation. Claude Fable 5.1 (Anthropic) finished this README, the `NOTICE` file and the
package metadata for release, and applied the fixes from an independent code-quality review.

## Licence

MIT, see [LICENSE](LICENSE), for everything except the two kinds of third-party material listed in
[NOTICE](NOTICE):

- `src/tender_feed/country.json` (country name to ISO 3166-1 code) is derived from the data of the
  iso-codes project 4.18.0 and is licensed LGPL-2.1-or-later; the licence text is in
  [LICENSES/LGPL-2.1.txt](LICENSES/LGPL-2.1.txt). That one data file is under the LGPL inside this otherwise
  MIT package. The package ships it this way deliberately: the data stays traceable to a maintained source,
  and the LGPL permits redistributing the file when its licence text and copyright notice travel with it,
  which `NOTICE` and `LICENSES/` provide. A downstream user who edits `country.json` must keep that file
  under the LGPL.
- The recorded fixture responses under `tests/fixture/live/` for buy.nsw (CC BY 4.0), World Bank (CC BY 4.0
  with the World Bank Terms of Use for Datasets), GETS (GETS Terms and Conditions clause 3.5), Find a Tender
  and Contracts Finder (Open Government Licence v3.0), TED (Commission Decision 2011/833/EU; CC BY 4.0 and
  CC0 1.0) and CanadaBuys (Open Government Licence – Canada) remain the publishers' data under those terms,
  with the attribution each requires given in `NOTICE`. They are not under the MIT licence.
- The fixtures for the other seven portals are synthetic, each for a reason given in
  [tests/fixture/SOURCES.md](tests/fixture/SOURCES.md) (Table-2). They contain invented notices only and are
  MIT like the rest of the repository.

## Companion page

The companion page <https://rpeq.com.au/ai-system/tender-feed> describes this tool alongside the author's
other released work and carries the downloadable archive of this release.
