"""FishSlayer 3.0 - step 2: turn cached DNR JSON into tidy tables + use-case scores.

Reads  data/raw/lakes/*.json, data/raw/surveys/*.json   (from fetch.py)
Writes data/out/lakes_scored.csv   one row per lake, metrics + 4 use-case scores (Tableau-ready)
       data/out/catch.csv          survey x species x gear CPUE (long)
       data/out/lengths.csv        survey x species x inch count (long)
       data/out/lakes.json         compact file for the web map

Stdlib only (works on the Python 3.7 already installed).
Tweak thresholds / weights in CONFIG below.
"""
import csv
import glob
import json
import os
import re
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "out")

CONFIG = {
    "window_years": 12,        # surveys newer than this feed the metrics
    "secchi_years": 15,        # Secchi readings newer than this
    "secchi_zero_ft": 6.0,     # clarity score 0 at/below this
    "secchi_full_ft": 15.0,    # clarity score 1 at/above this
}
THIS_YEAR = date.today().year

SHRINK = 5  # pseudo-count for small length samples
GILL = "Standard gill nets"
TRAP = "Standard trap nets"
EFISH = "Standard electrofishing"


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pct_rank(values):
    """Map {key: value or None} -> {key: 0..100 percentile among non-null, >0 values}.
    Zeros get 0, None stays None."""
    pos = sorted(v for v in values.values() if v is not None and v > 0)
    n = len(pos)
    out = {}
    import bisect
    for k, v in values.items():
        if v is None:
            out[k] = None
        elif v <= 0 or n == 0:
            out[k] = 0.0
        else:
            lo = bisect.bisect_left(pos, v)
            hi = bisect.bisect_right(pos, v)
            out[k] = 100.0 * ((lo + hi) / 2.0 + 0.5) / n
    return out


def load_lakes():
    lakes = {}
    for f in glob.glob(os.path.join(RAW, "lakes", "county_*.json")):
        with open(f, encoding="utf-8") as fh:
            for lk in (json.load(fh) or {}).get("results") or []:
                lakes[lk["id"]] = lk
    return lakes


class SpeciesAgg:
    """Pools length frequencies and CPUE for one species across the window."""

    def __init__(self):
        self.len_counts = {}   # inch -> count (pooled)
        self.len_surveys = 0
        self.cpue = {}         # gear -> most recent CPUE
        self.cpue_date = {}
        self.max_len = 0
        self.seen = False

    def measured(self):
        return sum(self.len_counts.values())

    def share_ge(self, inch, shrink=0):
        """Share of measured fish >= inch. shrink>0 pulls small samples toward 0
        (n_ge / (measured + shrink)) so one lucky fish doesn't top the rankings."""
        m = self.measured()
        if not m:
            return None
        return sum(c for i, c in self.len_counts.items() if i >= inch) / float(m + shrink)

    def n_ge(self, inch):
        return sum(c for i, c in self.len_counts.items() if i >= inch)

    def per_net_ge(self, gear, inch):
        """Fish >= inch per net = CPUE(gear) x share >= inch."""
        c = self.cpue.get(gear)
        s = self.share_ge(inch, shrink=SHRINK)
        if c is None:
            return None
        return c * (s or 0.0)

    def best_cpue(self):
        return max(self.cpue.values()) if self.cpue else None


# Dark house spearing legality, per the 2026 MN Fishing Regulations (pp. 66-81):
# only Baby Lake (Cass) is closed to dark house spearing statewide; WI and IA border
# waters prohibit spearing game fish. Lakes closed to fishing or with pike
# catch-and-release only are picked up from LakeFinder special regs below.
SPEAR_CLOSED = {
    "11028300": "Closed to dark house spearing (state rule)",
    "25000100": "WI border water: spearing game fish prohibited",
    "82000100": "WI border water: spearing game fish prohibited",
}


def spear_status(dow, regs):
    """Return a reason string if dark house pike spearing is not allowed, else None."""
    if dow in SPEAR_CLOSED:
        return SPEAR_CLOSED[dow]
    for x in regs:
        for rg in (x.get("regs") or []) if isinstance(x, dict) else []:
            if x.get("location"):        # reg covers only part of the water body
                continue
            t = (rg.get("text") or "").strip()
            spp = " ".join(str(s) for s in (rg.get("species") or []) if s).lower()
            if re.search(r"dark ?house spearing (is )?(prohibited|closed)|spearing (is )?prohibited", t, re.I):
                return t
            if re.match(r"closed to (all )?fishing\.?$", t, re.I):
                return "Closed to fishing"
            if "northern pike" in spp and re.match(r"catch-and-release only", t, re.I):
                return "Northern pike catch-and-release only (no speared pike)"
    return None


