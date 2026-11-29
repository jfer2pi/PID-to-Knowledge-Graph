#!/usr/bin/env python3
"""Questions over a converted site's hierarchy (converted_layouts/<site>/hierarchy/hierarchy.csv).

  scope <site> <id> [--geojson out.geojson]
      What an outage of <id> takes out: every inverter, combiner, string, table/tracker and module
      below it, with DC kWp when config/pvc.json gives the module power.
  gaps <site> <tags.csv> [--column NAME] [--levels inverter,combiner]
      Compare the hierarchy with a SCADA / historian tag list: items with no tag (not monitored)
      and tags that match nothing (mis-mapped or not on the drawing). Names are compared after
      normalising case, separators and leading zeros ("INV-01" = "Inv 1").
  diff <site_a> <site_b> [--move-m 5]
      Two versions of a site (design vs as-built, rev B vs rev C): items added and removed, parents
      that changed, child-count changes, and items that moved more than --move-m metres.

Every answer separates read items from derived ones using the hierarchy's own `derived` column.
"""
import argparse, csv, signal, json, math, re, sys
from collections import Counter, defaultdict
from pathlib import Path

PHYSICAL = {"tracker", "table", "structure", "row"}


def load(site):
    site = Path(site)
    rows = list(csv.DictReader(open(site / "hierarchy" / "hierarchy.csv", encoding="utf-8")))
    nodes = {r["id"]: r for r in rows}
    kids = defaultdict(list)
    for r in rows:
        kids[r.get("parent", "")].append(r["id"])
    cfg = {}
    if (site / "config" / "pvc.json").exists():
        cfg = json.loads((site / "config" / "pvc.json").read_text())
    return rows, nodes, kids, cfg


def truthy(v):
    return str(v).strip().lower() not in ("", "false", "0", "none", "nan")


def descendants(i, kids):
    out, stack = [], list(kids.get(i, []))
    while stack:
        c = stack.pop()
        out.append(c)
        stack.extend(kids.get(c, []))
    return out


def toks(s):
    """letters and numbers as separate tokens, leading zeros dropped: 'INV-01' and 'Inv 1' -> ('INV', '1')"""
    return tuple(str(int(t)) if t.isdigit() else t for t in re.findall(r"[A-Z]+|[0-9]+", str(s).upper()))


def norm(s):
    return "".join(toks(s))


def contains(tag, item):
    n = len(item)
    return n > 0 and any(tag[i:i + n] == item for i in range(len(tag) - n + 1))


def cmd_scope(a):
    rows, nodes, kids, cfg = load(a.site)
    if a.id not in nodes:
        close = [k for k in nodes if norm(k) == norm(a.id)]
        if not close:
            sys.exit(f"{a.id} is not in the hierarchy")
        a.id = close[0]
    d = descendants(a.id, kids)
    lv = Counter(nodes[x]["level"] for x in d)
    strings = [x for x in d if nodes[x]["level"] == "string"] or ([a.id] if nodes[a.id]["level"] == "string" else [])
    mods = sum(int(float(nodes[s].get("n_modules") or 0)) for s in strings)
    phys = sorted({nodes[s].get(k) for s in strings for k in ("table", "tracker", "structure") if nodes[s].get(k)})
    wp = (cfg.get("module") or {}).get("nom_power")
    print(f"Outage of {a.id} ({nodes[a.id]['level']}, path {nodes[a.id].get('path', '')}):")
    for k in ("inverter", "combiner", "circuit", "string"):
        if lv.get(k) or (k == "string" and strings):
            print(f"  {k}s: {lv.get(k, len(strings) if k == 'string' else 0)}")
    if phys:
        print(f"  tables/trackers touched: {len(phys)}")
    print(f"  modules: {mods}" + (f"  ->  {mods * wp / 1000:,.1f} kWp DC" if wp else "  (module power not in config/pvc.json)"))
    der = Counter(nodes[s].get("derived") for s in strings if truthy(nodes[s].get("derived")))
    if der:
        what = "; ".join(f"{n} {'derived' if str(k).lower() == 'true' else k}" for k, n in der.items())
        print(f"  derived parts among these strings: {what} (see qa_report.md)")
    if a.geojson:
        gj = json.load(open(Path(a.site) / "gis" / "strings.geojson"))
        keep = set(strings)
        gj["features"] = [f for f in gj["features"] if f["properties"].get("id") in keep]
        Path(a.geojson).write_text(json.dumps(gj))
        print(f"  wrote {len(gj['features'])} string outlines to {a.geojson}")


