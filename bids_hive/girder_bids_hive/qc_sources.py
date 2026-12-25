"""
Sorgenti dei casi di un insieme QC, in SOURCES: `regola` e' `f(user, filtri, regola) -> (casi, mancanti)`,
`batch` e' `f(user, batchId) -> (casi, mancanti, nascosti, motivi)`; il TSV si aggiunge li'. Tutto passa dai
permessi di lettura dell'utente.

Caso: {rootId, sessionFolderId, sub, ses, unit, layers[{role, itemId, name, contour, opacity, optional}]}.
`name` serve solo all'anteprima (dryRun): nel database vanno i soli id.
"""

import re

from bson import ObjectId
from girder.constants import AccessType
from girder.exceptions import RestException
from girder.models.folder import Folder
from girder.models.item import Item
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from . import cohort, variants
from .bids import bids_prefix
from .models.batch import DISPATCH_SKIPPED, DiademaBatch
from .rest import _SESSION_FOLDER_NAME_RE, _derivatives_root, _is_foreign_job, _manifest, _session_parts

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


def _output_items(job, folder, kwargs, tool, spec, prefix):
    """Item del file di output `spec` (`name` o `path`) nei derivati della variante del run."""
    try:
        _, root, root_type = _derivatives_root(job, folder)
    except RestException:
        return []
    top = variants.find_path(root, root_type,
                             ("derivatives", variants.pipeline_name(tool, kwargs), *_session_parts(kwargs)))
    if not top:
        return []
    if "path" in spec:
        *dirs, name = spec["path"].split("/")
        parent = variants.find_path(top, "folder", dirs)
        folder_ids = [parent["_id"]] if parent else []
    else:  # results.files: <sessione>/<datatype>/<prefisso><name>
        name = prefix + spec["name"]
        folder_ids = [top["_id"], *(f["_id"] for f in Folder().find(
            {"parentId": top["_id"], "parentCollection": "folder"}, fields=["_id"]))]
    return list(Item().find({"folderId": {"$in": folder_ids}, "name": name}))


def _usable(items, user):
    """Solo gli item con un file (un upload fallito lascia l'item vuoto) in cartelle leggibili."""
    items = [i for i in items if i and next(iter(Item().childFiles(i, limit=1)), None)]
    readable = {f["_id"] for f in Folder().findWithPermissions(
        {"_id": {"$in": [i["folderId"] for i in items]}}, user=user, level=AccessType.READ, fields=["_id"])}
    return [i for i in items if i["folderId"] in readable]


def from_batch(user, batch_id):
    """Casi dai run di una batch, con gli strati del blocco `qc` del manifest approvato del tool."""
    if not batch_id:
        raise RestException("batchId is required for the batch source.", 400)
    # creatore della batch o admin, come GET batch/:id/status
    batch = DiademaBatch().load(batch_id, user=user, level=AccessType.READ, exc=True)
    tool = batch["toolId"]
    qc = (_manifest(tool) or {}).get("qc")
    if not qc:
        raise RestException(f"The tool '{tool}' has no approved manifest with a qc block: approve one in "
                            "the Workers page first.", 400)
    cases, missing, hidden, seen = [], [], 0, set()
    for target in batch.get("targets") or []:
        fid = str(target.get("folderId") or "")
        if fid in seen:  # runBatch non deduplica: la stessa sessione due volte darebbe casi doppi
            continue
        seen.add(fid)
        folder = Folder().load(fid, force=True, exc=False) if ObjectId.is_valid(fid) else None
        if not folder or not Folder().hasAccess(folder, user=user, level=AccessType.READ):
            hidden += 1  # niente etichette, stato o motivo
            continue
        job_id = target.get("jobId")
        if not job_id and target.get("dispatch") == DISPATCH_SKIPPED:
            # saltata da skipCompleted: il job che ha scritto i risultati di questa variante, mai lo stato
            # della cartella (ultimo run, di qualunque variante)
            jobs = (target.get("existing") or {}).get("jobs") or []
            job_id = jobs[0]["jobId"] if jobs else (
                (target.get("legacy") or {}).get("jobId") if target.get("code") == "legacy_results" else None)
        job = Job().load(job_id, force=True, exc=False) if job_id and ObjectId.is_valid(str(job_id)) else None
        if job and not target.get("jobId") and _is_foreign_job(job, folder):
            job = None  # stato ereditato da una copia della cartella: e' il run di un'altra sessione
        kwargs = variants.job_kwargs(job) if job else {}
        pl, sl = kwargs.get("participant_label"), kwargs.get("session_label")
        sub = f"sub-{pl}" if pl else target.get("subjectLabel")
        ses = (f"ses-{sl}" if _SESSION_FOLDER_NAME_RE.match(folder["name"]) else None) if sl \
            else target.get("sessionLabel")

        def miss(reason, layer=None, count=0, base=None):
            spec = None if layer is None else qc["layers"][layer]
            missing.append({"sub": sub, "ses": ses, "sessionFolderId": folder["_id"], "baseItemId": base,
                            "overlay": layer, "reason": reason, "count": count,
                            "layer": spec and (spec.get("path") or spec.get("name") or spec.get("input")
                                               or "input image")})

        if not job or job["status"] != JobStatus.SUCCESS:
            miss("not_completed" if job else "not_run")
            continue
        try:  # il dataset della sessione, non un'eventuale radice esplicita dei derivati
            _, root, root_type = _derivatives_root({}, folder)
            root_id = root["_id"] if root_type == "folder" else None
        except RestException:
            root_id = None
        inputs = kwargs.get("inputs") or []
        # unit image: un caso per input del run; session: un caso, con tutti gli input fra cui scegliere
        for group in ([[i] for i in inputs] if qc["unit"] == "image" else [inputs]):
            layers, complete, base_id = [], True, None
            for index, spec in sorted(enumerate(qc["layers"]), key=lambda x: x[1]["role"] != "base"):
                if spec["from"] == "input":
                    found = [Item().load(i["item_id"], force=True, exc=False) for i in group
                             if "input" not in spec or i.get("role") == spec["input"]]
                else:
                    found = _output_items(job, folder, kwargs, tool, spec, bids_prefix(pl, sl))
                found = _usable(found, user)
                optional = spec.get("optional", False)
                if len(found) != 1:  # mai indovinare
                    if not optional:
                        miss("ambiguous" if found else "missing", index, len(found), base_id)
                        complete = False
                    continue
                if spec["role"] == "base":
                    base_id = found[0]["_id"]
                layers.append(_layer(spec["role"], found[0]["_id"], found[0]["name"], spec.get("contour", False),
                                     spec.get("opacity", 1.0 if spec["role"] == "base" else 0.5), optional))
            if complete:
                cases.append({"rootId": root_id, "sessionFolderId": folder["_id"], "sub": sub, "ses": ses,
                              "unit": qc["unit"], "layers": layers})
                if len(cases) > MAX_CASES:
                    raise RestException(f"More than {MAX_CASES} cases: launch smaller batches.", 400)
    return cases, missing, hidden, qc.get("reasons", [])


SOURCES = {"regola": from_rule, "batch": from_batch}
