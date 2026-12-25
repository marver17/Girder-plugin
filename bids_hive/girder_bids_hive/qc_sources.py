"""
Sorgenti dei casi di un insieme QC. Ogni sorgente e' `f(user, filtri, regola) -> (casi, mancanti)` e sta in
SOURCES: TSV e batch si aggiungono li'. Tutto passa dai permessi di lettura dell'utente.

Caso: {rootId, sessionFolderId, sub, ses, unit, layers[{role, itemId, name, contour, opacity, optional}]}.
`name` serve solo all'anteprima (dryRun): nel database vanno i soli id.
"""

import re

from bson import ObjectId
from girder.constants import AccessType
from girder.exceptions import RestException
from girder.models.folder import Folder
from girder.models.item import Item

from . import cohort

MAX_CASES = 2000  # shortcut: tetto per insieme; oltre, restringere con i filtri
_MAX_OVERLAYS = 8
_WORD = re.compile(r"[A-Za-z0-9]{1,32}")
_PIPELINE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def _check(ok, what):
    if not ok:
        raise RestException(f"Invalid rule: {what}", 400)


def _selector(spec, extra=()):
    _check(isinstance(spec, dict) and set(spec) <= {"suffix", "entities", *extra}, "unknown keys")
    _check(isinstance(spec.get("suffix"), str) and _WORD.fullmatch(spec["suffix"]), "suffix")
    entities = spec.get("entities", {})
    _check(isinstance(entities, dict) and all(
        _WORD.fullmatch(k) and k not in ("sub", "ses") and isinstance(v, str) and _WORD.fullmatch(v)
        for k, v in entities.items()), "entities")
    return {**spec, "entities": entities}


def _parse_rule(rule):
    _check(isinstance(rule, dict) and set(rule) <= {"base", "overlays"}, "expected base and overlays")
    base = _selector(rule.get("base"))
    overlays = rule.get("overlays", [])
    _check(isinstance(overlays, list) and len(overlays) <= _MAX_OVERLAYS, "overlays")
    out = []
    for spec in overlays:
        spec = _selector(spec, ("pipeline", "role", "contour", "opacity", "optional"))
        spec = {"role": "overlay", "contour": False, "opacity": 0.5, "optional": False, "pipeline": None, **spec}
        _check(spec["role"] in ("overlay", "labels"), "role must be overlay or labels")
        _check(isinstance(spec["contour"], bool) and isinstance(spec["optional"], bool), "contour/optional")
        opacity = spec["opacity"]
        _check(type(opacity) in (int, float) and 0 <= opacity <= 1, "opacity")
        pipeline = spec["pipeline"]
        _check(pipeline is None or (isinstance(pipeline, str) and _PIPELINE.fullmatch(pipeline)), "pipeline")
        out.append(spec)
    return base, out


def _parse_name(name):
    """(entita', suffisso) di un nome NIfTI BIDS, altrimenti None."""
    if not cohort._BIDS_NAME.fullmatch(name):
        return None
    *pairs, suffix = name.split(".")[0].split("_")
    return dict(p.split("-", 1) for p in pairs), suffix


def _matches(parsed, spec, sub, ses):
    entities, suffix = parsed
    return (suffix == spec["suffix"] and entities["sub"] == sub[4:] and entities.get("ses") == (ses and ses[4:])
            and all(entities.get(k) == v for k, v in spec["entities"].items()))


def _subfolders(parent_ids, user, name=None):
    query = {"parentId": {"$in": parent_ids}, "parentCollection": "folder"}
    if name:
        query["name"] = name
    return list(Folder().findWithPermissions(query, user=user, level=AccessType.READ, fields=["name"]))


def _derivative_images(user, root_id, pipeline, sub, ses):
    """[(itemId, nome)] leggibili in derivatives/<pipeline>/<sub>[/<ses>]/**."""
    ids = [ObjectId(root_id)]
    for name in ("derivatives", pipeline, sub, *([ses] if ses else [])):
        ids = [f["_id"] for f in _subfolders(ids, user, name)]
    found, frontier = list(ids), ids
    for _ in range(3):  # datatype e poco piu'
        frontier = [f["_id"] for f in _subfolders(frontier, user)
                    if ses or not f["name"].startswith("ses-")] if frontier else []
        found += frontier
    return [(i["_id"], i["name"]) for i in Item().find({"folderId": {"$in": found}}, fields=["name"])]