def summarize_lake(dow, detail, catch_rows, len_rows):
    cutoff = THIS_YEAR - CONFIG["window_years"]
    surveys = sorted(detail.get("surveys", []), key=lambda s: s.get("surveyDate", ""))
    sp = {}
    n_window = 0
    last_date = None
    for s in surveys:
        sd = s.get("surveyDate", "")
        sid = s.get("surveyID")
        yr = int(sd[:4]) if sd[:4].isdigit() else 0
        for c in s.get("fishCatchSummaries", []):
            catch_rows.append([dow, sid, sd, s.get("surveyType"), s.get("surveySubType"),
                               c.get("species"), c.get("gear"), c.get("gearCount"),
                               c.get("totalCatch"), num(c.get("CPUE")),
                               num(c.get("averageWeight"))])
        for code, L in (s.get("lengths") or {}).items():
            for inch, cnt in L.get("fishCount", []):
                len_rows.append([dow, sid, sd, code, inch, cnt])
        if yr < cutoff:
            continue
        n_window += 1
        last_date = sd
        for c in s.get("fishCatchSummaries", []):
            a = sp.setdefault(c.get("species"), SpeciesAgg())
            a.seen = True
            v = num(c.get("CPUE"))
            if v is not None:
                a.cpue[c.get("gear")] = v  # surveys sorted oldest->newest: keeps newest
                a.cpue_date[c.get("gear")] = sd
        for code, L in (s.get("lengths") or {}).items():
            a = sp.setdefault(code, SpeciesAgg())
            a.seen = True
            a.len_surveys += 1
            for inch, cnt in L.get("fishCount", []):
                a.len_counts[inch] = a.len_counts.get(inch, 0) + cnt
                a.max_len = max(a.max_len, inch)

    # Secchi (MPCA readings carried in LakeFinder), recent window, feet
    sc_cut = THIS_YEAR - CONFIG["secchi_years"]
    readings = []
    for d, v in detail.get("waterClarity") or []:
        try:
            if int(d[-4:]) >= sc_cut and num(v) is not None:
                readings.append(num(v))
        except ValueError:
            pass
    secchi = sum(readings) / len(readings) if readings else num(detail.get("averageWaterClarity"))
    return sp, n_window, last_date, secchi, len(readings)


def clarity_score(ft):
    if ft is None:
        return None
    z, f = CONFIG["secchi_zero_ft"], CONFIG["secchi_full_ft"]
    return max(0.0, min(1.0, (ft - z) / (f - z)))


def r(x, d=2):
    return None if x is None else round(x, d)


STOCK_GROUPS = {"Walleye": "walleye", "Muskellunge": "muskie",
                "Tiger Muskellunge": "muskie", "Lake Trout": "laketrout"}


def load_stocking():
    """dow -> group -> list of (year, lbs, number), from stocking.py output."""
    path = os.path.join(OUT, "stocking.csv")
    st = {}
    if not os.path.exists(path):
        print("no stocking.csv - run pipeline/stocking.py first (stocking metrics left blank)")
        return st
    with open(path, encoding="utf-8") as f:
        for x in csv.DictReader(f):
            grp = STOCK_GROUPS.get(x["species"])
            if grp:
                st.setdefault(x["dow"], {}).setdefault(grp, []).append(
                    (int(x["year"]), float(x["lbs"] or 0), int(x["number"] or 0)))
    return st


def stock_summary(recs, acres, years):
    """Pounds stocked per acre over the last `years` years, # of years stocked, last year."""
    if not recs:
        return None, 0, None
    cut = THIS_YEAR - years
    recent = [x for x in recs if x[0] >= cut]
    lbs = sum(x[1] for x in recent)
    per_ac = lbs / acres if acres else None
    return per_ac, len({x[0] for x in recent}), max(x[0] for x in recs)


