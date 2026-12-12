# FishSlayer 3.0

Ranks Minnesota lakes for seven trip types from public MN DNR data (no FOIA needed).
Python 3 standard library only; no packages to install.

## Refresh

```powershell
.\refresh.ps1
```

1. `pipeline/fetch.py` pulls the lake list per county and every lake's fish surveys plus Secchi readings from LakeFinder's JSON endpoints into `data/raw/` (cached; `--max-age 90` re-pulls anything older than 90 days).
2. `pipeline/stocking.py` pulls the statewide stocking report per year (last 10 years) into `data/out/stocking.csv`.
3. `pipeline/build.py` scores the lakes and writes:
   - `data/out/lakes_scored.csv`: one row per lake with every metric and score (Tableau-ready)
   - `data/out/catch.csv`: CPUE by survey × species × gear
   - `data/out/lengths.csv`: fish counts by inch by survey × species
   - `data/out/stocking.csv`
   - `web/lakes.json`: data for the map
4. `pipeline/forecast.py` pulls a 7-day Open-Meteo forecast (pressure, temps, wind, precip) on a 0.5° Minnesota grid into `web/forecast.json`. The artifact can't call outside APIs, so this is a snapshot: run `py pipeline\forecast.py` on its own before a trip and republish. Solunar times are computed in the page.
5. Republish `web/` to the artifact (ask Claude: "republish FishSlayer").

Dark house spearing legality comes from the 2026 MN Fishing Regulations (`SPEAR_CLOSED` in `pipeline/build.py`); update it when the new book comes out.

## Scoring

Catch figures are CPUE (fish per gill net or trap net). Size uses the share of measured fish over a length, so "pike 30"+ per gill net" = CPUE × share ≥30".
Small length samples are shrunk toward zero (5 pseudo-fish), so one lucky fish can't top the list.
Each metric is a percentile rank (0–100) among every lake with that species. Surveys from the last 12 years are used.
Weights and thresholds are in `pipeline/build.py` (`CONFIG` and `score()`).

| Trip | Inputs |
|---|---|
| Ice spearing | pike 30"+ /GN, share 34"+, × clarity (Secchi 6 ft → 0, 15 ft+ → full) |
| Summer hogs | muskie (present or stocked; max size; 40"/48" per survey) and smallmouth (17"+ per electrofishing hour, or per net where not electrofished, ranked separately; share 18"+); stronger species counts most |
| Open water largemouth | 17"+ per electrofishing hour (or 17"+ per net where never electrofished, ranked separately), share 18"+ |
| Open water walleye | 20"+ /GN and 25"+ /GN, equal weight |
| Open water pike | pike 30"+ /GN, share 34"+ (no clarity factor) |
| Ice crappies | crappie /TN, 10"+ /TN, 12"+ /TN |
| Ice multispecies | pike 28"+ /GN + best two of bluegill 8"+, perch 10"+, crappie 10"+ |
| Ice walleye | walleye /GN, 18"+ /GN, share 25"+, stocked lb/acre over 6 yrs |
| Ice jumbo perch | perch /GN, 10"+ /GN, share 12"+ |
| Ice lake trout | lake trout /net (best gear), share 24"+; stocking shown, not scored |

Map basemap: US Census county outlines (us-atlas 3.0.1), built once by `pipeline/basemap.py`.

## Hosting (GitHub Pages)

`.github/workflows/pages.yml` deploys `web/` to GitHub Pages on every push to `main`, and again each morning after pulling a fresh `forecast.json`. On Pages the page also fetches live Open-Meteo weather for whichever lake you click. To publish new survey scores, run `refresh.ps1`, then commit and push `web/`.

Only the code and `web/` are in the repo (see `.gitignore`); the spreadsheets, photos and `data/` cache stay local.
