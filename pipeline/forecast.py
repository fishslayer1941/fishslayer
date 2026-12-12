"""Pull a 7-day weather forecast over a Minnesota grid from Open-Meteo (free, no key)
and write web/forecast.json for the FishSlayer page.

The page can't call outside APIs itself, so this snapshot ships with the page.
Re-run it (and republish) before a trip; the page shows when it was pulled.

Output: {pulled, step, lat0, lon0, nlat, nlon, t0, hours,
         p: [grid][hour] pressure hPa*10 (int),
         d: [grid][day] [tmin F, tmax F, wind max mph, precip in*100]}
"""
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "web", "forecast.json")
LAT0, LAT1, LON0, LON1, STEP = 43.5, 49.5, -97.5, -89.5, 0.5
API = "https://api.open-meteo.com/v1/forecast"


def grid():
    nlat = int(round((LAT1 - LAT0) / STEP)) + 1
    nlon = int(round((LON1 - LON0) / STEP)) + 1
    pts = [(round(LAT0 + i * STEP, 2), round(LON0 + j * STEP, 2)) for i in range(nlat) for j in range(nlon)]
    return nlat, nlon, pts


def fetch(pts):
    q = ("latitude=" + ",".join(str(a) for a, _ in pts) + "&longitude=" + ",".join(str(b) for _, b in pts)
         + "&hourly=pressure_msl&daily=temperature_2m_min,temperature_2m_max,wind_speed_10m_max,precipitation_sum"
         + "&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
         + "&timezone=America%2FChicago&forecast_days=7")
    req = urllib.request.Request(API + "?" + q, headers={"User-Agent": "fishslayer-forecast/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            return data if isinstance(data, list) else [data]
        except Exception as e:  # noqa: BLE001
            print("  retry", attempt + 1, e)
            time.sleep(3 * (attempt + 1))
    raise SystemExit("Open-Meteo request failed")


def main():
    nlat, nlon, pts = grid()
    P, D, t0, hours = [], [], None, None
    for k in range(0, len(pts), 50):
        for loc in fetch(pts[k:k + 50]):
            h, d = loc["hourly"], loc["daily"]
            if t0 is None:
                t0, hours = h["time"][0], len(h["time"])
            P.append([None if v is None else int(round(v * 10)) for v in h["pressure_msl"]])
            D.append([[None if v is None else round(v) for v in (a, b, c)] + [None if e is None else int(round(e * 100))]
                      for a, b, c, e in zip(d["temperature_2m_min"], d["temperature_2m_max"],
                                            d["wind_speed_10m_max"], d["precipitation_sum"])])
        time.sleep(1)
    out = {"pulled": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "step": STEP, "lat0": LAT0, "lon0": LON0,
           "nlat": nlat, "nlon": nlon, "t0": t0, "hours": hours, "p": P, "d": D}
    with open(OUT, "w", encoding="utf8") as f:
        json.dump(out, f, separators=(",", ":"))
    print("forecast: %d grid points, %d hours from %s -> %s (%d KB)" % (len(P), hours, t0, OUT, os.path.getsize(OUT) // 1024))


if __name__ == "__main__":
    main()
