#!/usr/bin/env python3
"""Export converted_layouts/<site> to PVCollada 2.0 (.pvc2 and zipped .pvz2), validated offline.

Usage:
    python pvc_export.py <converted_layouts/site> [<site> ...] [--config pvc.json] [--out DIR]

Component ratings, rack type, tilt and module rows come from <site>/config/pvc.json when present
(same keys as pvgeo.pvcollada.DEFAULT_CONFIG). Everything the drawing does not give is written
with a warning code to pvcollada/pvc_warnings.csv and pvcollada/pvc_export_report.md.
Exit status is 0 even if one site fails: the summary line says so.
"""
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvgeo.pvcollada import export_site

ap = argparse.ArgumentParser()
ap.add_argument("sites", nargs="+")
ap.add_argument("--config")
ap.add_argument("--out")
a = ap.parse_args()
cfg = json.loads(Path(a.config).read_text()) if a.config else None
for s in a.sites:
    out = Path(a.out) / Path(s).name if a.out else None
    r = export_site(s, cfg, out)
    print(f"{Path(s).name}: {r.summary_line()}")
