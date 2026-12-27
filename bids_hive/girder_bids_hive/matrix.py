"""
`GET /bids_hive/dataset/:id/matrix`: le unita' di acquisizione di un dataset (ses-*, o sub-* senza sessioni)
con dati e stato dei tool in una sola risposta.

Permessi: READ sulla radice, poi si scende solo nelle cartelle leggibili (clausola ACL nella query, una per
livello, come la coorte). Una sottocartella senza READ non esiste per chi chiede: ne' righe ne' conteggi.
Gli item hanno i permessi della loro cartella.
"""

import re

from bson import ObjectId
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import getCurrentUser
from girder.constants import AccessType, TokenScope
from girder.exceptions import RestException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from .bids import DATATYPES, _in_skipped_dir
from .cohort import _children, _session_tools
from .rest import _CONTRAST_RE, _SESSION_FOLDER_NAME_RE, _SKIP_DIRS, _SUBJECT_FOLDER_NAME_RE, _TOOL_CONFIG, _is_dataset_root

_MAX_DEPTH = 8
_NIFTI_RE = re.compile(r"\.nii(\.gz)?$", re.IGNORECASE)
# motivi d'attesa scritti dal server (pull_jobs): altro testo nel progresso di un job non esce
_WAITING = ("No enabled worker offers", "A worker offers a manifest", "Waiting for a worker", "Worker lost",
            "Worker terminated", "Worker revoked", "Time limit exceeded")
_TOTAL = {"completed": "completed", "error": "failed", "queued": "queued", "running": "running",
          "processing": "running", "uploading": "running", "cancelling": "running"}  # il resto e' "none"


def _natural(name):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name or "")]


def _tools():
    from .settings import PluginSettings

    approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
    return [{"id": t, "title": (approved.get(t) or {}).get("title") or _TOOL_CONFIG[t]["title_prefix"]}
            for t in _session_tools()]


def _tree(root, user):
    """(unita', soggetti misti, {folderId: (indice unita' | None, datatype | None)}, numero di soggetti)."""
    subjects = sorted((f for f in _children([root["_id"]], user) if _SUBJECT_FOLDER_NAME_RE.match(f["name"])),
                      key=lambda f: _natural(f["name"]))
    children = {s["_id"]: [] for s in subjects}
    for f in _children(list(children), user):
        children[f["parentId"]].append(f)

    units, mixed = [], []
    places = {root["_id"]: (None, None)}
    frontier = {}

    def _enter(folder, unit, datatype):
        if folder["name"] in _SKIP_DIRS or folder["name"].startswith("."):
            return
        places[folder["_id"]] = frontier[folder["_id"]] = (unit, datatype)

    def _unit(folder, subject, session):
        units.append((folder, subject, session))
        return len(units) - 1

    for sub in subjects:
        kids = children[sub["_id"]]
        sessions = sorted((f for f in kids if _SESSION_FOLDER_NAME_RE.match(f["name"])),
                          key=lambda f: _natural(f["name"]))
        direct = [f["name"] for f in kids if f["name"] in DATATYPES]
        # come bids.is_unit: il soggetto e' un'unita' con cartelle di datatype e nessuna ses-*
        whole = _unit(sub, sub["name"], None) if direct and not sessions else None
        places[sub["_id"]] = (whole, None)
        if sessions and direct:
            mixed.append({"subject": sub["name"], "folders": sorted(direct)})
        index = {s["_id"]: _unit(s, sub["name"], s["name"]) for s in sessions}
        for f in kids:
            _enter(f, index.get(f["_id"], whole), f["name"] if f["name"] in DATATYPES else None)

    for _ in range(_MAX_DEPTH):
        if not frontier:
            break
        parents, frontier = frontier, {}
        for f in _children(list(parents), user):
            unit, datatype = parents[f["parentId"]]
            _enter(f, unit, datatype or (f["name"] if f["name"] in DATATYPES else None))
    return units, mixed, places, len(subjects)


def _jobs(units, tools):
    """{job_id: job} dei job registrati sulle unita', in una query."""
    ids = [ObjectId(i) for folder, _, _ in units for t in tools
           if ObjectId.is_valid(i := str(((folder.get("diadema") or {}).get(t) or {}).get("job_id")))]
    return {str(j["_id"]): j for j in Job().collection.find(
        {"_id": {"$in": ids}}, ["sessionFolderId", "status", "updated", "progress.message", "diademaToolVersion"])}