def _pick(candidates, base_entities):
    """(il solo candidato compatibile, preferendo run/acq uguali alla base, motivo dello scarto, quanti si
    contendevano il posto)."""
    ok = [c for c in candidates if all(
        c[2].get(k) is None or base_entities.get(k) is None or c[2][k] == base_entities[k] for k in ("run", "acq"))]
    same = [c for c in ok if all(c[2].get(k) == base_entities.get(k) for k in ("run", "acq"))]
    pool = same or ok
    if len(pool) == 1:
        return pool[0], None, 1
    return None, "ambiguous" if pool else "missing", len(pool or candidates)


def _tells_apart(entities, base, others):
    """True se il candidato porta, per ogni altra base della sessione, un'entita' che la distingue da questa."""
    return all(any(k in entities and entities[k] == base.get(k) != other.get(k) for k in {*base, *other})
               for other in others)


def _layer(role, item_id, name, contour=False, opacity=1.0, optional=False):
    return {"role": role, "itemId": item_id, "name": name, "contour": contour, "opacity": opacity,
            "optional": optional}


def from_rule(user, filters, rule):
    base, overlays = _parse_rule(rule)
    _, rows = cohort.search(user, {**filters, "suffix": None})
    # per sessione, su tutte le immagini e non solo sulle righe filtrate: {itemId: entita' delle basi} e overlay
    # grezzi (che non seguono i filtri della base: stesso dataset, soggetto e sessione)
    raw, bases = {}, {}
    if overlays:
        everything = cohort.search(user, {"rootFolder": filters.get("rootFolder")})[1]
        names = {i["_id"]: i["name"] for i in Item().find(
            {"_id": {"$in": [ObjectId(r["itemId"]) for r in everything]}}, fields=["name"])}
        for row in everything:
            item_id, key = ObjectId(row["itemId"]), (row["rootId"], row["sub"], row["ses"])
            raw.setdefault(key, []).append((item_id, names[item_id]))
            parsed = _parse_name(names[item_id])
            if parsed and _matches(parsed, base, row["sub"], row["ses"]):
                bases.setdefault(key, {})[item_id] = parsed[0]
    base_names = {i["_id"]: i["name"] for i in Item().find(
        {"_id": {"$in": [ObjectId(r["itemId"]) for r in rows]}}, fields=["name"])}
    cases, missing, derived = [], [], {}
    for row in rows:
        item_id, sub, ses = ObjectId(row["itemId"]), row["sub"], row["ses"]
        parsed = _parse_name(base_names[item_id])
        if not row["rootId"] or not parsed or not _matches(parsed, base, sub, ses):
            continue
        layers, complete = [_layer("base", item_id, base_names[item_id])], True
        for index, spec in enumerate(overlays):
            key = (row["rootId"], sub, ses)
            if spec["pipeline"]:
                cache = (*key, spec["pipeline"])
                if cache not in derived:
                    derived[cache] = _derivative_images(user, row["rootId"], spec["pipeline"], sub, ses)
                images = derived[cache]
            else:
                images = raw.get(key, [])
            candidates = [(i, n, p[0]) for i, n in images
                          if i != item_id and (p := _parse_name(n)) and _matches(p, spec, sub, ses)]
            found, reason, count = _pick(candidates, parsed[0])
            others = [e for i, e in bases.get(key, {}).items() if i != item_id]
            if found and not _tells_apart(found[2], parsed[0], others):
                found, reason = None, "ambiguous"
            if found:
                layers.append(_layer(spec["role"], found[0], found[1], spec["contour"], spec["opacity"],
                                     spec["optional"]))
            else:
                missing.append({"sub": sub, "ses": ses, "baseItemId": item_id, "overlay": index, "reason": reason,
                                "count": count})
                complete = complete and spec["optional"]
        if complete:
            cases.append({
                "rootId": ObjectId(row["rootId"]),
                "sessionFolderId": ObjectId(row["sessionFolderId"]) if row["sessionFolderId"] else None,
                "sub": sub, "ses": ses, "unit": "image", "layers": layers})
            if len(cases) > MAX_CASES:
                raise RestException(f"More than {MAX_CASES} cases: narrow the filters.", 400)
    return cases, missing


SOURCES = {"regola": from_rule}
