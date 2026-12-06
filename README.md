# deal-hunter

The best deals on the internet are mistakes — a $2,280 laptop listed at $86 — and they're fixed within the hour. I kept reading about them the next day, in past tense. So I built a poller that watches the deal feeds every few minutes and queues anything that smells like a genuine glitch for a human to verify. It never buys anything. It just makes sure I hear about it while the price is still wrong.

A small, dependency-free poller that watches public deal feeds for
**pricing errors** — the decimal slips and mispriced listings that
retailers usually fix within the hour — and records candidates for
later verification.

It only detects and records. It never adds anything to a cart and
never places an order.

## How it works

Every 3 minutes it fetches a set of RSS feeds (deal aggregators and
deal-forum search feeds), parses the items, and keeps the ones whose
titles look like a genuine pricing error at a tracked retailer:

- the title names a tracked store, **and**
- it contains a glitch signal — phrases like "price error",
  "price mistake", "pricing error", "misprice", "glitch" — or a
  discount of 90% off or more.

Tracked by default:

- **Big-box / general:** Walmart, Amazon, Costco, Sam's Club,
  Home Depot, Lowe's, Kohl's, Macy's
- **Electronics:** Best Buy, Newegg, B&H
- **Office / home:** Staples, Office Depot, Wayfair, Overstock
- **Brands selling direct:** HP, Dell, Lenovo, Samsung, Microsoft

Because names are matched anywhere in the title, brand names also
match that brand's products at other stores. Retailers are checked
before brands, so "Samsung TV at Best Buy" is tagged Best Buy.

Matching items are appended as JSON lines to `queue.jsonl` next to
the script. Everything the poller has ever seen is remembered in
`state.json`, so each item is queued at most once.

**First run:** each feed is baselined on its first successful fetch —
its current items are recorded as seen and nothing is queued. Only
items that appear *after* that can be queued. This avoids a flood of
stale alerts on install, and it also covers a feed that was down at
install or is added to `FEEDS` later.

## Output

`queue.jsonl`, one JSON object per line:

```json
{"ts": "2026-01-01T12:00:00+00:00", "source": "slickdeals-glitch", "store": "HP", "title": "...", "link": "https://..."}
```

Consume it however you like — a script, a chat bot, a cron job.
Verifying a candidate (checking the retailer's own listing to see
whether the price is real and purchasable) is intentionally left to
whatever consumes the queue.

## Install

Requires Python 3.9+ (standard library only).

```sh
git clone <this repo> ~/deal-hunter
python3 ~/deal-hunter/deal_hunter.py   # run it directly, or:
```

As a systemd **user** service:

```sh
mkdir -p ~/.config/systemd/user
cp deal-hunter.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now deal-hunter
loginctl enable-linger "$USER"   # keep it running while logged out
journalctl --user -u deal-hunter -f
```

## Configuration

Everything is at the top of `deal_hunter.py`:

- `FEEDS` — (name, URL) pairs to poll.
- `STORE_PATTERNS` — store names to match, as regexes, checked in
  order; the first match names the store.
- `GLITCH_WORDS` / `BIG_OFF` — the glitch signals; `BIG_OFF` matches
  the "NN% off" figure and the threshold is 90.
- `POLL_SECONDS` — poll interval (default 180). Be polite: these are
  other people's servers.

## Notes

- Feed items are deduplicated by GUID/link across all feeds.
- A feed that fails to load is logged and skipped; the loop keeps
  running.
- Retailers can and do cancel pricing-error orders, including after
  confirmation. A queued candidate is a lead, not a guarantee.
