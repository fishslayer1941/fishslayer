"""FishSlayer 3.0 - stocking: statewide DNR stocking reports, one page per year.

Source: https://www.dnr.state.mn.us/lakefind/showstocking.html?year=YYYY  (all counties, all species)
Cache : data/raw/stocking/YYYY.html   (past years never change; current/last year re-fetched)
Output: data/out/stocking.csv          dow, year, species, size, number, lbs, note

Usage:  py pipeline/stocking.py [--years 10]
"""
import argparse
import csv
import html
import os
import re
import time
import urllib.request
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "stocking")
OUT = os.path.join(ROOT, "data", "out")
URL = "https://www.dnr.state.mn.us/lakefind/showstocking.html?year=%d&county=&species="
UA = "Mozilla/5.0 (FishSlayer personal lake research script)"

LAKE_RE = re.compile(r"lake\.html\?id=(\d{8})")
FISH_RE = re.compile(r"^\s*(.+?) - ([\d,]+) (\w+) weighing ([\d,.]+) lbs\.?\s*(\d*)\s*$")


def fetch(year, force):
    path = os.path.join(RAW, "%d.html" % year)
    if force or not os.path.exists(path):
        req = urllib.request.Request(URL % year, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        with open(path, "wb") as f:
            f.write(data)
        time.sleep(1)
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def parse(year, page):
    rows = []
    dow = None
    # each lake / fish entry is separated by <br> or <p>
    for chunk in re.split(r"<br\s*/?>|</?p>", page):
        m = LAKE_RE.search(chunk)
        if m:
            dow = m.group(1)
            continue
        text = html.unescape(re.sub(r"<[^>]+>", " ", chunk)).replace("\xa0", " ")
        f = FISH_RE.match(text)
        if f and dow:
            rows.append([dow, year, f.group(1).strip(), f.group(3),
                         int(f.group(2).replace(",", "")),
                         float(f.group(4).replace(",", "")), f.group(5)])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=10)
    a = ap.parse_args()
    os.makedirs(RAW, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    this = date.today().year
    rows = []
    for y in range(this - a.years, this + 1):
        try:
            page = fetch(y, force=(y >= this - 1))
        except Exception as e:
            print("year %d: %s" % (y, e))
            continue
        got = parse(y, page)
        print("year %d: %d stocking records" % (y, len(got)))
        rows += got
    with open(os.path.join(OUT, "stocking.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dow", "year", "species", "size", "number", "lbs", "note"])
        w.writerows(rows)
    print("stocking.csv: %d rows" % len(rows))


if __name__ == "__main__":
    main()
