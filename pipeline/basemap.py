"""One-time helper: Minnesota county outlines for the web map.

Input : data/ref_dl/counties-10m.json  (us-atlas@3.0.1 TopoJSON, US Census 1:10m)
Output: web/mn_counties.json           GeoJSON FeatureCollection, MN only (FIPS 27xxx)
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = os.path.join(ROOT, "data", "ref_dl", "counties-10m.json")
dst = os.path.join(ROOT, "web", "mn_counties.json")

topo = json.load(open(src, encoding="utf-8"))
sx, sy = topo["transform"]["scale"]
tx, ty = topo["transform"]["translate"]
arcs = []
for arc in topo["arcs"]:
    x = y = 0
    pts = []
    for dx, dy in arc:
        x += dx
        y += dy
        pts.append([round(x * sx + tx, 4), round(y * sy + ty, 4)])
    arcs.append(pts)


def ring(idx):
    out = []
    for i in idx:
        pts = arcs[i] if i >= 0 else list(reversed(arcs[~i]))
        out.extend(pts if not out else pts[1:])
    return out


feats = []
for g in topo["objects"]["counties"]["geometries"]:
    if not str(g.get("id", "")).startswith("27"):
        continue
    if g["type"] == "Polygon":
        coords = [ring(r) for r in g["arcs"]]
    elif g["type"] == "MultiPolygon":
        coords = [[ring(r) for r in poly] for poly in g["arcs"]]
    else:
        continue
    feats.append({"type": "Feature", "properties": {"name": g["properties"]["name"]},
                  "geometry": {"type": g["type"], "coordinates": coords}})

os.makedirs(os.path.dirname(dst), exist_ok=True)
json.dump({"type": "FeatureCollection", "features": feats}, open(dst, "w"), separators=(",", ":"))
print("%d MN counties -> %s (%d bytes)" % (len(feats), dst, os.path.getsize(dst)))