def cmd_gaps(a):
    rows, nodes, kids, cfg = load(a.site)
    levels = a.levels.split(",")
    tags = []
    with open(a.tags, encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        col = a.column or rd.fieldnames[0]
        tags = [r[col] for r in rd if r.get(col)]
    tagn = defaultdict(list)
    for t in tags:
        tagn[toks(t)].append(t)
    def keys(r):
        k = {toks(r["id"])}
        for c in ("name", "inverter", "combiner"):
            if r.get(c) and r["level"] == c:
                k.add(toks(r[c]))
        return k
    items = [r for r in rows if r["level"] in levels]
    # a tag "covers" an item when the item's normalised name appears inside the normalised tag
    found, unmon = {}, []
    tn = list(tagn)
    for r in items:
        ks = keys(r)
        hit = [t for t in tn if any(contains(t, k) for k in ks)]
        if hit:
            found[r["id"]] = hit
        else:
            unmon.append(r)
    used = {t for v in found.values() for t in v}
    orphan = [tagn[t][0] for t in tn if t not in used]
    print(f"{len(items)} {'/'.join(levels)} items, {len(tags)} tags")
    print(f"  monitored (tag found): {len(found)}")
    print(f"  NOT monitored (no tag): {len(unmon)}")
    for r in unmon[:40]:
        print(f"    {r['level']:9s} {r['id']}  ({r.get('path', '')})")
    print(f"  tags matching nothing in the hierarchy: {len(orphan)}")
    for t in orphan[:40]:
        print(f"    {t}")
    amb = {k: v for k, v in found.items() if len(v) > 1}
    if amb:
        print(f"  items matched by more than one tag (check the mapping): {len(amb)}")
        for k, v in list(amb.items())[:20]:
            print(f"    {k}: {', '.join(tagn[t][0] for t in v)}")


def cmd_diff(a):
    ra, na, ka, _ = load(a.site_a)
    rb, nb, kb, _ = load(a.site_b)
    A, B = set(na), set(nb)
    def lvl(ids, n):
        return Counter(n[i]["level"] for i in ids)
    print(f"{Path(a.site_a).name} -> {Path(a.site_b).name}")
    for lv in ("station", "inverter", "combiner", "circuit", "string"):
        ca, cb = lvl(A, na).get(lv, 0), lvl(B, nb).get(lv, 0)
        if ca or cb:
            print(f"  {lv:9s} {ca:6d} -> {cb:6d}  ({cb - ca:+d})")
    ma = sum(int(float(na[i].get("n_modules") or 0)) for i in A if na[i]["level"] == "string")
    mb = sum(int(float(nb[i].get("n_modules") or 0)) for i in B if nb[i]["level"] == "string")
    print(f"  modules   {ma:6d} -> {mb:6d}  ({mb - ma:+d})")
    added = sorted(B - A); removed = sorted(A - B)
    print(f"  added: {len(added)}  removed: {len(removed)}")
    for i in [x for x in removed if na[x]["level"] != "string"][:30]:
        print(f"    - {na[i]['level']} {i}")
    for i in [x for x in added if nb[x]["level"] != "string"][:30]:
        print(f"    + {nb[i]['level']} {i}")
    reparent = [i for i in A & B if na[i].get("parent") != nb[i].get("parent")]
    print(f"  re-parented: {len(reparent)}")
    for i in reparent[:30]:
        print(f"    {i}: {na[i].get('parent')} -> {nb[i].get('parent')}")
    count_change = []
    for i in A & B:
        if na[i]["level"] in ("string",) + tuple(PHYSICAL):
            continue
        x, y = len(ka.get(i, [])), len(kb.get(i, []))
        if x != y:
            count_change.append((i, x, y))
    print(f"  child-count changes: {len(count_change)}")
    for i, x, y in sorted(count_change)[:30]:
        print(f"    {i}: {x} -> {y}")
    moved = []
    for i in A & B:
        try:
            dx = float(na[i]["easting"]) - float(nb[i]["easting"]); dy = float(na[i]["northing"]) - float(nb[i]["northing"])
        except (KeyError, ValueError):
            continue
        d = math.hypot(dx, dy)
        if d > a.move_m and na[i]["level"] != "string":
            moved.append((d, i))
    print(f"  moved more than {a.move_m} m: {len(moved)}")
    for d, i in sorted(moved, reverse=True)[:30]:
        print(f"    {i}: {d:.1f} m")


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = ap.add_subparsers(dest="cmd", required=True)
p = sp.add_parser("scope"); p.add_argument("site"); p.add_argument("id"); p.add_argument("--geojson"); p.set_defaults(f=cmd_scope)
p = sp.add_parser("gaps"); p.add_argument("site"); p.add_argument("tags"); p.add_argument("--column"); p.add_argument("--levels", default="inverter,combiner"); p.set_defaults(f=cmd_gaps)
p = sp.add_parser("diff"); p.add_argument("site_a"); p.add_argument("site_b"); p.add_argument("--move-m", type=float, default=5.0); p.set_defaults(f=cmd_diff)
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
a = ap.parse_args()
a.f(a)
