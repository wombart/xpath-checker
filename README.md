# xpath-checker

[![ci](https://github.com/wombart/xpath-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/wombart/xpath-checker/actions/workflows/ci.yml)
[![check](https://github.com/wombart/xpath-checker/actions/workflows/check.yml/badge.svg)](https://github.com/wombart/xpath-checker/actions/workflows/check.yml)
[![pages build and deployment](https://github.com/wombart/xpath-checker/actions/workflows/pages/pages-build-deployment/badge.svg)](https://github.com/wombart/xpath-checker/actions/workflows/pages/pages-build-deployment)

Watch elements of web pages for changes. Define an XPath per page, let a scheduled GitHub Action
run the checks, get a Pushover notification when something changed, and publish an RSS feed per
page on GitHub Pages.

## What it does

- Fetches each configured page over plain HTTP and evaluates every configured **watch** (an XPath
  expression). Pages and syndication feeds both work: RSS items are `//item`, Atom entries are
  `//entry`.
- Compares the matched elements with the previous run and classifies each difference as
  **added**, **removed** or **modified**. Reordering alone is never a change.
- Sends **one** Pushover summary per run (only when something happened).
- Writes an **RSS feed per site** plus a landing page, ready to be served by GitHub Pages.
- Keeps working when one site breaks: failures are isolated, reported, and never look like
  "everything was removed".
- Refuses implausible snapshots: a selector that suddenly matches far fewer (or far more) items is
  reported as a failure instead of silently rewriting the baseline and flooding the feed.

## What it does not do

- **No JavaScript rendering.** Pages that build their content in the browser match zero elements
  and fail loudly. Watch an API or the site's own feed instead.
- No logins, cookies or CAPTCHA solving.
- No image or binary diffing — only text (and optionally links) is compared.
- No per-item notification spam: one message per run, everything else goes into the feeds.

## How it works

One configuration file per site lives in `sites/`. The file name is the site's **slug** and is used
as its stable identity:

| Path                    | Written by | Purpose                                          |
| ----------------------- | ---------- | ------------------------------------------------ |
| `sites/<slug>.yml`      | you        | URL and watches for one site                     |
| `state/<slug>.json`     | the tool   | snapshot of the last successful run, plus status |
| `docs/feeds/<slug>.xml` | the tool   | RSS feed of the changes detected for that site   |
| `docs/index.html`       | the tool   | landing page listing all feeds                   |

`state/` and `docs/` are meant to be committed: the snapshot is what makes the next run able to
tell what changed, and GitHub Pages needs the feeds in the repository. Nothing else is written.

## Quick start

Requires Python 3.12 or newer.

```bash
pip install -e ".[dev]"

# try the bundled example without touching anything
xpath-checker validate --fetch
xpath-checker run --dry-run --no-notify

# a real run: writes state/ and docs/
xpath-checker run --no-notify
```

Create a configuration for your own page:

```bash
xpath-checker init my-page --url https://example.com/news
```

Then edit `sites/my-page.yml` and run `xpath-checker validate --fetch`. The `--fetch` flag reports
how many items each watch matches — the quickest way to find out whether your XPath is right.

## Configuration

```yaml
# sites/my-page.yml — the file name is the site's slug: "my-page"
name: Example News                     # optional, used as the feed title
url: https://example.com/news          # required, absolute http(s) URL
timeout: 30                            # optional, seconds per request
headers:                               # optional, merged over the defaults
  Accept-Language: en-US

watches:                               # required, at least one
  latest:                              # watch name, shown in the feed
    xpath: //article                   # required, must select elements
    id_xpath: .//h2/a/@href            # optional, item identity
    title_xpath: .//h2//text()         # optional, feed entry title
    link_xpath: .//h2/a/@href          # optional, feed entry link
    exclude_xpath: [.//time]           # optional, subtrees to ignore
    compare: [text]                    # optional, "text" and/or "links"
    ignore_removals: false             # optional, default false
    notify_removals: false             # optional, default false
    min_items: 1                       # optional, fewer matches are an error
    max_drop_ratio: 0.5                # optional, bigger drops are an error
    max_growth_ratio: 1.0              # optional, bigger growth is an error
```

### Keys

| Key                    | Required | Default  | Meaning                                                                             |
| ---------------------- | -------- | -------- | ----------------------------------------------------------------------------------- |
| `name`                 | no       | the slug | Feed title                                                                          |
| `url`                  | yes      | —        | Page to fetch                                                                       |
| `timeout`              | no       | `30`     | Seconds per request                                                                 |
| `headers`              | no       | `{}`     | Extra request headers; names override defaults case-insensitively                   |
| `language`             | no       | `en`     | Language tag of the published feed (e.g. `de`, `de-DE`)                             |
| `watches`              | yes      | —        | Named watches, at least one                                                         |
| `watches.<name>.xpath` | yes      | —        | Selects the elements to track; must return elements, not attributes or text         |
| `id_xpath`             | no       | —        | Relative XPath whose value identifies an item across runs (e.g. `@href`)            |
| `title_xpath`          | no       | —        | Relative XPath for the feed entry title                                             |
| `link_xpath`           | no       | —        | Relative XPath for the feed entry link; resolved against the final page URL / `<base>` |
| `exclude_xpath`        | no       | `[]`     | One XPath or a list of XPaths whose subtrees are ignored when comparing content     |
| `compare`              | no       | `[text]` | `text` compares normalized text, `links` also compares the item's own and descendant `href` values |
| `ignore_removals`      | no       | `false`  | Drop removals entirely: no feed entry, no snapshot entry, no notification           |
| `notify_removals`      | no       | `false`  | Include removals in the Pushover summary (they always appear in the feed)           |
| `min_items`            | no       | `1`      | Fewer matched items than this (including on the first run) is treated as an error   |
| `max_drop_ratio`       | no       | `0.5`    | A drop larger than this fraction of the last snapshot is an error                   |
| `max_growth_ratio`     | no       | `1.0`    | A growth larger than this fraction of the last snapshot is an error                 |

All `*_xpath` values are evaluated **relative to the matched element**, so `.//a/@href` means "the
first link inside this item". Header names in `headers` override the default `User-Agent` and
`Accept` headers case-insensitively.

### How items are identified

Each matched element becomes one item. Its **item ID** is:

1. the trimmed value of `id_xpath`, if configured and non-empty, or
2. `content:<hash>` — a hash of the normalized content — when `id_xpath` is missing or empty.

The identifier must be stable across runs: use a link, an id attribute, or anything else the site
does not shuffle. Keep `id_xpath` **raw** (don't turn it into an absolute URL) so that a domain or
protocol change does not invalidate every item.

If the same `id_xpath` value occurs more than once on a page, those items fall back to their content
hash and a warning is printed — the tool never silently merges two different items. Items whose
content is identical as well get a position suffix (`content:<hash>#2`, `#3`, …) and another
warning; reordering such twins may then show up as changes.

### What counts as a change

- **added** — item ID present now, absent in the snapshot.
- **removed** — item ID present in the snapshot, absent now.
- **modified** — same item ID, different content hash.
- The order of items is irrelevant.
- Text is compared after Unicode NFC normalization and whitespace collapsing, so reformatting the
  HTML does not count.

### Ignoring volatile parts

Countdown timers, view counters, "last seen 3 minutes ago" labels and rotating banners change on
every request without telling you anything. Name their subtrees in `exclude_xpath` and they are cut
out before the content hash is computed — for text **and** for `compare: [links]`:

```yaml
watches:
  roadmap:
    xpath: //*[contains(@class,'edition-row')]
    id_xpath: .//img/@alt
    compare: [text]
    exclude_xpath:
      - .//*[contains(@class,'countdown')]
      - .//*[contains(@class,'stock-counter')]
```

The expressions are evaluated relative to each item, and only affect comparison — identity
(`id_xpath`) and the published title/link still see the whole element.

### Refusing implausible snapshots

A selector that silently stops matching, or a page that only half renders behind a bot check, would
otherwise look like "ten articles were removed". Three guards stop that before anything is written:

| Key                | Default | Trigger                                                       |
| ------------------ | ------- | ------------------------------------------------------------- |
| `min_items`        | `1`     | The watch matched fewer items than this                       |
| `max_drop_ratio`   | `0.5`   | The item count fell by more than 50 % since the last snapshot |
| `max_growth_ratio` | `1.0`   | The item count grew by more than 100 % since the last snapshot |

When a guard trips, the site is reported as failed: the snapshot is **not** replaced, the feed gets
**no** entries, the run exits non-zero and Pushover announces a single "site failed" message. The
log names the watch, the counts and the way out — either relax the limit for that watch or delete
`state/<slug>.json` to start from a fresh baseline.

```yaml
watches:
  archive:
    xpath: //article
    # this list legitimately shrinks to a handful of entries at times
    max_drop_ratio: 1.0
```

`min_items` is checked on every run, including the first baseline, so a selector that matches fewer
items than expected fails immediately instead of seeding a bad snapshot. The two ratio guards need
a previous snapshot, and they ignore count changes of up to three items, so a small list growing
from one to four entries is not mistaken for a broken selector.

### Pagination caveat

If a watch selects the entries of a paginated list, new entries push old ones off the page. Those
old entries are genuinely gone from the watched page and will be reported as **removed**. Removals
are therefore not pushed by default; if the feed gets noisy, either watch a smaller scope (one
section, one page) or set `ignore_removals: true`.

### Real examples

[`sites/mtg-news.yml`](./sites/mtg-news.yml) watches the Magic: The Gathering news archive:

```yaml
watches:
  archive:
    xpath: //article
    id_xpath: .//h3/ancestor::a/@href
    title_xpath: .//h3//text()
    link_xpath: .//h3/ancestor::a/@href
    compare: [text]
```

[`sites/games-island.yml`](./sites/games-island.yml) watches the MTG release roadmap. Each edition
row is an item, identified by its name, and the countdown widget inside every row is excluded so a
ticking timer never looks like a change:

```yaml
watches:
  roadmap:
    xpath: //*[contains(@class,'mtg-edition-row')]
    id_xpath: .//img/@alt
    title_xpath: .//img/@alt
    link_xpath: .//img/ancestor::a/@href
    compare: [text]
    exclude_xpath:
      - .//*[contains(@class,'mtg-timer-badge')]
      - .//*[contains(@class,'mtg-countdown')]
```

### Watching a feed instead of a page

Many sites publish their own RSS or Atom feed, which is a far more stable contract than markup and
works even where a page's own bot protection does not. Point `url` at the feed and select `//item`
(Atom: `//entry`). Three things worth copying: the `guid` is the item identity, because it survives
slug renames; `content:encoded` is excluded, so a full-text feed does not report every body edit;
and `local-name()` sidesteps XML namespace prefixes:

```yaml
url: https://example.com/feed/
watches:
  articles:
    xpath: //item
    id_xpath: ./guid
    title_xpath: ./title
    link_xpath: ./link
    compare: [text]
    exclude_xpath:
      - ./*[local-name()='encoded']
```

## GitHub Actions setup

The workflow lives in [`.github/workflows/check.yml`](./.github/workflows/check.yml) and is scheduled
hourly, at two different offsets:

```yaml
  schedule:
    - cron: "17 * * * *"
    - cron: "47 * * * *"
```

GitHub's scheduler is best-effort: events at the top of the hour are the busiest and are sometimes
delayed by an hour or dropped entirely. Two offsets mean a dropped event does not leave a gap, and a
run that finds nothing new is silent — no duplicate notifications. If a run is skipped, nothing is
lost either: the next run compares against the last snapshot and reports everything that happened in
between.

1. **Add configuration files** under `sites/` and commit them.
2. **Allow the workflow to push.** The workflow declares `permissions: contents: write`. If your
   organization restricts this, set *Settings → Actions → General → Workflow permissions* to
   *Read and write permissions*.
3. **Add the Pushover secrets** (see below). Without them the run still works — it warns and skips
   notifications, which is why forks and local runs are not red.
4. **Optionally set a repository variable** `FEED_INDEX_URL` (for example
   `https://<user>.github.io/<repo>/`). It becomes the link attached to every Pushover message.
5. **Enable GitHub Pages**: *Settings → Pages → Build and deployment → Source: Deploy from a
   branch*, branch `main`, folder `/docs`.
6. **Adjust the schedule** in the workflow (`17 * * * *` and `47 * * * *` are the two hourly
   offsets). Manual runs are possible
   via *Actions → check → Run workflow*; enable `dry-run` there to try a change without writing.

> Pages on a **private** repository requires a paid GitHub plan, and everything in `state/` and
> `docs/` becomes publicly readable. Don't watch pages whose content you cannot publish.

The workflow commits `state/` and `docs/` back to `main` only when their content actually changed.
A failing site commits its `status: error` once (not on every retry), so you get exactly one
notification when something breaks and one when it recovers. A broken site configuration is handled
like any other site failure, so one typo does not stop the other sites from being checked.

The run only stages its Pushover summary in `.tmp-check/notification.json`; a separate step sends
it with `xpath-checker notify-send` **after** the snapshots were pushed. If the push fails, nothing
is sent, and the next run reports the same changes exactly once.

## Tests and CI

[`.github/workflows/ci.yml`](./.github/workflows/ci.yml) runs on every push and on every pull
request: `ruff format --check .`, `ruff check .` and `pytest` against Python 3.12, 3.13 and 3.14,
installed with
the pinned versions from `constraints.txt`. The badge at the top of this file shows the result.

Run the same three commands locally before opening a pull request:

```bash
python -m ruff format --check .
python -m ruff check .
python -m pytest
```

## Pushover setup

1. Create a [Pushover](https://pushover.net) account and install the app on your phone.
2. Register an application at <https://pushover.net/apps/build> to get an **API token**. Register
   your own app — never reuse a token that is published in someone else's repository.
3. Copy your **user key** from the Pushover dashboard.
4. Add both as repository secrets: `PUSHOVER_TOKEN` (the app token) and `PUSHOVER_USER` (your user
   key).

Notification behaviour:

- One summary message per run, only when something happened.
- Grouped by site → watch, up to three item titles each, then `…and N more in <watch>`.
- The message is trimmed to Pushover's 1024-character limit; the feed is the complete record.
- Removals are omitted unless `notify_removals: true`.
- Failures are announced on the transition `ok → error`, recoveries on `error → ok`; a permanently
  broken site does not notify on every run.
- Notification problems are logged and never fail an otherwise successful check.
- In GitHub Actions the summary is sent only after the new snapshots were pushed (see above).
- Delivery is retried up to three times on transient errors (5xx, 429, network), so a short Pushover
  outage does not swallow the summary.
- Pushover's free tier allows 10,000 messages per month for your account, far more than one message
  per hour.

### Testing the notification path

`.github/workflows/pushover-test.yml` is a manually triggered workflow that sends exactly one
message through the same code the scheduled run uses:

*Actions → **pushover-test** → Run workflow* — optionally with a custom title and body. The job
fails when the secrets are missing or Pushover rejects the message, so a red run means the setup is
broken and a green run means a message reached your phone.

The same check works locally:

```bash
PUSHOVER_TOKEN=... PUSHOVER_USER=... xpath-checker notify-test --message "hello from my laptop"
```

## RSS feeds and GitHub Pages

With Pages enabled, every site is published at:

```
https://<user>.github.io/<repo>/                       # index of all feeds
https://<user>.github.io/<repo>/feeds/<slug>.xml       # one feed per site
```

Feed semantics:

- One entry per change, with the item title, item link and the watch name as the category. The
  description names the change type, the previous title of a renamed item and a short text
  excerpt of the item.
- The channel language is `en` unless the site sets `language`.
- The `guid` is a deterministic hash of site, watch, change type, item ID and content hash. Running
  the same detection twice never creates duplicate entries.
- If the same change (same item ID and content hash) recurs later, its existing entry is refreshed
  and moves to the top instead of adding a second entry with the same `guid`.
- Entries are immutable: a modification adds a new entry and leaves the old one untouched.
- Each feed keeps its newest 100 entries; older entries are dropped. RSS is a window, not an archive.
- The first run of a site seeds the feed with the current items ("baseline") so the feed is not
  empty and you can verify the format immediately.

## Exit codes and failure handling

- Exit code `0`: every site was checked (including "no changes" and "no secrets configured"), or
  the only failing sites were already failing in the previous run.
- Exit code `1`: at least one site **started** failing in this run (with `--fail-on any`: at least
  one site failed at all) — a fetch error, an unparsable page, an invalid
  configuration, a watch that matched zero elements, a snapshot the plausibility guard refused, an
  unreadable feed or state file, or an unexpected error inside one site. A failure while writing
  `docs/index.html` also fails the run.
- Exit code `2`: usage problem, for example a missing `sites/` directory or an unknown `--site` slug.
- A failure never modifies the snapshot of a site. Once the page works again, the next run compares
  against the last good snapshot and reports a recovery.
- An unreadable state file is never overwritten: the site fails and the file is left untouched until
  you repair or delete it manually.
- A failed feed or state write is treated like any other site failure: the snapshot is preserved, the
  failure is reported instead of changes that could not be persisted, and the next successful run
  reports the recovery. A state file that cannot be written keeps the run red on every attempt.
- The feed is written before the snapshot: if a write fails halfway, the next run detects the same
  changes again and republishes them, instead of losing them.

## CLI

```bash
xpath-checker run [--sites-dir PATH] [--state-dir PATH] [--docs-dir PATH]
                  [--site SLUG ...] [--dry-run] [--no-notify]
                  [--notification-file PATH] [--fail-on new|any]
xpath-checker validate [--sites-dir PATH] [--fetch]
xpath-checker notify-send PATH
xpath-checker notify-test [--title TEXT] [--message TEXT] [--url URL]
xpath-checker init SLUG --url URL [--sites-dir PATH] [--force]
```

- `run` — check all configured sites once.
- `validate` — check the configuration files only; with `--fetch`, also fetch every page and report
  how many items each watch matches.
- `notify-send` — send a summary staged by `run --notification-file`, then delete the file; does
  nothing when the file does not exist.
- `notify-test` — send one Pushover message to verify credentials and connectivity; exits non-zero
  when the secrets are missing or Pushover rejects the message.
- `init` — write a commented starter configuration file.
- `--dry-run` — fetch and diff, print the result, write nothing, notify nobody.
- `--site` — restrict a run to specific slugs (repeatable).
- `--notification-file` — stage the Pushover summary in a file instead of sending it.
- `--fail-on` — `new` (default) exits 1 only for sites that start failing; `any` for every
  failing site, so a permanently broken site keeps the run red.
- Sites on the same host are fetched at least one second apart; different hosts are not delayed.

### Environment variables

| Variable         | Used for                                                            |
| ---------------- | ------------------------------------------------------------------- |
| `PUSHOVER_TOKEN` | Pushover application API token                                      |
| `PUSHOVER_USER`  | Pushover user (or group) key                                        |
| `FEED_INDEX_URL` | Link attached to Pushover messages, usually your Pages landing page |

## Troubleshooting

**`matched 0 elements`** — the selector no longer matches. Common causes: the site changed its
markup, the content is rendered by JavaScript, a bot check returned a different page, or the page
now needs a different path. Run `xpath-checker validate --fetch` to reproduce, then inspect the page
in a browser.

**`item count dropped from 12 to 3`** — the plausibility guard refused the snapshot, because such a
jump usually means a broken selector, not twelve deleted articles. Check the page with
`xpath-checker validate --fetch`. If the drop is real, raise `max_drop_ratio` for that watch (or
delete `state/<slug>.json` to re-baseline).

**Garbled text in the feed (`Ã¼` instead of `ü`)** — the page declares a charset that does not match
its bytes. The tool prefers the HTTP header, then `<meta charset>`, then UTF-8, then Windows-1252;
if all of that guesses wrong, the page needs a fix on the site's side.

**A page needs JavaScript** — out of scope by design (see
[the ADR](./docs/adr/0003-static-http-only.md)). Look for an API or an existing feed to watch.

**A page sits behind a WAF or blocks the runner** — many sites publish their own RSS feed
(`/feed/` on WordPress, `/rss.xml`, `/atom.xml`). Watching that feed is both more stable than
scraping markup and often the only path that is not blocked; point `url` at it and select `//item`.

**Sudden flood of added/removed items** — you changed `xpath` or `id_xpath`, or the site switched to
a different identifier (new URL scheme, cache-busting ids). To restart cleanly, delete
`state/<slug>.json`: the next run becomes the new baseline and reports no changes.

**Renaming `sites/<slug>.yml`** resets that site: the slug names its snapshot and feed, so a rename
starts from a fresh baseline.

**`cannot read state`** — the state file is unreadable (often merge conflict markers or truncated
JSON). It is left untouched so a fixable baseline is not destroyed; repair it or delete
`state/<slug>.json` to start from a fresh baseline.

**`HTTP 429` or repeated `HTTP 5xx`** — the site is rate-limiting or unavailable. The tool waits for
`Retry-After` when the server sends it (seconds or an HTTP-date), retries twice, and only then fails
the site. The error names
the responding server (`HTTP 503 from myracloud`), which usually identifies a WAF/CDN in front of the
page — in that case the block is aimed at the runner's IP range, not at the request. If that happens
regularly, lower the schedule frequency, watch an official feed of the site, or run the tool on a
runner that is not blocked.

**Nothing arrives on my phone** — check `PUSHOVER_TOKEN`/`PUSHOVER_USER`, check that the change was
*reportable* (removals are not by default), and look at the run log for the
`skipping Pushover notification` notice.

**A watch returns hundreds of items** — that is fine, but every run compares all of them. Split the
page into several watches if you only care about parts of it.

## Development

```bash
pip install -e ".[dev]" -c constraints.txt
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

Dependencies are pinned in [`constraints.txt`](./constraints.txt); the workflows install with
`pip install . -c constraints.txt` so a scheduled run cannot drift with a new upstream release.
After changing `pyproject.toml`, regenerate the file as described in its header comment.

Design notes worth reading before changing behaviour:

- [`GLOSSARY.md`](./GLOSSARY.md) — the vocabulary (site, watch, item, snapshot, change, baseline,
  feed).
- [`docs/adr/`](./docs/adr) — why items are tracked individually, why snapshots and feeds are
  committed, why there is no headless browser, and why implausible snapshots are refused.

## License

MIT, see [LICENSE](./LICENSE).