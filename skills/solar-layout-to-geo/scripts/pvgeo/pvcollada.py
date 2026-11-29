"""PVCollada 2.0 export of a converted site (``converted_layouts/<site>``).

PVCollada (https://github.com/pvlib/pvcollada) is the open XML exchange format for PV plant
layouts and electrical trees, used by PVcase, PVsyst, DNV and Sandia. A ``.pvc2`` file holds:

* components: module, inverter, transformer, DC combiner and cable *models*;
* the circuit tree: transformer (station) > inverter > MPPT > DC combiner(s) > string, each
  string listing the module positions it uses on a rack;
* the geometry: one rack model per distinct rack size, placed in the scene as tables.

Our hierarchy maps onto it directly, but the format needs things a layout drawing does not
show (MPPT inputs, cable lengths, component ratings, module positions inside a rack). Those are
synthesized and every synthesis is logged with a warning code (``WARNING_TEXT``) in
``pvc_warnings.csv`` and ``pvc_export_report.md``, the same way the knowledge-graph skill reports
what its DEXPI export invented. Nothing is silently made up.

The file is validated offline against the PVCollada 2.0 XSD and its three Schematron rule
sets (``references/pvcollada/2.0``). A failed validation is reported, never raised, and the
file is only written under its final name when it validates.

Entry point: ``export_site(site_dir, config=None) -> PvcResult``.
"""

from __future__ import annotations

import csv
import json
import math
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import shapely
from lxml import etree, isoschematron
from pyproj import Transformer
from shapely.geometry import shape

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "references" / "pvcollada" / "2.0"
COLLADA_NS = "http://www.collada.org/2008/03/COLLADASchema"
PV_NS = "https://pvcollada.org/2026/XMLSchema"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
PROFILE = "PVCollada-2.0"
OFFICIAL_REF_LIMIT = 3000      # module positions; above it the references rules run indexed (pvc_refcheck)
C = "{%s}" % COLLADA_NS
P = "{%s}" % PV_NS

PHYSICAL_LEVELS = {"tracker", "table", "structure", "row"}
PHYSICAL_LAYERS = ("tables", "trackers", "structures")

WARNING_TEXT = {
    "inverter_synthesized": "No inverter level above these strings in the hierarchy. One inverter per station was added so the circuit tree is valid; it is not on the drawing",
    "transformer_synthesized": "Inverters without a station were grouped under an added transformer",
    "mppt_synthesized": "MPPT inputs are not drawn. Each direct child of an inverter was given its own MPPT",
    "cable_length_straight_line": "Cable lengths are the straight-line distance from each item to its parent, not routed lengths",
    "component_unspecified": "A required component rating is not in the drawing or the site config; written as 0 (unknown)",
    "module_positions_derived": "Module row/column positions inside a rack are filled in string order along the rack; the drawing does not show them",
    "rack_is_string_outline": "No table/tracker layer: each string's outline is exported as its own rack",
    "rack_grid_derived": "Module rows per rack not known; one row was assumed",
    "fixed_tilt_assumed": "Tilt or azimuth of fixed racks not given; the config default was used",
    "altitude_unknown": "Site altitude unknown; origin altitude written as 0 m",
    "placement_provisional": "The site was placed from one published point (translation only): expect tens of metres of offset",
    "string_derived_flags": "Strings flagged as derived in hierarchy.csv (split from a table or tracker, or numbered by the converter): the site's qa_report.md says what exactly",
    "empty_branch_dropped": "An item with no strings below it was left out (PVCollada needs at least one input per inverter, combiner and transformer)",
    "string_without_geometry": "String has no outline in strings.geojson; exported at its record point with a 1-module rack",
}

DEFAULT_CONFIG = {
    "module": {"manufacturer": "unknown", "name": "module (not in drawing)", "nom_power": 0, "length": 2000, "width": 1000, "depth": 35},
    "inverter": {"manufacturer": "unknown", "name": "inverter (not in drawing)", "inverter_type": None, "nom_power_ac": 0, "nom_power_dc": 0},
    "transformer": {"manufacturer": "unknown", "name": "transformer (not in drawing)", "nom_power": 0, "v_in": 0, "v_out": 0},
    "combiner_dc": {"manufacturer": "unknown", "name": "DC combiner box"},
    "cable": {"manufacturer": "unknown", "name": "cable (not in drawing)", "cross_section": 0, "num_conductors": 2},
    "rack": {"type": None, "module_rows": None, "module_orientation": "portrait", "tilt": 25, "azimuth": None},
    "project": {},
}


