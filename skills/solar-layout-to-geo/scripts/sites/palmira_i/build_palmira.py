"""Celsia Solar Palmira I (Palmira, Valle del Cauca, Colombia), 19.9 MW AC / 24.53 MWp: route C from phone photos.

Source: 8 phone photos of the laminated "Layout general planta, campos CT1 CT2 CT3 CT4", 1:2,000, on a wall
(IMG_0600 = whole sheet, IMG_0601..0606 = details, IMG_0607 = fence coordinate table, unreadable).
Pipeline: rectify.py (frame + SIFT homographies) > mosaic.py (4 px per frame mm) > extract_rows.py > this file.

Read: tracker rows and their extents, the four CT skids and the SSAA transformer (symbols + leader labels),
the printed totals (configuration table), one printed coordinate (pole EPP-9163A near the access).
Derived: the metric scale (row pitch 4.5 m and module width 1.134 m, printed), the split of each continuous row
into 30/60/90/120-module tables, strings (30 modules each, printed), which CT each table feeds (nearest skid),
and the placement (one point, north up).
"""
import os, sys, json, csv, collections
from pathlib import Path
import numpy as np, cv2
from shapely.geometry import Polygon, Point, LineString
from pyproj import Transformer, CRS as PCRS
from scipy.spatial import cKDTree
from scipy.optimize import linear_sum_assignment

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from pvgeo import writers
from pvgeo.transform import fit

WORK = Path(os.environ.get("PALMIRA_WORK", "work"))
OUT = Path(os.environ.get("PALMIRA_OUT", "out/palmira_i"))
CRS = "EPSG:3115"                         # MAGNA-SIRGAS / Colombia West zone (sheet note 2: MAGNA-SIRGAS)
PITCH_M, MOD_W, MOD_L = 4.5, 1.134, 2.278 # printed pitch; JAM72S30 module (1P tracker, long side across the row)
PRINTED = dict(tables={30: 126, 60: 97, 90: 83, 120: 235}, tables_total=541, strings=1509, modules=45270,
               modules_per_string=30, inverters={"CT1": 27, "CT2": 27, "CT3": 27, "CT4": 23}, inverters_total=104,
               motors=38, mwp=24.53, mw_ac=19.9, fenced_ha=43.29)
# symbols in mosaic px (4 px per frame mm), read on the mosaic: skid icon at the end of each "CTn" leader
CT_PX = {"CT1": (2304, 2524), "CT2": (2535, 1875), "CT3": (1955, 1425), "CT4": (1062, 952)}
SSAA_PX = (2302, 2592)
POLE_PX = (1552, 3201)                    # start of the line next to the "EPP-9163A" label (IMG_0600, bottom)
POLE_EN = (1071947.53, 888312.08)         # printed X (east), Y (north) under the pole label


