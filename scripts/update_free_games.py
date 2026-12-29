#!/usr/bin/env python3
"""Add new free-to-keep Steam games from the LootScraper feed to free_games_log.md.

Exits non-zero if the feed can't be fetched or doesn't look as expected, so that
a broken feed is not mistaken for "no new games". An empty feed is normal.
"""

import argparse
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path

FEED_URL = "https://feed.eikowagenknecht.com/lootscraper_steam_game.xml"
LOG_PATH = Path(__file__).resolve().parent.parent / "free_games_log.md"
HEADER = "# Free Steam Games Log"

ATOM = "{http://www.w3.org/2005/Atom}"
XHTML = "{http://www.w3.org/1999/xhtml}"
TITLE_RE = re.compile(r"^Steam \(Game, PC\) - (.+)$")
STORE_RE = re.compile(r"^https://store\.steampowered\.com/\S+$")
APP_RE = re.compile(r"store\.steampowered\.com/app/(\d+)")

# The same offer can reappear with a slightly different start date. A game that is
# given away again later than this counts as new.
SAME_OFFER_DAYS = 7


def clean(text):
    """Collapse whitespace so feed text can't break the Markdown layout."""
    return " ".join((text or "").split())


def game_key(url):
    app = APP_RE.search(url)
    return app.group(1) if app else url.rstrip("/")


def parse_entry(entry):
    raw_title = clean(entry.findtext(f"{ATOM}title"))
    title = TITLE_RE.match(raw_title)
    if not title:
        raise ValueError(f"unexpected entry title: {raw_title!r}")

    link = entry.find(f"{ATOM}link")
    url = clean(link.get("href")) if link is not None else ""
    if not STORE_RE.match(url):
        raise ValueError(f"no Steam store link for {raw_title!r}: {url!r}")

    fields = {}
    for item in entry.iter(f"{XHTML}li"):
        label = item.find(f"{XHTML}b")
        if label is None:
            continue
        value = (label.tail or "") + "".join(
            "".join(child.itertext()) + (child.tail or "")
            for child in item if child is not label
        )
        fields[clean(label.text).rstrip(":")] = clean(value)

    app = APP_RE.search(url)
    if app:
        url = f"https://store.steampowered.com/app/{app.group(1)}"

    start = fields.get("Offer valid from", "")
    seen = start or clean(entry.findtext(f"{ATOM}published"))
    try:
        day = date.fromisoformat(seen[:10])
    except ValueError:
        day = datetime.now(timezone.utc).date()

    return {"title": title.group(1), "url": url, "day": day, "fields": fields}


def parse_feed(data):
    root = ET.fromstring(data)
    if root.tag != f"{ATOM}feed":
        raise ValueError(f"not an Atom feed: {root.tag}")
    return [parse_entry(entry) for entry in root.findall(f"{ATOM}entry")]


def logged_offers(log):
    """Return (game key, date heading) for every game already in the log."""
    offers, day = [], None
    for line in log.splitlines():
        heading = re.match(r"^## (\d{4}-\d{2}-\d{2})", line)
        if heading:
            day = date.fromisoformat(heading.group(1))
        store = re.match(r"^\s*- Steam Store: (\S+)", line)
        if store and day:
            offers.append((game_key(store.group(1)), day))
    return offers


def new_games(games, log):
    offers = logged_offers(log)
    fresh = []
    for game in sorted(games, key=lambda g: g["day"], reverse=True):
        key = game_key(game["url"])
        if any(k == key and abs((game["day"] - d).days) <= SAME_OFFER_DAYS
               for k, d in offers):
            continue
        offers.append((key, game["day"]))
        fresh.append(game)
    return fresh


def format_game(game):
    fields = game["fields"]
    lines = [f"- **{game['title']}**"]
    if fields.get("Release date"):
        lines.append(f"  - Release Date: {fields['Release date']}")
    lines.append(f"  - Steam Store: {game['url']}")
    start, end = fields.get("Offer valid from"), fields.get("Offer valid to")
    if start or end:
        lines.append(f"  - Offer Valid: {start or '?'} – {end or '?'}")
    if fields.get("Description"):
        lines.append(f"  - Description: {fields['Description']}")
    if fields.get("Genres"):
        lines.append(f"  - Genre: {fields['Genres']}")
    return "\n".join(lines) + "\n"


def add_to_log(log, games):
    """Insert games under their date headings, keeping the newest date first."""
    if not log.startswith(HEADER):
        raise ValueError(f"log does not start with {HEADER!r}")
    head, *sections = re.split(r"(?m)^(?=## )", log)
    by_day = {}
    for section in sections:
        heading, _, body = section.partition("\n")
        by_day[heading[3:].strip()] = body.strip("\n") + "\n"
    added = {}
    for game in games:
        added.setdefault(game["day"].isoformat(), []).append(format_game(game))
    for day, entries in added.items():
        old = by_day.get(day)
        by_day[day] = "\n".join(entries + ([old] if old else []))
    body = "\n".join(f"## {day}\n\n{by_day[day]}" for day in sorted(by_day, reverse=True))
    return f"{head.rstrip()}\n\n{body}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--feed", default=FEED_URL, help="feed URL")
    parser.add_argument("--log", type=Path, default=LOG_PATH, help="log file")
    args = parser.parse_args()

    request = urllib.request.Request(args.feed, headers={"User-Agent": "free-games-log"})
    with urllib.request.urlopen(request, timeout=60) as response:
        games = parse_feed(response.read())

    log = args.log.read_text(encoding="utf-8")
    fresh = new_games(games, log)
    if fresh:
        args.log.write_text(add_to_log(log, fresh), encoding="utf-8")
    print(f"{len(games)} in feed, {len(fresh)} new")
    for game in fresh:
        print(f"  {game['title']}")


if __name__ == "__main__":
    sys.exit(main())