@dataclass
class PvcResult:
    status: str = "failed"            # passed | passed_with_warnings | failed
    path: Optional[Path] = None
    zip_path: Optional[Path] = None
    report_path: Optional[Path] = None
    xsd_errors: list = field(default_factory=list)
    sch_errors: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    warnings: Counter = field(default_factory=Counter)
    ref_check: str = ""

    @property
    def ok(self) -> bool:
        return self.status != "failed"

    def summary_line(self) -> str:
        if not self.ok:
            first = (self.xsd_errors or [v for e in self.sch_errors.values() for v in e] or ["unknown error"])[0]
            return f"pvcollada: FAILED, no .pvc2 written ({first})"
        c = self.counts
        return (f"pvcollada: valid PVCollada 2.0, {c.get('strings', 0)} strings, {c.get('modules', 0)} modules, "
                f"{c.get('racks', 0)} racks -> {self.path.name} ({sum(self.warnings.values())} warnings, see report)")


# --------------------------------------------------------------------------- inputs

def _truthy(v) -> bool:
    return str(v).strip().lower() not in ("", "false", "0", "none", "nan")


def _load(site: Path):
    rows = list(csv.DictReader(open(site / "hierarchy" / "hierarchy.csv", encoding="utf-8")))
    nodes = {r["id"]: r for r in rows}
    tf = json.loads((site / "config" / "transform.json").read_text())
    crs = tf.get("crs")
    feats = {}
    for name in ("strings",) + PHYSICAL_LAYERS + ("stations", "inverters", "combiners"):
        p = site / "gis" / f"{name}.geojson"
        if p.exists():
            feats[name] = json.loads(p.read_text())["features"]
    return rows, nodes, tf, crs, feats


def _config(site: Path, override: Optional[dict]) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    p = site / "config" / "pvc.json"
    for src in ([json.loads(p.read_text())] if p.exists() else []) + ([override] if override else []):
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


# --------------------------------------------------------------------------- tree

class Tree:
    """Electrical tree from hierarchy.csv: station > inverter > combiner levels > string."""

    def __init__(self, rows, nodes, warn):
        self.nodes = nodes
        self.kind, self.parent, self.children = {}, {}, defaultdict(list)
        stations = {r["id"] for r in rows if r["level"] == "station"}

        def eparent(r):
            seen = set()
            p = r.get("parent", "")
            while p and p in nodes and nodes[p]["level"] in PHYSICAL_LEVELS and p not in seen:
                seen.add(p); p = nodes[p].get("parent", "")
            if p and p in nodes:
                return p
            st = r.get("station", "")
            return st if st in stations and st != r["id"] else ""

        for r in rows:
            lv = r["level"]
            if lv in PHYSICAL_LEVELS:
                continue
            self.kind[r["id"]] = {"station": "transformer", "inverter": "inverter", "string": "string"}.get(lv, "combiner")
            self.parent[r["id"]] = eparent(r)
        # inverter above every string?
        def anc(i, k):
            p = self.parent.get(i, "")
            while p:
                if self.kind.get(p) == k:
                    return p
                p = self.parent.get(p, "")
            return ""
        synth = {}
        for i, k in list(self.kind.items()):
            if k in ("string", "combiner") and not anc(i, "inverter"):
                top = i
                while self.parent.get(top) and self.kind.get(self.parent[top]) != "transformer":
                    top = self.parent[top]
                st = self.parent.get(top, "")
                if self.kind.get(top) == "transformer":
                    continue
                sid = f"{st or 'SITE'}-INV"
                if sid not in synth:
                    synth[sid] = st
                    self.kind[sid] = "inverter"; self.parent[sid] = st
                    warn("inverter_synthesized", sid, f"under {st or 'the circuit root'}")
                self.parent[top] = sid
        self.synthetic = set(synth)
        # inverters without a station when others have one
        inv = [i for i, k in self.kind.items() if k == "inverter"]
        if any(self.parent.get(i) for i in inv) and not all(self.parent.get(i) for i in inv):
            self.kind["SITE-TX"] = "transformer"; self.parent["SITE-TX"] = ""
            for i in inv:
                if not self.parent.get(i):
                    self.parent[i] = "SITE-TX"
            self.synthetic.add("SITE-TX")
            warn("transformer_synthesized", "SITE-TX", f"{sum(1 for i in inv if self.parent[i] == 'SITE-TX')} inverters")
        for i, p in self.parent.items():
            self.children[p].append(i)
        for k in self.children:
            self.children[k].sort(key=_natural)

    def roots(self):
        return self.children.get("", [])


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