def _status(folder, tool, state, jobs):
    job = jobs.get(str(state.get("job_id")))
    if job and job.get("sessionFolderId") != str(folder["_id"]):
        job = None
    status, error = state.get("status"), state.get("error") or {}
    message, updated = None, (job or {}).get("updated")
    if status == "error":
        message = str(error.get("message") or "")[:200] or None  # gia' filtrato da update_folder_from_job
        updated = updated or error.get("timestamp")
    elif status == "queued" and job and job.get("status") == JobStatus.QUEUED:
        said = str((job.get("progress") or {}).get("message") or "")
        message = said[:200] if said.startswith(_WAITING) else None
    # versione dal job (scritta con i risultati); i risultati sulla cartella valgono solo se completata
    results = (state.get("results") or {}) if status == "completed" else {}
    version = (job or {}).get("diademaToolVersion") or results.get(f"{tool}_version")
    return {"status": status, "message": message, "updated": updated,
            "version": str(version)[:200] if version else None}


def matrix(root, user):
    units, mixed, places, subjects = _tree(root, user)
    tools = _tools()
    ids = [t["id"] for t in tools]
    jobs = _jobs(units, ids)

    sizes, data, datatypes, total = [0] * len(units), [{} for _ in units], {}, 0
    contrast = [{} for _ in units]  # immagini `ce-` per suffisso (gia' nei conteggi): i ruoli non le scelgono
    for item in Item().find({"folderId": {"$in": list(places)}}, fields=["folderId", "name", "size", "nifti.files"]):
        unit, datatype = places[item["folderId"]]
        total += item.get("size") or 0
        if unit is not None:
            sizes[unit] += item.get("size") or 0
        if datatype and (_NIFTI_RE.search(item["name"]) or "nifti" in item):
            datatypes[datatype] = datatypes.get(datatype, 0) + 1
            if unit is not None:
                suffix = item["name"].split(".")[0].rsplit("_", 1)[-1]
                counts = data[unit].setdefault(datatype, {})
                counts[suffix] = counts.get(suffix, 0) + 1
                if _CONTRAST_RE.search(item["name"]):
                    contrast[unit][suffix] = contrast[unit].get(suffix, 0) + 1

    totals = {t: dict.fromkeys(("completed", "failed", "running", "queued", "none"), 0) for t in ids}
    rows = []
    for i, (folder, subject, session) in enumerate(units):
        state = folder.get("diadema") or {}
        status = {t: _status(folder, t, state[t], jobs) for t in ids if (state.get(t) or {}).get("status")}
        for t in ids:
            totals[t][_TOTAL.get(status.get(t, {}).get("status"), "none")] += 1
        rows.append({"id": str(folder["_id"]), "subject": subject, "session": session,
                     "datatypes": data[i], "ce": contrast[i], "sizeBytes": sizes[i], "status": status})

    return {
        "dataset": {"id": str(root["_id"]), "name": root["name"], "subjects": subjects,
                    "sessions": sum(1 for u in units if u[2]), "datatypes": datatypes, "sizeBytes": total},
        "tools": tools,
        "units": rows,
        "mixedSubjects": mixed,
        "totals": totals,
    }


@access.user(scope=TokenScope.DATA_READ)
@autoDescribeRoute(
    Description("Acquisition units of a BIDS dataset (sessions, or subjects without sessions) with their data "
                "and tool status, in one response.")
    .modelParam("id", "The dataset root folder.", model=Folder, level=AccessType.READ, destName="folder")
    .errorResponse("Not a raw BIDS dataset root", 400)
    .errorResponse("Read access denied", 403)
)
def datasetMatrix(folder):
    # stesso criterio di bids_import (campo `bids`): la cartella con dataset_description.json
    if not _is_dataset_root(folder) or _in_skipped_dir(folder):
        raise RestException("Not a raw BIDS dataset root (no dataset_description.json, or a derivative).", 400)
    return matrix(folder, getCurrentUser())


def bind_routes(resource):
    resource.route("GET", ("dataset", ":id", "matrix"), datasetMatrix)
