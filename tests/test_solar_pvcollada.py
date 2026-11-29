"""PVCollada 2.0 export, its offline validation, and the hierarchy queries."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "solar-layout-to-geo" / "scripts"
sys.path.insert(0, str(SCRIPTS))

pytest.importorskip("lxml")
from lxml import etree, isoschematron  # noqa: E402

from pvgeo.pvcollada import SCHEMA_DIR, export_site, racks_from_pvc2  # noqa: E402
from pvgeo.pvc_refcheck import check as refcheck  # noqa: E402

CRS = "EPSG:25830"


def _site(tmp_path, with_inverter=True, with_tables=True):
    """2 stations, each 1 inverter (optional) > 2 combiners > 3 tables of 2 strings (20 modules)."""
    from pyproj import Transformer
    to_ll = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    site = tmp_path / "toy"
    for d in ("hierarchy", "gis", "config"):
        (site / d).mkdir(parents=True)
    rows, strings, tables = [], [], []
    x0, y0 = 700000.0, 4300000.0
    def row(i, level, parent, x, y, **kw):
        lon, lat = to_ll.transform(x, y)
        rows.append(dict(id=i, level=level, parent=parent, easting=x, northing=y, lon=lon, lat=lat, **kw))
    for s in (1, 2):
        st = f"CT{s}"; sx = x0 + 300 * s
        row(st, "station", "", sx, y0)
        top = st
        if with_inverter:
            row(f"INV{s}", "inverter", st, sx, y0 + 5); top = f"INV{s}"
        for c in (1, 2):
            cb = f"CB{s}.{c}"
            row(cb, "combiner", top, sx + 40 * c, y0 + 20)
            for t in (1, 2, 3):
                tx, ty = sx + 40 * c + 6 * t, y0 + 60
                tid = f"{cb}-T{t}"
                poly = [(tx - 2, ty - 20), (tx + 2, ty - 20), (tx + 2, ty + 20), (tx - 2, ty + 20)]
                tables.append((tid, poly))
                for k, (ya, yb) in enumerate(((ty - 20, ty), (ty, ty + 20)), 1):
                    sid = f"{tid}-S{k}"
                    row(sid, "string", cb, tx, (ya + yb) / 2, n_modules=20, table=tid if with_tables else "", derived="True")
                    strings.append((sid, [(tx - 2, ya), (tx + 2, ya), (tx + 2, yb), (tx - 2, yb)]))
    cols = sorted({k for r in rows for k in r})
    with open(site / "hierarchy" / "hierarchy.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    def fc(items):
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"id": i},
             "geometry": {"type": "Polygon", "coordinates": [[list(to_ll.transform(*p)) for p in poly + poly[:1]]]}}
            for i, poly in items]}
    (site / "gis" / "strings.geojson").write_text(json.dumps(fc(strings)))
    if with_tables:
        (site / "gis" / "tables.geojson").write_text(json.dumps(fc(tables)))
    (site / "config" / "transform.json").write_text(json.dumps({"crs": CRS, "method": "similarity"}))
    (site / "config" / "pvc.json").write_text(json.dumps({"module": {"nom_power": 500}, "rack": {"type": "fixed_tilt", "tilt": 20, "tilt_given": True}}))
    return site, tables


def test_export_valid_and_complete(tmp_path):
    site, tables = _site(tmp_path)
    r = export_site(site)
    assert r.ok and r.path.exists() and r.zip_path.exists()
    assert r.counts["strings"] == 24 and r.counts["modules"] == 480 and r.counts["racks"] == 12
    assert r.counts["inverters"] == 2 and r.counts["combiners"] == 4 and not r.counts["synthetic"]
    # the official validators agree
    doc = etree.parse(str(r.path))
    assert etree.XMLSchema(etree.parse(str(SCHEMA_DIR / "pvcollada_schema_2.0.xsd"))).validate(doc)
    for s in ("structure", "references", "business"):
        assert isoschematron.Schematron(etree.parse(str(SCHEMA_DIR / f"pvcollada_{s}_2.0.sch"))).validate(doc)
    assert {"mppt_synthesized", "cable_length_straight_line", "module_positions_derived"} <= set(r.warnings)
    assert "fixed_tilt_assumed" not in r.warnings
    assert (site / "pvcollada" / "pvc_warnings.csv").exists()


def test_geometry_round_trip(tmp_path):
    from shapely.geometry import Polygon
    site, tables = _site(tmp_path)
    r = export_site(site)
    crs, racks = racks_from_pvc2(r.path)
    assert crs == CRS and len(racks) == len(tables)
    src = [Polygon(p) for _, p in tables]
    for g in racks.values():
        best = max(g.intersection(s).area / g.union(s).area for s in src)
        assert best > 0.97


def test_missing_inverter_is_synthesized_and_logged(tmp_path):
    site, _ = _site(tmp_path, with_inverter=False, with_tables=False)
    r = export_site(site)
    assert r.ok
    assert r.counts["synthetic"] == ["CT1-INV", "CT2-INV"]
    assert r.warnings["inverter_synthesized"] == 2 and r.warnings["rack_is_string_outline"] == 1
    assert r.counts["racks"] == 24


def test_indexed_reference_check_matches_official(tmp_path):
    site, _ = _site(tmp_path)
    r = export_site(site)
    sch = SCHEMA_DIR / "pvcollada_references_2.0.sch"
    official = isoschematron.Schematron(etree.parse(str(sch)))
    doc = etree.parse(str(r.path))
    assert refcheck(doc, sch) == [] and official.validate(doc)
    ml = next(doc.getroot().iter("{https://pvcollada.org/2026/XMLSchema}module_layout"))
    ml.set("url", "#missing")
    assert refcheck(doc, sch) and not official.validate(doc)


def test_hierarchy_queries(tmp_path):
    site, _ = _site(tmp_path)
    q = [sys.executable, str(SCRIPTS / "hierarchy_query.py")]
    out = subprocess.run(q + ["scope", str(site), "INV1"], capture_output=True, text=True, check=True).stdout
    assert "strings: 12" in out and "modules: 240" in out and "120.0 kWp" in out
    tags = tmp_path / "tags.csv"
    tags.write_text("tag\nPLANT.Inv-01.P\nPLANT.CB-1.1.I\nPLANT.CB 1.2.I\nPLANT.CB-2.1.I\nPLANT.CB-9.9.I\n")
    out = subprocess.run(q + ["gaps", str(site), str(tags)], capture_output=True, text=True, check=True).stdout
    assert "NOT monitored (no tag): 2" in out and "INV2" in out and "CB2.2" in out and "CB-9.9" in out
    # a revision with one combiner moved and one string removed
    site_b = tmp_path / "toy_b"
    subprocess.run(["cp", "-r", str(site), str(site_b)], check=True)
    rows = list(csv.DictReader(open(site_b / "hierarchy" / "hierarchy.csv")))
    rows = [r for r in rows if r["id"] != "CB1.1-T1-S1"]
    for r in rows:
        if r["id"] == "CB2.2":
            r["easting"] = str(float(r["easting"]) + 30)
    with open(site_b / "hierarchy" / "hierarchy.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    out = subprocess.run(q + ["diff", str(site), str(site_b)], capture_output=True, text=True, check=True).stdout
    assert "string        24 ->     23  (-1)" in out and "CB1.1: 3 -> 2" not in out
    assert "CB2.2: 30.0 m" in out and "CB1.1: 6 -> 5" in out