# --------------------------------------------------------------------------- geometry

def _rack_from_polygon(poly):
    """centre (x, y), long length L, short width W, azimuth of the long axis (deg, 0..180)."""
    mrr = poly.minimum_rotated_rectangle
    xs, ys = mrr.exterior.coords.xy
    pts = np.c_[xs, ys][:4]
    e1, e2 = pts[1] - pts[0], pts[2] - pts[1]
    l1, l2 = np.hypot(*e1), np.hypot(*e2)
    axis, L, W = (e1, l1, l2) if l1 >= l2 else (e2, l2, l1)
    az = math.degrees(math.atan2(axis[0], axis[1])) % 180.0      # clockwise from north
    c = mrr.centroid
    return (c.x, c.y), float(L), float(W), az


def _sub(parent, tag, text=None, **attrs):
    e = etree.SubElement(parent, tag, {k: str(v) for k, v in attrs.items() if v is not None})
    if text is not None:
        e.text = str(text)
    return e


def _fmt(v, nd=3):
    return f"{v:.{nd}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


# --------------------------------------------------------------------------- export

def export_site(site_dir, config: Optional[dict] = None, out_dir=None) -> PvcResult:
    site = Path(site_dir)
    name = site.name
    out = Path(out_dir) if out_dir else site / "pvcollada"
    out.mkdir(parents=True, exist_ok=True)
    res = PvcResult(report_path=out / "pvc_export_report.md")
    wlog = []

    def warn(code, item="", detail=""):
        res.warnings[code] += 1
        wlog.append((code, item, detail))

    rows, nodes, tf, crs, feats = _load(site)
    cfg = _config(site, config)
    if tf.get("method") == "translation":
        warn("placement_provisional", name, tf.get("note", "")[:200])
    to_xy = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def proj(geom):
        return shapely.transform(geom, lambda a: np.c_[to_xy.transform(a[:, 0], a[:, 1])])

    tree = Tree(rows, nodes, warn)
    strings = [i for i, k in tree.kind.items() if k == "string"]
    sgeo = {f["properties"].get("id"): proj(shape(f["geometry"])) for f in feats.get("strings", [])}
    # record points of every node (projected)
    pts = {}
    for r in rows:
        if r.get("easting") and r.get("northing"):
            pts[r["id"]] = (float(r["easting"]), float(r["northing"]))
        elif r.get("lon") and r.get("lat"):
            pts[r["id"]] = to_xy.transform(float(r["lon"]), float(r["lat"]))
    for s in strings:
        if s in sgeo:
            c = sgeo[s].centroid; pts.setdefault(s, (c.x, c.y))
    def point(i):
        if i in pts:
            return pts[i]
        kids = tree.children.get(i, [])
        q = [point(k) for k in kids]
        q = [x for x in q if x is not None]
        pts[i] = tuple(np.mean(q, axis=0)) if q else None
        return pts[i]
    for i in list(tree.kind):
        point(i)
    allp = np.array([pts[s] for s in strings if pts.get(s)])
    x0, y0 = allp.mean(axis=0)
    lon0, lat0 = to_ll.transform(x0, y0)
    warn("altitude_unknown", name, "")

    # ---- racks: physical units, or string outlines
    phys_name = next((n for n in PHYSICAL_LAYERS if n in feats), None) if cfg.get("physical_layer", "auto") == "auto" else cfg.get("physical_layer")
    phys = {f["properties"].get("id"): (proj(shape(f["geometry"])), f["properties"]) for f in feats.get(phys_name, [])} if phys_name else {}
    rack_of, members = {}, defaultdict(list)
    for s in strings:
        r = nodes.get(s, {})
        ref = r.get("table") or r.get("tracker") or r.get("structure") or ""
        if not ref or ref not in phys:
            base = re.sub(r"-S\d+$", "", s)
            ref = base if base in phys else ""
        if ref:
            rack_of[s] = ref
        elif s in sgeo:
            rack_of[s] = "S:" + s
        else:
            rack_of[s] = "P:" + s
            warn("string_without_geometry", s)
        members[rack_of[s]].append(s)
    if not phys:
        warn("rack_is_string_outline", name, f"{len(strings)} strings")
    if any(_truthy(nodes.get(s, {}).get("derived", "")) for s in strings):
        n = sum(1 for s in strings if _truthy(nodes.get(s, {}).get("derived", "")))
        warn("string_derived_flags", name, f"{n} of {len(strings)} strings carry a derived flag in hierarchy.csv")

    hemi_south = lat0 < 0
    rk = cfg["rack"]
    rack_type = rk.get("type") or ("tracker" if phys_name == "trackers" else "fixed_tilt")
    if rack_type == "fixed_tilt" and (rk.get("tilt_given") is not True):
        warn("fixed_tilt_assumed", name, f"tilt {rk.get('tilt')}, azimuth {rk.get('azimuth') if rk.get('azimuth') is not None else (0 if hemi_south else 180)}")
    nmod = {s: int(float(nodes.get(s, {}).get("n_modules") or 0) or 1) for s in strings}

    racks = []          # (rack_key, ref_id, (cx, cy), L, W, az, rows, cols, model_key)
    for key, ss in members.items():
        if key.startswith("P:"):
            c = pts[ss[0]]; L, W, az = 2.0, 1.0, 0.0
        else:
            poly = phys[key][0] if not key.startswith("S:") else sgeo[key[2:]]
            c, L, W, az = _rack_from_polygon(poly)
        props = phys[key][1] if key in phys else {}
        total = sum(nmod[s] for s in ss)
        rows_n = props.get("module_rows") or rk.get("module_rows")
        rows_n = rows_n or 1
        rows_n = max(1, int(rows_n))
        cols = max(1, math.ceil(total / rows_n))
        model = (round(L, 1), round(W, 1), rows_n, cols)
        racks.append(dict(key=key, strings=ss, c=c, L=L, W=W, az=az, rows=rows_n, cols=cols, model=model))
    if not rk.get("module_rows") and not any(isinstance(phys.get(r["key"], (None, {}))[1].get("module_rows"), (int, float)) for r in racks):
        warn("rack_grid_derived", name, "1 row assumed")
    warn("module_positions_derived", name, f"{sum(nmod.values())} modules")

    # ---- document
    nsmap = {None: COLLADA_NS, "pv": PV_NS, "xsi": XSI_NS}
    root = etree.Element(C + "COLLADA", nsmap=nsmap, version="1.5.0")
    asset = _sub(root, C + "asset")
    contrib = _sub(asset, C + "contributor")
    _sub(contrib, C + "author", "solar-layout-to-geo (Hyadi Analytics)")
    _sub(contrib, C + "comments", f"Exported from converted_layouts/{name}: the hierarchy and geometry were extracted from a layout PDF. "
                                  "See pvc_export_report.md for what was synthesized.")
    cov = _sub(asset, C + "coverage")
    gl = _sub(cov, C + "geographic_location")
    _sub(gl, C + "longitude", f"{lon0:.8f}"); _sub(gl, C + "latitude", f"{lat0:.8f}")
    _sub(gl, C + "altitude", "0", mode="absolute")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _sub(asset, C + "created", now); _sub(asset, C + "modified", now)
    _sub(asset, C + "unit", meter="1", name="meter")
    _sub(asset, C + "up_axis", "Z_UP")
    tech = _sub(_sub(asset, C + "extra"), C + "technique", profile=PROFILE)
    sw = _sub(tech, P + "software"); _sub(sw, P + "source", "solar-layout-to-geo")
    pj = _sub(tech, P + "project")
    _sub(pj, P + "name", cfg["project"].get("name", name))
    if cfg["project"].get("drawing"):
        _sub(pj, P + "drawing", cfg["project"]["drawing"])
    if cfg["project"].get("country"):
        _sub(pj, P + "country", cfg["project"]["country"])
    _sub(pj, P + "local_projection", crs)
    total_modules = sum(nmod.values())
    _sub(pj, P + "module_count", total_modules)
    _sub(pj, P + "table_count", len(racks))
    _sub(pj, P + "string_count", len(strings))
    mp = float(cfg["module"].get("nom_power") or 0)
    if mp:
        _sub(pj, P + "capacity_dc", _fmt(mp * total_modules))

    comp = _sub(tech, P + "components")
    m = cfg["module"]
    if not m.get("nom_power"):
        warn("component_unspecified", "ModuleModel1", "module nom_power")
    mods = _sub(comp, P + "modules")
    mm = _sub(mods, P + "module", id="ModuleModel1")
    for k in ("manufacturer", "name"):
        _sub(mm, P + k, m[k])
    for k in ("nom_power", "length", "width", "depth"):
        _sub(mm, P + k, _fmt(float(m[k])))
    inv = cfg["inverter"]
    if not inv.get("nom_power_ac"):
        warn("component_unspecified", "InverterModel1", "inverter nom_power_ac / nom_power_dc")
    invs = _sub(comp, P + "inverters")
    im = _sub(invs, P + "inverter", id="InverterModel1")
    for k in ("manufacturer", "name"):
        _sub(im, P + k, inv[k])
    if inv.get("inverter_type"):
        _sub(im, P + "inverter_type", inv["inverter_type"])
    _sub(im, P + "nom_power_ac", _fmt(float(inv["nom_power_ac"])))
    _sub(im, P + "nom_power_dc", _fmt(float(inv.get("nom_power_dc") or inv["nom_power_ac"])))
    combs = [i for i, k in tree.kind.items() if k == "combiner"]
    if combs:
        maxin = max(len(tree.children.get(c, [])) for c in combs) or 1
        cds = _sub(comp, P + "combiners_dc")
        cm = _sub(cds, P + "combiner_dc", id="CombinerDcModel1")
        _sub(cm, P + "manufacturer", cfg["combiner_dc"]["manufacturer"]); _sub(cm, P + "name", cfg["combiner_dc"]["name"])
        _sub(cm, P + "input_count", maxin)
    cab = cfg["cable"]
    cbs = _sub(comp, P + "cables")
    cbm = _sub(cbs, P + "cable", id="CableModel1")
    _sub(cbm, P + "manufacturer", cab["manufacturer"]); _sub(cbm, P + "name", cab["name"])
    _sub(cbm, P + "cross_section", _fmt(float(cab["cross_section"]))); _sub(cbm, P + "num_conductors", int(cab["num_conductors"]))
    if not cab.get("cross_section"):
        warn("component_unspecified", "CableModel1", "cable cross_section")
    txs = [i for i, k in tree.kind.items() if k == "transformer"]
    if txs:
        t = cfg["transformer"]
        tl = _sub(comp, P + "transformers")
        tm = _sub(tl, P + "transformer", id="TransformerModel1")
        _sub(tm, P + "manufacturer", t["manufacturer"]); _sub(tm, P + "name", t["name"])
        for k in ("nom_power", "v_in", "v_out"):
            _sub(tm, P + k, _fmt(float(t[k])))
        if not t.get("nom_power"):
            warn("component_unspecified", "TransformerModel1", "transformer nom_power / v_in / v_out")

    # ---- circuit
    ids = Counter()
    def uid(prefix, raw):
        s = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{prefix}{raw}")
        if not re.match(r"[A-Za-z_]", s):
            s = "_" + s
        ids[s] += 1
        return s if ids[s] == 1 else f"{s}__{ids[s]}"
    cable_n = [0]
    def cable(parent_el, child, par):
        a, b = pts.get(child), pts.get(par) if par else None
        length = math.hypot(a[0] - b[0], a[1] - b[1]) if a and b else 0.0
        cable_n[0] += 1
        _sub(parent_el, P + "cable_to_parent", url="#CableModel1", length=f"{length:.1f}", id=f"cable{cable_n[0]}")
    module_slots = {}
    ref_id = {}
    for k, rack in enumerate(racks, 1):
        ref_id[rack["key"]] = f"rackRef{k}"
        # string order along the rack's long axis
        az = math.radians(rack["az"]); ax = np.array([math.sin(az), math.cos(az)])
        order = sorted(rack["strings"], key=lambda s: float(np.dot(np.array(pts[s]) - np.array(rack["c"]), ax)) if pts.get(s) else 0)
        pos = 0
        for s in order:
            slots = []
            for j in range(nmod[s]):
                slots.append((pos // rack["rows"] + 1, pos % rack["rows"] + 1))   # (column, row)
                pos += 1
            module_slots[s] = (rack["key"], slots)

    circ = _sub(_sub(tech, P + "circuit"), P + "circuit_root")
    has_str = {}
    def live(i):
        if i not in has_str:
            has_str[i] = tree.kind[i] == "string" or any(live(c) for c in tree.children.get(i, []))
        return has_str[i]
    def emit(parent_el, i, par):
        k = tree.kind[i]
        if not live(i):
            warn("empty_branch_dropped", i, k)
            return
        if k == "transformer":
            e = _sub(parent_el, P + "instance_transformer", url="#TransformerModel1", id=uid("tx_", i), name=i)
            cable(e, i, par)
            ins = _sub(e, P + "inputs")
            for c in tree.children.get(i, []):
                emit(ins, c, i)
        elif k == "inverter":
            e = _sub(parent_el, P + "instance_inverter", url="#InverterModel1", id=uid("inv_", i), name=i)
            cable(e, i, par)
            mp_ = _sub(e, P + "mppts")
            kids = [c for c in tree.children.get(i, []) if live(c)]
            if kids:
                warn("mppt_synthesized", i, f"{len(kids)} MPPTs")
            for c in kids:
                emit(_sub(mp_, P + "mppt"), c, i)
            if not kids:
                return
        elif k == "combiner":
            e = _sub(parent_el, P + "instance_combiner_dc", url="#CombinerDcModel1", id=uid("cb_", i), name=i)
            cable(e, i, par)
            ins = _sub(e, P + "inputs")
            for c in tree.children.get(i, []):
                emit(ins, c, i)
        else:
            e = _sub(parent_el, P + "string", id=uid("str_", i))
            ma = _sub(e, P + "module_array")
            cable(ma, i, par)
            key, slots = module_slots[i]
            for n, (col, row) in enumerate(slots, 1):
                _sub(ma, P + "module_layout", url="#" + ref_id[key], position_in_string=n, row=row, column=col)
    for r in tree.roots():
        emit(circ, r, "")
    warn("cable_length_straight_line", name, f"{cable_n[0]} cables")

    # ---- geometry, racks, scene
    _sub(_sub(_sub(root, C + "library_materials"), C + "material", id="Material1", name="PV"), C + "instance_effect", url="#Material1Effect")
    eff = _sub(_sub(root, C + "library_effects"), C + "effect", id="Material1Effect")
    lam = _sub(_sub(_sub(eff, C + "profile_COMMON"), C + "technique", sid="standard"), C + "lambert")
    _sub(_sub(lam, C + "diffuse"), C + "color", "0.1 0.2 0.5 1", sid="diffuse")
    lg = _sub(root, C + "library_geometries")
    ln = _sub(root, C + "library_nodes")
    models = {}
    azimuth_fixed = rk.get("azimuth") if rk.get("azimuth") is not None else (0 if hemi_south else 180)
    for rack in racks:
        key = rack["model"]
        if key in models:
            continue
        n = len(models) + 1
        L, W, rows_n, cols = key
        g = _sub(lg, C + "geometry", id=f"RackModel{n}")
        mesh = _sub(g, C + "mesh")
        src = _sub(mesh, C + "source", id=f"rack{n}Src")
        hw, hl = W / 2, L / 2
        _sub(src, C + "float_array", f"{-hw:.3f} {-hl:.3f} 0 {hw:.3f} {-hl:.3f} 0 {hw:.3f} {hl:.3f} 0 {-hw:.3f} {hl:.3f} 0", id=f"rack{n}Arr", count="12")
        acc = _sub(_sub(src, C + "technique_common"), C + "accessor", count="4", source=f"#rack{n}Arr", stride="3")
        for a in "XYZ":
            _sub(acc, C + "param", name=a, type="float")
        vt = _sub(mesh, C + "vertices", id=f"rack{n}Vtx")
        _sub(vt, C + "input", semantic="POSITION", source=f"#rack{n}Src")
        tri = _sub(mesh, C + "triangles", count="2", material="CommonMaterial")
        _sub(tri, C + "input", offset="0", semantic="VERTEX", source=f"#rack{n}Vtx")
        _sub(tri, C + "p", "0 1 2 2 3 0")
        rt = _sub(_sub(_sub(g, C + "extra"), C + "technique", profile=PROFILE), P + "rack")
        _sub(rt, P + "rack_type", rack_type)
        _sub(rt, P + "module_rows", rows_n); _sub(rt, P + "module_columns", cols)
        _sub(rt, P + "module_orientation", rk.get("module_orientation") or "portrait")
        if rack_type == "fixed_tilt":
            _sub(rt, P + "tilt", _fmt(float(rk.get("tilt") or 25))); _sub(rt, P + "azimuth", _fmt(float(azimuth_fixed)))
        else:
            _sub(rt, P + "tracker_azimuth", "180")
        _sub(rt, P + "module_id", "ModuleModel1")
        node = _sub(ln, C + "node", id=f"TableModel{n}", sid=f"TableModel{n}")
        ig = _sub(node, C + "instance_geometry", url=f"#RackModel{n}")
        _sub(_sub(_sub(ig, C + "bind_material"), C + "technique_common"), C + "instance_material", symbol="CommonMaterial", target="#Material1")
        _sub(_sub(_sub(ig, C + "extra"), C + "technique", profile=PROFILE), P + "instance_rack", id=f"rackInstance{n}")
        tb = _sub(_sub(_sub(node, C + "extra"), C + "technique", profile=PROFILE), P + "table")
        _sub(tb, P + "type", "tracker" if rack_type == "tracker" else "fixed")
        models[key] = n
    vs = _sub(_sub(root, C + "library_visual_scenes"), C + "visual_scene", id="Scene", name=name)
    for k, rack in enumerate(racks, 1):
        n = models[rack["model"]]
        nd = _sub(vs, C + "node", id=f"PV{k}", name=str(rack["key"])[:60], sid=f"PV{k}")
        cx, cy = rack["c"]
        _sub(nd, C + "translate", f"{cx - x0:.3f} {cy - y0:.3f} 0")
        # rack model long axis is local +Y (north); rotate so it points along the drawn azimuth
        _sub(nd, C + "rotate", f"0 0 1 {(-rack['az']):.3f}")
        inn = _sub(nd, C + "instance_node", url=f"#TableModel{n}")
        it = _sub(_sub(_sub(inn, C + "extra"), C + "technique", profile=PROFILE), P + "instance_table", id=f"Table{k}")
        _sub(_sub(it, P + "instance_racks_array"), P + "instance_rack_ref", id=ref_id[rack["key"]], url=f"#rackInstance{n}")
    _sub(_sub(root, C + "scene"), C + "instance_visual_scene", url="#Scene")

    # ---- validate, then publish
    doc = etree.ElementTree(root)
    xsd = etree.XMLSchema(etree.parse(str(SCHEMA_DIR / "pvcollada_schema_2.0.xsd")))
    if not xsd.validate(doc):
        res.xsd_errors = [f"line {e.line}: {e.message}" for e in list(xsd.error_log)[:50]]
    n_layout = sum(1 for _ in root.iter(P + "module_layout"))
    res.ref_check = "official Schematron"
    for sch in ("structure", "references", "business"):
        if sch == "references" and n_layout > OFFICIAL_REF_LIMIT:
            from .pvc_refcheck import check as refcheck
            fails = refcheck(doc, SCHEMA_DIR / "pvcollada_references_2.0.sch")
            if fails is not None:
                res.ref_check = f"indexed check of the same rules, {n_layout} module positions"
                if fails:
                    res.sch_errors[sch] = fails
                continue
        s = isoschematron.Schematron(etree.parse(str(SCHEMA_DIR / f"pvcollada_{sch}_2.0.sch")), store_report=True)
        if not s.validate(doc):
            rep = s.validation_report
            res.sch_errors[sch] = [f"{f.get('location')}: {''.join(f.xpath('svrl:text/text()', namespaces={'svrl': 'http://purl.oclc.org/dsdl/svrl'})).strip()}"
                                   for f in rep.xpath("//svrl:failed-assert", namespaces={"svrl": "http://purl.oclc.org/dsdl/svrl"})][:50]
    res.counts = dict(stations=sum(1 for k in tree.kind.values() if k == "transformer"),
                      inverters=sum(1 for k in tree.kind.values() if k == "inverter"),
                      combiners=len(combs), strings=len(strings), modules=total_modules, racks=len(racks),
                      rack_models=len(models), cables=cable_n[0], synthetic=sorted(tree.synthetic))
    final = out / f"{name}.pvc2"
    for p in (final, out / f"{name}.pvz2"):
        if p.exists():
            p.unlink()
    if not res.xsd_errors and not res.sch_errors:
        tmp = out / f"{name}.pvc2.tmp"
        doc.write(str(tmp), xml_declaration=True, encoding="utf-8", pretty_print=True)
        tmp.replace(final)
        with zipfile.ZipFile(out / f"{name}.pvz2", "w", zipfile.ZIP_DEFLATED) as z:
            z.write(final, final.name)
        res.path, res.zip_path = final, out / f"{name}.pvz2"
        res.status = "passed_with_warnings" if res.warnings else "passed"
    with open(out / "pvc_warnings.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["code", "item", "detail"]); w.writerows(wlog)
    _report(res, name, cfg, crs, (lon0, lat0))
    return res


def _report(res: PvcResult, name, cfg, crs, origin):
    c = res.counts
    lines = [f"# PVCollada 2.0 export: {name}", "",
             f"Status: **{res.status}**" + (f" -> `{res.path.name}` (zipped: `{res.zip_path.name}`)" if res.path else " (no file written)"), "",
             "## Validation", "",
             f"- XSD (PVCollada 2.0 + COLLADA 1.5): {'passed' if not res.xsd_errors else 'FAILED'}"]
    for sch in ("structure", "references", "business"):
        how = f" ({res.ref_check})" if sch == "references" and res.ref_check else ""
        lines.append(f"- Schematron {sch}: {'passed' if sch not in res.sch_errors else 'FAILED'}{how}")
    for e in res.xsd_errors[:10] + [x for v in res.sch_errors.values() for x in v][:10]:
        lines.append(f"  - {e}")
    lines += ["", "## What was exported", "",
              f"- Coordinates: local east/north metres from the origin lon {origin[0]:.6f}, lat {origin[1]:.6f}; `local_projection` {crs}.",
              f"- {c.get('stations', 0)} transformers (stations), {c.get('inverters', 0)} inverters, {c.get('combiners', 0)} DC combiners, "
              f"{c.get('strings', 0)} strings, {c.get('modules', 0)} module positions on {c.get('racks', 0)} racks ({c.get('rack_models', 0)} rack models), {c.get('cables', 0)} cables.",
              f"- Synthetic items: {', '.join(c.get('synthetic', [])) or 'none'}.",
              "", "## What was synthesized or assumed (warning codes)", "",
              "Every row in `pvc_warnings.csv` has one of these codes. They say where to start checking the model against the drawing.", "",
              "| Code | Count | Meaning |", "|---|---|---|"]
    for code, n in sorted(res.warnings.items(), key=lambda kv: -kv[1]):
        lines.append(f"| `{code}` | {n} | {WARNING_TEXT.get(code, '')} |")
    lines += ["", "## Component data used", "", "```json", json.dumps({k: cfg[k] for k in ("module", "inverter", "transformer", "cable", "rack")}, indent=1), "```",
              "", "Put real values in `config/pvc.json` (same keys) and export again."]
    res.report_path.write_text("\n".join(lines) + "\n")


def racks_from_pvc2(path):
    """Read back rack footprints from a .pvc2 as shapely polygons in its local_projection.

    Returns (crs, {instance_rack_ref id: Polygon}). Used by the round-trip check (``check_roundtrip``)
    and the tests; it understands the subset this exporter writes (translate + rotate about Z)."""
    from shapely.geometry import Polygon
    doc = etree.parse(str(path), etree.XMLParser(huge_tree=True))
    r = doc.getroot()
    crs = r.findtext(f".//{P}local_projection")
    lon0 = float(r.findtext(f".//{C}geographic_location/{C}longitude"))
    lat0 = float(r.findtext(f".//{C}geographic_location/{C}latitude"))
    x0, y0 = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(lon0, lat0)
    geom = {}
    for g in r.iter(C + "geometry"):
        if g.find(f".//{P}rack") is not None:
            a = np.array(g.findtext(f".//{C}float_array").split(), float).reshape(-1, 3)[:, :2]
            geom[g.get("id")] = a
    node_geom = {n.get("id"): n.find(C + "instance_geometry").get("url")[1:] for n in r.iter(C + "node")
                 if n.get("id", "").startswith("TableModel")}
    out = {}
    for n in r.find(f".//{C}visual_scene"):
        if n.tag != C + "node":
            continue
        tx, ty, _ = map(float, n.findtext(C + "translate").split())
        ang = math.radians(float(n.findtext(C + "rotate").split()[3]))
        inn = n.find(C + "instance_node")
        a = geom[node_geom[inn.get("url")[1:]]]
        R = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]])
        xy = a @ R.T + [tx + x0, ty + y0]
        ref = inn.find(f".//{P}instance_rack_ref").get("id")
        out[ref] = Polygon(xy)
    return crs, out
