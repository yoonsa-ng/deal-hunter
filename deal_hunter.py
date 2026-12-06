#!/usr/bin/env python3
"""Deal hunter: polls glitch-deal feeds every ~3 minutes and queues
candidate pricing errors for later verification. Each feed's first
successful fetch marks its current items as seen (baseline) and queues
nothing."""
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, "state.json")
QUEUE = os.path.join(BASE, "queue.jsonl")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15")
POLL_SECONDS = 180

FEEDS = [
    ("glitchndealz", "https://glitchndealz.com/feed/"),
    ("slickdeals-frontpage",
     "https://slickdeals.net/newsearch.php?mode=frontpage&searcharea=deals&searchin=first&rss=1"),
    ("slickdeals-price-mistake",
     "https://slickdeals.net/newsearch.php?searchin=first&searcharea=deals&q=%22price+mistake%22&rss=1"),
    ("slickdeals-price-error",
     "https://slickdeals.net/newsearch.php?searchin=first&searcharea=deals&q=%22price+error%22&rss=1"),
    ("slickdeals-glitch",
     "https://slickdeals.net/newsearch.php?searchin=first&searcharea=deals&q=glitch&rss=1"),
]

# Checked in order; the first match names the store. Retailers come
# before brands that also sell direct, so "Samsung TV at Best Buy" is
# tagged Best Buy. Apostrophes may be straight, curly or missing.
STORE_PATTERNS = {
    # Big-box / general
    "Walmart": re.compile(r"\bwalmart\b", re.I),
    "Amazon": re.compile(r"\bamazon\b", re.I),
    "Target": re.compile(r"\btarget\b", re.I),
    "Costco": re.compile(r"\bcostco\b", re.I),
    "Sam's Club": re.compile(r"\bsam['’]?s\s?club\b", re.I),
    "Home Depot": re.compile(r"\bhome\s?depot\b", re.I),
    "Lowe's": re.compile(r"\blowe['’]?s\b", re.I),
    "Kohl's": re.compile(r"\bkohl['’]?s\b", re.I),
    "Macy's": re.compile(r"\bmacy['’]?s\b", re.I),
    # Electronics retailers
    "Best Buy": re.compile(r"\bbest\s?buy\b", re.I),
    "Newegg": re.compile(r"\bnewegg\b", re.I),
    "B&H": re.compile(r"\bb\s?(?:&|&amp;)\s?h\b", re.I),
    # Office / home
    "Staples": re.compile(r"\bstaples\b", re.I),
    "Office Depot": re.compile(r"\boffice\s?depot\b", re.I),
    "Wayfair": re.compile(r"\bwayfair\b", re.I),
    "Overstock": re.compile(r"\boverstock\b", re.I),
    # Brands that sell direct
    "HP": re.compile(r"\bhp\b", re.I),
    "Dell": re.compile(r"\bdell\b", re.I),
    "Lenovo": re.compile(r"\blenovo\b", re.I),
    "Samsung": re.compile(r"\bsamsung\b", re.I),
    "Microsoft": re.compile(r"\bmicrosoft\b", re.I),
}
GLITCH_WORDS = re.compile(
    r"price\s+(error|mistake|glitch)|pricing\s+error|mispric|glitch", re.I)
BIG_OFF = re.compile(r"(\d{2,3})\s?%\s*off", re.I)


def log(msg):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{ts} {msg}", flush=True)


def local(tag):
    return tag.rsplit("}", 1)[-1]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def parse_items(data):
    """Yield (item_id, title, link) from RSS 2.0 or Atom bytes."""
    root = ET.fromstring(data)
    items = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        title = link = iid = ""
        for child in el:
            name = local(child.tag)
            if name == "title":
                title = (child.text or "").strip()
            elif name == "link":
                if child.text and child.text.strip():
                    link = child.text.strip()
                elif child.get("href"):
                    link = child.get("href")
            elif name in ("guid", "id"):
                iid = (child.text or "").strip()
        if title and link:
            items.append((iid or link, title, link))
    return items


def classify(title):
    store = None
    for name, pat in STORE_PATTERNS.items():
        if pat.search(title):
            store = name
            break
    if not store:
        return None
    if GLITCH_WORDS.search(title):
        return store
    m = BIG_OFF.search(title)
    if m and int(m.group(1)) >= 90:
        return store
    return None


def load_state():
    try:
        with open(STATE) as f:
            state = json.load(f)
    except Exception:
        return {"seen": [], "baselined": []}
    if "baselined" not in state:
        # State from an older version: every feed already ran under the
        # global baseline, so treat the configured feeds as baselined.
        state["baselined"] = [name for name, _ in FEEDS]
    return state


def save_state(seen, baselined):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"seen": seen[-3000:], "baselined": sorted(baselined)}, f)
    os.replace(tmp, STATE)


def cycle():
    """Poll every feed once. A feed is baselined on its first successful
    fetch: its current items are marked seen and nothing is queued, so a
    feed that was down at install (or is newly added) never floods the
    queue with its backlog when it comes up."""
    state = load_state()
    seen = list(state["seen"])
    seen_set = set(seen)
    baselined = set(state["baselined"])
    new_seen = []
    newly_baselined = []
    queued = 0
    for name, url in FEEDS:
        try:
            data = fetch(url)
            items = parse_items(data)
        except Exception as e:
            log(f"feed {name} failed: {e}")
            continue
        baseline = name not in baselined
        for iid, title, link in items:
            if iid in seen_set:
                continue
            seen_set.add(iid)
            new_seen.append(iid)
            if baseline:
                continue
            store = classify(title)
            if store:
                rec = {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "source": name,
                    "store": store,
                    "title": title,
                    "link": link,
                }
                with open(QUEUE, "a") as f:
                    f.write(json.dumps(rec) + "\n")
                queued += 1
                log(f"queued [{store}] {title[:90]}")
        if baseline:
            baselined.add(name)
            newly_baselined.append(name)
            log(f"feed {name}: baselined {len(items)} items, queued nothing")
    if new_seen or newly_baselined:
        save_state(seen + new_seen, baselined)
    return queued, len(new_seen)


def main():
    while True:
        try:
            queued, fresh = cycle()
            if queued or fresh:
                log(f"cycle done: {fresh} new items, {queued} queued")
        except Exception as e:
            log(f"cycle error: {e}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