def main():
    R = json.load(open(WORK / "rows.json"))
    sx = PITCH_M / R["pitch_px"]                       # m per px across rows
    sy = MOD_W / R["B_px"]                             # m per px along rows (module pitch, drawn without gaps)
    S = (sx + sy) / 2
    fr = lambda x, y: (x * S, -y * S)
    feats = collections.defaultdict(list); rows = []
    ct_xy = {k: np.array(fr(*v)) for k, v in CT_PX.items()}
    kd = cKDTree(np.array(list(ct_xy.values()))); ct_ids = list(ct_xy)
    for k, xy in ct_xy.items():
        feats["stations"].append((Point(xy), dict(id=k, station=k, kind="centro de transformacion (6.8 MVA)",
                                                  location_source="skid symbol at the end of the CTn leader", derived=False)))
        rows.append(dict(id=k, level="station", parent="", station=k, X=xy[0], Y=xy[1],
                         location_source="skid symbol", derived=False))
    feats["auxiliary"].append((Point(fr(*SSAA_PX)), dict(id="SSAA", kind="transformador servicios auxiliares",
                                                       location_source="symbol + leader label", derived=False)))
    runs = sorted(R["runs"], key=lambda r: (round(r["x"] / 10), r["y0"]))
    tcount = collections.Counter(); per_ct = collections.Counter(); unres = []
    half = MOD_L / 2
    tabs = []
    for ri, r in enumerate(runs, 1):
        ys, xs = np.array(r["ys"]), np.array(r["xs"])
        rid = f"R{ri:03d}"
        line = LineString([fr(xs[0], ys[0]), fr(xs[-1], ys[-1])])
        feats["rows"].append((line.buffer(half, cap_style=2), dict(id=rid, row=rid, length_m=round(r["L"] * sy, 1),
                                                                     modules_est=r["modules_est"], tables=len(r["seq"] or []),
                                                                     resolved=r["seq"] is not None, derived=False)))
        if r["seq"] is None:
            unres.append(dict(row=rid, length_m=round(r["L"] * sy, 1), modules_est=r["modules_est"]))
            continue
        for k, (s_, e, n) in enumerate(r["seq"], 1):
            e = min(e, len(ys)) - 1
            tabs.append((f"{rid}-T{k}", rid, n, np.array(fr(xs[s_], ys[s_])), np.array(fr(xs[e], ys[e]))))
    # CT fields are not readable on the photos: strings go to CTs at minimum total distance, with each CT's capacity
    # proportional to its printed inverter count (27/27/27/23); a table takes the CT of most of its strings.
    smid = np.array([t[3] + (t[4] - t[3]) * (j + 0.5) / (t[2] // 30) for t in tabs for j in range(t[2] // 30)])
    sowner = [i for i, t in enumerate(tabs) for _ in range(t[2] // 30)]
    ninv = PRINTED["inverters"]; tot_inv = sum(ninv.values())
    cap = {k: int(round(len(smid) * v / tot_inv)) for k, v in ninv.items()}
    cap[ct_ids[-1]] += len(smid) - sum(cap.values())
    slots = [k for k in ct_ids for _ in range(cap[k])]
    SX = np.array([ct_xy[k] for k in slots])
    ra, ca = linear_sum_assignment(np.hypot(smid[:, None, 0] - SX[None, :, 0], smid[:, None, 1] - SX[None, :, 1]))
    vote = collections.defaultdict(collections.Counter)
    for a, b in zip(ra, ca):
        vote[sowner[a]][slots[b]] += 1
    nearest_strings = collections.Counter()
    for i, (tid, rid, n, p0, p1) in enumerate(tabs):
        mid = (p0 + p1) / 2
        nearest_strings[ct_ids[kd.query(mid)[1]]] += n // 30
        ct = vote[i].most_common(1)[0][0]
        tcount[n] += 1; per_ct[ct] += n // 30
        u = (p1 - p0) / max(np.linalg.norm(p1 - p0), 1e-9); w = np.array([-u[1], u[0]]) * half
        quad = lambda q0, q1: Polygon([q0 - w, q1 - w, q1 + w, q0 + w])
        feats["tables"].append((quad(p0, p1), dict(id=tid, table=tid, row=rid, station=ct, modules=n, strings=n // 30,
                                                   length_m=round(float(np.linalg.norm(p1 - p0)), 1),
                                                   size_source="derived (row split by table lengths)",
                                                   ct_source="derived (capacity by printed inverter count, distance)", derived=True)))
        rows.append(dict(id=tid, level="table", parent=ct, station=ct, table=tid, n_strings=n // 30, n_modules=n,
                         X=mid[0], Y=mid[1], location_source="tracker row on the photo mosaic", derived=True))
        ns = n // 30
        for j in range(ns):
            q0, q1 = p0 + (p1 - p0) * j / ns, p0 + (p1 - p0) * (j + 1) / ns
            sid = f"{tid}-S{j + 1}"
            feats["strings"].append((quad(q0, q1), dict(id=sid, string=sid, table=tid, station=ct, modules=30,
                                                        geometry="derived (equal parts of the table)", derived=True)))
            c = (q0 + q1) / 2
            rows.append(dict(id=sid, level="string", parent=tid, station=ct, table=tid, string=sid, n_modules=30,
                             X=c[0], Y=c[1], location_source="30-module part of a table", derived=True))
    strings = sum(n // 30 * c for n, c in tcount.items())
    tot = dict(scale_m_per_px=dict(across_rows_from_pitch=round(sx, 5), along_rows_from_module=round(sy, 5), used=round(S, 5),
                                   anisotropy_pct=round(100 * (sx - sy) / S, 2), frame_width_mm_if_1_to_2000=round(1159 * S * 4 * 1000 / 2000)),
               rows=len(runs), rows_unresolved=len(unres), modules_unresolved_est=int(sum(u["modules_est"] for u in unres)),
               tables=sum(tcount.values()), tables_by_size={str(k): tcount[k] for k in sorted(tcount)},
               strings=strings, modules=strings * 30,
               strings_by_ct=dict(sorted(per_ct.items())), strings_by_ct_if_nearest=dict(sorted(nearest_strings.items())),
               ct_capacity=cap, unresolved=unres)
    return feats, rows, tot, S


def export(feats, rows, tot, S):
    for dd in ("gis", "shp", "hierarchy", "qa", "config"):
        (OUT / dd).mkdir(parents=True, exist_ok=True)
    pole = np.array([fr_ for fr_ in (POLE_PX[0] * S, -POLE_PX[1] * S)])
    T = fit(np.array([pole]), np.array([POLE_EN]), "translation", CRS, S, ids=["pole EPP-9163A"])
    T.note = ("Provisional: one printed point (pole EPP-9163A, X 1,071,947.53 Y 888,312.08, MAGNA-SIRGAS Colombia West) "
              "placed at the start of the line beside its label; scale from the row pitch and module width; drawing north = "
              "grid north. Expect tens of metres of error. Correct with the georeferencer KMZ mode.")
    feats["gcps"].append((Point(pole), dict(id="EPP-9163A", easting=POLE_EN[0], northing=POLE_EN[1],
                                            source="printed under the pole label", derived=False)))
    to_ll = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    proj = lambda g: writers.project(g, lambda xy: np.c_[T.apply(xy[:, 0], xy[:, 1])])
    ll = lambda g: writers.project(g, lambda xy: np.c_[to_ll.transform(xy[:, 0], xy[:, 1])])
    wkt = PCRS.from_user_input(CRS).to_wkt("WKT1_ESRI")
    kmz = {}
    writers.STYLE.setdefault("rows", ("ff808080", "20808080"))
    writers.STYLE.setdefault("auxiliary", ("ffff00ff", "ffff00ff"))
    writers.STYLE.setdefault("gcps", ("ff00ffff", "ff00ffff"))
    for L in ["stations", "auxiliary", "gcps", "rows", "tables", "strings"]:
        fs = feats.get(L, [])
        if not fs:
            continue
        pf = [(proj(g), p) for g, p in fs]; lf = [(ll(g), p) for g, p in pf]
        writers.write_geojson(OUT / f"gis/{L}.geojson", lf)
        writers.write_shapefile(OUT / f"shp/{L}.shp", pf, wkt)
        kmz[L] = lf
    writers.write_kmz(OUT / "gis/palmira_i.kmz", kmz, "Palmira I (from photos, provisional placement)")
    lvl = ["station", "table", "string"]
    rows = sorted(rows, key=lambda r: lvl.index(r["level"]))
    path = {}
    for r in rows:
        path[r["id"]] = (path.get(r["parent"], "") + " > " if r["parent"] else "") + r["id"]
    cols = ["id", "level", "parent", "path", "station", "table", "string", "n_strings", "n_modules",
            "location_source", "derived", "x_frame_m", "y_frame_m", "easting", "northing", "lon", "lat"]
    with open(OUT / "hierarchy/hierarchy.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for r in rows:
            e, n_ = T.apply(r["X"], r["Y"]); lo, la = to_ll.transform(e, n_)
            o = {k: r.get(k, "") for k in cols}
            o.update(path=path[r["id"]], x_frame_m=round(r["X"], 2), y_frame_m=round(r["Y"], 2), easting=round(float(e), 2),
                     northing=round(float(n_), 2), lon=round(lo, 7), lat=round(la, 7))
            w.writerow(o)
    kids = collections.defaultdict(list)
    for r in rows:
        kids[r["parent"]].append(r)
    def node(r):
        e, n_ = T.apply(r["X"], r["Y"]); lo, la = to_ll.transform(e, n_)
        d = {k: v for k, v in r.items() if k not in ("X", "Y") and v not in ("", None)}
        d.update(lon=round(lo, 7), lat=round(la, 7))
        ch = [node(c) for c in kids.get(r["id"], [])]
        if ch:
            d["children"] = ch
        return d
    (OUT / "hierarchy/hierarchy.json").write_text(json.dumps(dict(site="Palmira I", crs=CRS, placement="provisional",
                                                                  stations=[node(r) for r in kids[""]]), indent=1))
    (OUT / "config/transform.json").write_text(T.to_json())
    (OUT / "config/gcps.csv").write_text("id,x_frame_m,y_frame_m,easting,northing,source\n"
                                         f"EPP-9163A,{pole[0]:.2f},{pole[1]:.2f},{POLE_EN[0]},{POLE_EN[1]},"
                                         "printed under the pole label; point taken at the start of the line beside it (provisional)\n")
    (OUT / "config/pvc.json").write_text(json.dumps({
        "project": {"name": "Palmira I", "country": "Colombia", "owner": "Celsia Colombia"},
        "module": {"manufacturer": "JA Solar", "name": "JAM72S30-540/MR (28,080 modules; the other 17,190 are 545 W)",
                   "nom_power": 540, "length": 2278, "width": 1134, "depth": 35},
        "inverter": {"manufacturer": "Huawei", "name": "SUN2000-215KTL-H0", "inverter_type": "string",
                     "nom_power_ac": 215000, "nom_power_dc": 0},
        "transformer": {"manufacturer": "Ecotrial", "name": "CT 6.8 MVA 34.5 kV / 800 V", "nom_power": 6800000,
                        "v_in": 800, "v_out": 34500},
        "rack": {"type": "tracker", "module_rows": 1, "module_orientation": "portrait"}}, indent=1))
    return T


def preview(feats, S):
    m = cv2.imread(str(WORK / "mosaic_4pxmm.png"))
    ov = (m * 0.55).astype(np.uint8)
    col = {30: (255, 0, 255), 60: (0, 200, 255), 90: (255, 128, 0), 120: (0, 170, 0)}
    topx = lambda g: (np.array(g.exterior.coords)[:, :2] * [1 / S, -1 / S]).astype(np.int32)
    for g, p in feats["rows"]:
        if not p["resolved"]:
            cv2.fillPoly(ov, [topx(g)], (0, 0, 255))
    for g, p in feats["tables"]:
        cv2.fillPoly(ov, [topx(g)], col[p["modules"]])
        q = topx(g); cv2.line(ov, tuple(q[0]), tuple(q[3]), (255, 255, 255), 1)
    for k, (x, y) in CT_PX.items():
        cv2.circle(ov, (x, y), 14, (0, 0, 255), 3); cv2.putText(ov, k, (x + 16, y), 0, 1.0, (0, 0, 255), 3)
    cv2.drawMarker(ov, POLE_PX, (0, 255, 255), cv2.MARKER_CROSS, 40, 4)
    for i, (n, c) in enumerate(col.items()):
        cv2.rectangle(ov, (40, 2900 + 50 * i), (80, 2930 + 50 * i), c, -1)
        cv2.putText(ov, f"{n} modules", (95, 2928 + 50 * i), 0, 1.0, (255, 255, 255), 2)
    cv2.rectangle(ov, (40, 3100), (80, 3130), (0, 0, 255), -1)
    cv2.putText(ov, "row not split", (95, 3128), 0, 1.0, (255, 255, 255), 2)
    crop = ov[300:3284, 0:3150]
    cv2.imwrite(str(OUT / "qa/preview.png"), cv2.resize(crop, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
    cv2.imwrite(str(OUT / "qa/mosaic_preview.jpg"), cv2.resize(m, None, fx=1 / 3, fy=1 / 3, interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 85])


if __name__ == "__main__":
    feats, rows, tot, S = main()
    T = export(feats, rows, tot, S)
    preview(feats, S)
    (OUT / "qa/build_stats.json").write_text(json.dumps(dict(tot=tot, printed=PRINTED, transform=json.loads(T.to_json())),
                                                        indent=1, default=str))
    print(json.dumps({k: v for k, v in tot.items() if k != "unresolved"}, indent=1))
