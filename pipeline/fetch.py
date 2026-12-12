"""FishSlayer 3.0 - step 1: pull raw data from MN DNR LakeFinder (no FOIA needed).

Sources (public JSON endpoints behind https://www.dnr.state.mn.us/lakefind/):
  * search.cgi   - every lake in a county: id (DOW), name, lat/lon, morphology,
                   resource flags (has survey?), special regs, invasive species.
  * detail.cgi   - per lake: every fish survey (catch/CPUE by gear, fish counts
                   by inch), plus MPCA Secchi (water clarity) readings.

Output (cached, so re-runs are incremental):
  data/raw/lakes/county_XX.json
  data/raw/surveys/<DOW>.json

Usage:
  py pipeline/fetch.py                 # fetch anything not yet cached
  py pipeline/fetch.py --max-age 90    # also re-fetch files older than 90 days
  py pipeline/fetch.py --counties 29,11  # limit to counties (testing)
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
BASE = "https://maps.dnr.state.mn.us/cgi-bin/lakefinder"
UA = "Mozilla/5.0 (FishSlayer personal lake research script)"


def get_json(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # network hiccup / throttling -> back off
            if i == tries - 1:
                raise
            time.sleep(2 ** i * 2)


def stale(path, max_age_days):
    if not os.path.exists(path):
        return True
    if max_age_days is None:
        return False
    return (time.time() - os.path.getmtime(path)) > max_age_days * 86400


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def fetch_counties(counties, max_age):
    os.makedirs(os.path.join(RAW, "lakes"), exist_ok=True)
    lakes = {}
    for c in counties:
        path = os.path.join(RAW, "lakes", "county_%02d.json" % c)
        if stale(path, max_age):
            data = get_json("%s/search.cgi?context=desktop&county=%d" % (BASE, c))
            save(path, data)
            time.sleep(0.5)
        with open(path, encoding="utf-8") as f:
            for lk in (json.load(f) or {}).get("results") or []:
                lakes[lk["id"]] = lk
        print("county %02d: %d lakes so far" % (c, len(lakes)), flush=True)
    return lakes


def fetch_survey(dow, max_age):
    path = os.path.join(RAW, "surveys", "%s.json" % dow)
    if not stale(path, max_age):
        return "cached"
    data = get_json("%s/detail.cgi?type=lake_survey&id=%s" % (BASE, dow))
    save(path, data)
    time.sleep(0.4)  # be polite to the DNR server
    return "fetched"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age", type=float, default=None,
                    help="re-fetch cached files older than N days")
    ap.add_argument("--counties", default="",
                    help="comma list of county ids (1-87); default all")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()

    counties = [int(x) for x in a.counties.split(",") if x] or list(range(1, 88))
    lakes = fetch_counties(counties, a.max_age)
    surveyed = sorted(k for k, v in lakes.items()
                      if v.get("resources", {}).get("lakeSurvey"))
    print("%d lakes, %d with fish surveys" % (len(lakes), len(surveyed)), flush=True)

    os.makedirs(os.path.join(RAW, "surveys"), exist_ok=True)
    done = fails = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fetch_survey, d, a.max_age): d for d in surveyed}
        for fut in futs:
            try:
                fut.result()
            except Exception as e:
                fails += 1
                print("FAIL %s: %s" % (futs[fut], e), file=sys.stderr, flush=True)
            done += 1
            if done % 200 == 0:
                print("surveys %d/%d (fails %d)" % (done, len(surveyed), fails), flush=True)
    print("done: %d surveys, %d failures" % (done, fails), flush=True)


if __name__ == "__main__":
    main()