def main():
    os.makedirs(OUT, exist_ok=True)
    lakes = load_lakes()
    stocking = load_stocking()
    catch_rows, len_rows, rows = [], [], []

    for f in sorted(glob.glob(os.path.join(RAW, "surveys", "*.json"))):
        dow = os.path.basename(f)[:-5]
        with open(f, encoding="utf-8") as fh:
            detail = (json.load(fh) or {}).get("result") or {}
        meta = lakes.get(dow, {})
        sp, n_window, last_date, secchi, n_secchi = summarize_lake(dow, detail, catch_rows, len_rows)
        g = lambda code: sp.get(code, SpeciesAgg())
        nop, mue, tme, smb = g("NOP"), g("MUE"), g("TME"), g("SMB")
        lmb = g("LMB")
        lmb17_net = [x for x in (lmb.per_net_ge(GILL, 17), lmb.per_net_ge(TRAP, 17)) if x is not None]
        smb17_net = [x for x in (smb.per_net_ge(GILL, 17), smb.per_net_ge(TRAP, 17)) if x is not None]
        blc, blg, yep, wae = g("BLC"), g("BLG"), g("YEP"), g("WAE")
        species_txt = ",".join(meta.get("fishSpecies") or []).lower()
        muskie_present = mue.seen or tme.seen or "muskellunge" in species_txt
        pt = (meta.get("point") or {}).get("epsg:4326") or [None, None]
        regs = meta.get("specialFishingRegs") or []
        reg_parts = []
        for x in regs:
            for rg in (x.get("regs") or []) if isinstance(x, dict) else []:
                spp = "/".join(str(s) for s in (rg.get("species") or []) if s)
                reg_parts.append(("%s: %s" % (spp, rg.get("text", ""))).strip(": "))
        regs_txt = " | ".join(dict.fromkeys(reg_parts))
        spear_ban = spear_status(dow, regs)
        lat = g("LAT")
        st = stocking.get(dow, {})
        acres = num(detail.get("areaAcres"))
        wae_st = stock_summary(st.get("walleye"), acres, 6)
        mue_st = stock_summary(st.get("muskie"), acres, 10)
        lat_st = stock_summary(st.get("laketrout"), acres, 10)
        muskie_present = muskie_present or mue_st[2] is not None
        laketrout_present = lat.seen or "lake trout" in species_txt or lat_st[2] is not None
        nsv = max(n_window, 1)
        mue_all = SpeciesAgg()
        for a in (mue, tme):
            for i, c in a.len_counts.items():
                mue_all.len_counts[i] = mue_all.len_counts.get(i, 0) + c
            mue_all.max_len = max(mue_all.max_len, a.max_len)

        rows.append({
            "dow": dow,
            "name": detail.get("lakeName") or meta.get("name"),
            "county": detail.get("county") or meta.get("county"),
            "town": meta.get("nearest_town"),
            "lat": pt[1], "lon": pt[0],
            "acres": num(detail.get("areaAcres")),
            "max_depth_ft": num(detail.get("maxDepthFeet")),
            "littoral_acres": num(detail.get("littoralAcres")),
            "public_access": bool((meta.get("resources") or {}).get("waterAccess")),
            "invasives": ", ".join(meta.get("invasiveSpecies") or []),
            "special_regs": regs_txt,
            "spear_ok": spear_ban is None,
            "spear_note": spear_ban or "",
            "surveys_in_window": n_window,
            "last_survey": last_date,
            "secchi_ft": r(secchi, 1),
            "secchi_n": n_secchi,
            # pike
            "pike_gn_cpue": r(nop.cpue.get(GILL)),
            "pike_measured": nop.measured(),
            "pike_pct28": r(nop.share_ge(28), 3),
            "pike_pct30": r(nop.share_ge(30), 3),
            "pike_pct34": r(nop.share_ge(34), 3),
            "pike28_per_gn": r(nop.per_net_ge(GILL, 28), 3),
            "pike30_per_gn": r(nop.per_net_ge(GILL, 30), 3),
            "pike_max_in": nop.max_len or None,
            "pike34_adj": r(nop.share_ge(34, shrink=SHRINK), 3),
            # muskie
            "muskie_present": muskie_present,
            "muskie_max_in": mue_all.max_len or None,
            "muskie_n40": mue_all.n_ge(40),
            "muskie40_per_survey": r(mue_all.n_ge(40) / float(nsv), 2),
            "muskie48_per_survey": r(mue_all.n_ge(48) / float(nsv), 2),
            "muskie_stock_last": mue_st[2],
            # smallmouth
            "smb_cpue_best": r(smb.best_cpue()),
            "smb_pct17": r(smb.share_ge(17), 3),
            "smb_pct19": r(smb.share_ge(19), 3),
            "smb17_per_hr": r(smb.per_net_ge(EFISH, 17), 3),
            "smb17_per_net": r(max(smb17_net), 3) if smb17_net else None,
            "smb18_adj": r(smb.share_ge(18, shrink=SHRINK), 3),
            "smb_max_in": smb.max_len or None,
            # largemouth: electrofishing (fish/hour) and nets (fish/net) are kept apart
            "lmb_ef_cpue": r(lmb.cpue.get(EFISH)),
            "lmb17_per_hr": r(lmb.per_net_ge(EFISH, 17), 3),
            "lmb17_per_net": r(sum(lmb17_net) / len(lmb17_net), 3) if lmb17_net else None,
            "lmb_pct15": r(lmb.share_ge(15), 3),
            "lmb_pct17": r(lmb.share_ge(17), 3),
            "lmb18_adj": r(lmb.share_ge(18, shrink=SHRINK), 3),
            "lmb_max_in": lmb.max_len or None,
            # crappie
            "crappie_tn_cpue": r(blc.cpue.get(TRAP)),
            "crappie_pct10": r(blc.share_ge(10), 3),
            "crappie_pct12": r(blc.share_ge(12), 3),
            "crappie10_per_tn": r(blc.per_net_ge(TRAP, 10), 3),
            "crappie12_per_tn": r(blc.per_net_ge(TRAP, 12), 3),
            "crappie_max_in": blc.max_len or None,
            # panfish
            "bluegill_tn_cpue": r(blg.cpue.get(TRAP)),
            "bluegill_pct8": r(blg.share_ge(8), 3),
            "bluegill8_per_tn": r(blg.per_net_ge(TRAP, 8), 3),
            "perch_gn_cpue": r(yep.cpue.get(GILL)),
            "perch_pct10": r(yep.share_ge(10), 3),
            "perch10_per_gn": r(yep.per_net_ge(GILL, 10), 3),
            "perch_pct12": r(yep.share_ge(12), 3),
            "perch12_adj": r(yep.share_ge(12, shrink=SHRINK), 3),
            "perch_max_in": yep.max_len or None,
            "walleye_gn_cpue": r(wae.cpue.get(GILL)),
            "walleye_pct20": r(wae.share_ge(20), 3),
            "walleye_pct25": r(wae.share_ge(25), 3),
            "walleye25_adj": r(wae.share_ge(25, shrink=SHRINK), 3),
            "walleye20_per_gn": r(wae.per_net_ge(GILL, 20), 3),
            "walleye25_per_gn": r(wae.per_net_ge(GILL, 25), 3),
            "walleye18_per_gn": r(wae.per_net_ge(GILL, 18), 3),
            "walleye_max_in": wae.max_len or None,
            "walleye_stock_lbs_ac_6y": r(wae_st[0], 2),
            "walleye_stock_years_6y": wae_st[1],
            "walleye_stock_last": wae_st[2],
            # lake trout
            "laketrout_present": laketrout_present,
            "laketrout_cpue_best": r(lat.best_cpue()),
            "laketrout_pct24": r(lat.share_ge(24), 3),
            "laketrout24_adj": r(lat.share_ge(24, shrink=SHRINK), 3),
            "laketrout_max_in": lat.max_len or None,
            "laketrout_stock_last": lat_st[2],
        })

    score(rows)
    write_outputs(rows, catch_rows, len_rows)


