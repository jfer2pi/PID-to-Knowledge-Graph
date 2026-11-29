"""Indexed equivalent of ``pvcollada_references_2.0.sch`` for large files.

The official references Schematron resolves every reference with a document-wide XPath scan
(``//pv:instance_rack_ref[@id=$x]`` for each of the module_layout elements), which is quadratic:
about a minute for 20,000 module positions and hours for 200,000. This module reads the same
.sch file, recognises its four rule patterns, and checks them with dictionaries. If the .sch holds a
rule it does not recognise, ``check`` returns ``None`` and the caller must run the official
Schematron instead, so a schema update can never be skipped silently.
"""
from __future__ import annotations

import re
from collections import defaultdict
from lxml import etree

SCH = "{http://purl.oclc.org/dsdl/schematron}"
NS = {"collada": "http://www.collada.org/2008/03/COLLADASchema", "pv": "https://pvcollada.org/2026/XMLSchema"}


def _q(name):
    pre, local = name.split(":")
    return "{%s}%s" % (NS[pre], local)


def parse_rules(sch_path):
    rules = []
    for r in etree.parse(str(sch_path)).iter(SCH + "rule"):
        ctx = r.get("context")
        lets = {l.get("name"): l.get("value") for l in r.iter(SCH + "let")}
        test = next(r.iter(SCH + "assert")).get("test")
        m = re.fullmatch(r"\$referenced_geom//(pv:\w+)", test)
        if m and lets.get("instance_geom") == "ancestor::collada:instance_geometry":
            rules.append(("geom_has", _q(ctx), _q(m[1]))); continue
        m = re.fullmatch(r"\$referenced_node//(pv:\w+)", test)
        if m and lets.get("instance_node") == "ancestor::collada:instance_node":
            rules.append(("node_has", _q(ctx), _q(m[1]))); continue
        m = re.fullmatch(r"//(pv:\w+)\[@id=\$(\w+)\]", test)
        mc = re.fullmatch(r"(pv:\w+)\[@(\w+)\]", ctx)
        if m and mc:
            val = lets.get(m[2], "")
            if val == f"substring-after(@{mc[2]}, '#')":
                rules.append(("ref", _q(mc[1]), mc[2], True, _q(m[1]))); continue
            if val == f"@{mc[2]}":
                rules.append(("ref", _q(mc[1]), mc[2], False, _q(m[1]))); continue
        if m and ctx == "pv:rack/pv:module_id" and lets.get(m[2]) == ".":
            rules.append(("text_ref", _q("pv:module_id"), _q(m[1]))); continue
        if ctx == "pv:instance_inverter/pv:mppts/pv:mppt[@url]":
            rules.append(("mppt", None)); continue
        return None
    return rules


def check(doc, sch_path):
    """List of failure strings, or None when the rules are not all understood."""
    rules = parse_rules(sch_path)
    if rules is None:
        return None
    root = doc.getroot()
    ids = defaultdict(set)                       # tag -> ids
    geom_has, node_has = defaultdict(set), defaultdict(set)
    for e in root.iter():
        if not isinstance(e.tag, str):
            continue
        i = e.get("id")
        if i:
            ids[e.tag].add(i)
    for g in root.iter("{%s}geometry" % NS["collada"]):
        geom_has[g.get("id")] = {e.tag for e in g.iter() if isinstance(e.tag, str)}
    for n in root.iter("{%s}node" % NS["collada"]):
        if n.get("id"):
            node_has[n.get("id")] = {e.tag for e in n.iter() if isinstance(e.tag, str)}
    fails = []
    for rule in rules:
        kind = rule[0]
        if kind == "geom_has":
            _, ctx, need = rule
            for e in root.iter(ctx):
                ig = next((a for a in e.iterancestors("{%s}instance_geometry" % NS["collada"])), None)
                gid = (ig.get("url") or "").split("#", 1)[-1] if ig is not None else ""
                if need not in geom_has.get(gid, ()):
                    fails.append(f"{etree.QName(ctx).localname} -> geometry '{gid}' has no {etree.QName(need).localname}")
        elif kind == "node_has":
            _, ctx, need = rule
            for e in root.iter(ctx):
                inn = next((a for a in e.iterancestors("{%s}instance_node" % NS["collada"])), None)
                nid = (inn.get("url") or "").split("#", 1)[-1] if inn is not None else ""
                if need not in node_has.get(nid, ()):
                    fails.append(f"{etree.QName(ctx).localname} -> node '{nid}' has no {etree.QName(need).localname}")
        elif kind == "ref":
            _, ctx, attr, hashed, target = rule
            for e in root.iter(ctx):
                v = e.get(attr)
                if v is None:
                    continue
                key = v.split("#", 1)[1] if hashed and "#" in v else ("" if hashed else v)
                if key not in ids[target]:
                    fails.append(f"{etree.QName(ctx).localname}/@{attr}='{v}' has no {etree.QName(target).localname} with that id")
        elif kind == "text_ref":
            _, ctx, target = rule
            for e in root.iter(ctx):
                if (e.text or "").strip() not in ids[target]:
                    fails.append(f"module_id '{e.text}' has no module with that id")
        elif kind == "mppt":
            for m in root.iter(_q("pv:mppt")):
                if m.get("url") is None or m.getparent().tag != _q("pv:mppts") or m.getparent().getparent().tag != _q("pv:instance_inverter"):
                    continue
                inv_id = (m.getparent().getparent().get("url") or "").split("#", 1)[-1]
                comp = [c for c in root.iter(_q("pv:inverter")) if c.get("id") == inv_id]
                sid = m.get("url").split("#", 1)[-1]
                if not any(x.get("sid") == sid for c in comp for x in c.iterfind("pv:mppts/pv:mppt", NS)):
                    fails.append(f"mppt url '{m.get('url')}' not in inverter '{inv_id}'")
    return fails[:50]