def score(rows):
    by = lambda col: {x["dow"]: x[col] for x in rows}
    P = {c: pct_rank(by(c)) for c in [
        "pike30_per_gn", "pike34_adj", "pike28_per_gn", "smb17_per_hr", "smb17_per_net", "smb18_adj",
        "crappie_tn_cpue", "crappie10_per_tn", "crappie12_per_tn",
        "bluegill8_per_tn", "perch10_per_gn",
        "walleye_gn_cpue", "walleye18_per_gn", "walleye25_adj", "walleye_stock_lbs_ac_6y",
        "laketrout_cpue_best", "laketrout24_adj", "perch_gn_cpue", "perch12_adj",
        "walleye20_per_gn", "walleye25_per_gn", "lmb17_per_hr", "lmb17_per_net", "lmb18_adj"]}
    # muskie: biggest fish sampled + 40"/48" fish per survey (normalized for survey effort)
    mue_size = {x["dow"]: (x["muskie_max_in"] or 0) + 10 * x["muskie40_per_survey"]
                + 20 * x["muskie48_per_survey"] if x["muskie_present"] else None for x in rows}
    P["muskie"] = pct_rank(mue_size)

    for x in rows:
        k = x["dow"]
        v = lambda c: P[c].get(k) or 0.0
        # Ice spearing: big pike density + trophy share, gated by clarity
        cl = clarity_score(x["secchi_ft"])
        pike = 0.75 * v("pike30_per_gn") + 0.25 * v("pike34_adj")
        x["clarity_score"] = r(cl, 2)
        x["score_spearing"] = r(pike * (0.4 + 0.6 * cl) if cl is not None else pike * 0.4, 1) \
            if x["pike_gn_cpue"] is not None else None
        # Open water pike: same big-pike measure as spearing, no clarity factor
        x["score_open_pike"] = r(pike, 1) if x["pike_gn_cpue"] is not None else None
        # Open water walleye: size only (20"+ and 25"+ per net)
        x["score_open_walleye"] = r(0.5 * v("walleye20_per_gn") + 0.5 * v("walleye25_per_gn"), 1) \
            if x["walleye_gn_cpue"] is not None else None
        # Largemouth: 17"+ catch rate, ranked within its own gear (electrofishing first), + 18"+ share
        lm = "lmb17_per_hr" if x["lmb17_per_hr"] is not None else "lmb17_per_net"
        x["score_largemouth"] = r(0.75 * v(lm) + 0.25 * v("lmb18_adj"), 1) if x[lm] is not None else None
        # Summer hogs: muskie and/or smallmouth
        mu = (50 + 0.5 * v("muskie")) if x["muskie_present"] else 0.0
        # smallmouth: each gear ranked on its own scale (fish/hour vs fish/net)
        sg = "smb17_per_hr" if x["smb17_per_hr"] is not None else "smb17_per_net"
        sm = 0.75 * v(sg) + 0.25 * v("smb18_adj") if x[sg] is not None else 0.0
        hi, lo = max(mu, sm), min(mu, sm)
        x["score_muskie"] = r(mu, 1)
        x["score_smallmouth"] = r(sm, 1)
        x["score_summer_hogs"] = r(0.75 * hi + 0.25 * lo, 1)
        # Ice crappies: plentiful + big
        x["score_ice_crappie"] = r(0.35 * v("crappie_tn_cpue") + 0.45 * v("crappie10_per_tn")
                                   + 0.20 * v("crappie12_per_tn"), 1) \
            if x["crappie_tn_cpue"] is not None else None
        # Ice multispecies: big pike + good panfish (best two of three)
        pan = sorted([v("bluegill8_per_tn"), v("perch10_per_gn"), v("crappie10_per_tn")], reverse=True)
        x["score_panfish"] = r((pan[0] + pan[1]) / 2, 1)
        x["score_ice_multi"] = r(0.45 * v("pike28_per_gn") + 0.55 * x["score_panfish"], 1)
        # Ice walleye: numbers + 18"+ fish + trophy share
        # Ice walleye: survey (numbers, 18"+, trophy share) + recent stocking per acre
        x["score_ice_walleye"] = r(0.30 * v("walleye_gn_cpue") + 0.40 * v("walleye18_per_gn")
                                   + 0.15 * v("walleye25_adj") + 0.15 * v("walleye_stock_lbs_ac_6y"), 1) \
            if x["walleye_gn_cpue"] is not None else None
        # Ice jumbo perch: numbers + 10"+ per net + 12"+ share
        x["score_ice_perch"] = r(0.15 * v("perch_gn_cpue") + 0.50 * v("perch10_per_gn")
                                 + 0.35 * v("perch12_adj"), 1) \
            if x["perch_gn_cpue"] is not None else None
        # Ice lake trout: only lakes with lake trout (surveyed or stocked)
        # (stocking shown, not scored: the best lake trout lakes are naturally reproducing)
        if not x["laketrout_present"]:
            x["score_ice_laketrout"] = None
        elif x["laketrout_cpue_best"] is None:
            x["score_ice_laketrout"] = 20.0  # known lake trout water, no recent net data
        else:
            x["score_ice_laketrout"] = r(0.60 * v("laketrout_cpue_best") + 0.40 * v("laketrout24_adj"), 1)


def write_outputs(rows, catch_rows, len_rows):
    cols = list(rows[0].keys())
    with open(os.path.join(OUT, "lakes_scored.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(OUT, "catch.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dow", "survey_id", "survey_date", "survey_type", "survey_subtype",
                    "species", "gear", "gear_count", "total_catch", "cpue", "avg_weight_lb"])
        w.writerows(catch_rows)
    with open(os.path.join(OUT, "lengths.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dow", "survey_id", "survey_date", "species", "length_in", "count"])
        w.writerows(len_rows)
    # compact web file: only lakes with a location and some recent data
    keep = [k for k in cols if k not in ("secchi_n", "pike_measured")]
    web = [[x[k] for k in keep] for x in rows
           if x["lat"] is not None and (x["surveys_in_window"] > 0 or x["laketrout_present"])]
    payload = {"cols": keep, "rows": web, "built": date.today().isoformat(), "config": CONFIG}
    for path in (os.path.join(OUT, "lakes.json"), os.path.join(ROOT, "web", "lakes.json")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"))
    print("lakes: %d scored, %d in web file; catch rows %d; length rows %d"
          % (len(rows), len(web), len(catch_rows), len(len_rows)))


if __name__ == "__main__":
    main()
