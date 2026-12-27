"""
Bersagli generici dei job pull (I3): un tool che lavora su un'intera cartella (per esempio uno staging da
validare con bids-validator, I4), non sulle sessioni.

E' l'unica superficie di bids_hive che un altro plugin importa: `register_target` nel proprio `load()`,
poi `launch` e `cancel` dalle proprie route REST. bids_hive non espone una route di lancio generica: il
plugin chiamante decide quali cartelle sono un bersaglio valido (`check`) e quali tool ammette.

Il job e' un normale job `diadema_pull` senza `sessionFolderId`: lo stato sta in `folder.diadema.<tool>`
della cartella bersaglio (stessi valori delle sessioni), lo scrive solo l'handler di questo modulo e
nessun item viene toccato. Nei kwargs va il riferimento alla cartella, non la lista dei file: per un
dataset intero supererebbe il limite del corpo del worker; il worker la percorre col job token (`bids_hive/job/:id/files`).
"""

import json
import logging
import re

from bson import ObjectId
from girder import events
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.constants import AccessType, TokenScope
from girder.exceptions import RestException, ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from . import variants
from .pull_jobs import HANDLER
from .rest import _ACTIVE_STATUSES as _ACTIVE
from .rest import (
    _DERIVATIVE_NAME_RE,
    _derivatives_root,
    _drop_registry_host,
    _RUN_CONFIG_RE,
    _body_size,
    _can_write_derivatives,
    _ensure_derivative_dataset,
    _has_unsafe_keys,
    _is_dataset_root,
    _mark_superseded,
    _pipeline_folder,
    _record_version,
    _require_launcher,
    _running_pull_job,
    _store_body,
    _writable_folder,
    _write_provenance,
    update_folder_from_job,
)

logger = logging.getLogger(__name__)
_TARGETS = {}
# il riassunto sta nel documento della cartella (limite Mongo 16 MB): il report completo va come file
MAX_SUMMARY_BYTES = 256 * 1024
_FILE_DIRS = ("reports", "logs")
_DERIVATIVE_DIRS = ("root", "logs")  # job di gruppo: dentro derivatives/<pipeline> letta
# nella radice della pipeline il gruppo scrive solo le sue tabelle e i suoi report: nient'altro si sovrascrive
_GROUP_NAME_RE = re.compile(r"group_[A-Za-z0-9]+\.(tsv|html)")
_BIDSIGNORE = "logs/\nreports/\n"  # report e log dei tool sul dataset: non sono file BIDS


def register_target(kind, *, tools, check=None, max_bytes=None, level=AccessType.WRITE):
    """Dichiara un tipo di bersaglio.

    :param kind: nome con il prefisso del plugin, per esempio "bids_import.staging".
    :param tools: tool ammessi su questo bersaglio (serve anche un manifest approvato con mode dataset).
    :param check: `check(folder, user)`, solleva RestException se la cartella non e' un bersaglio valido.
    :param max_bytes: dimensione massima della cartella (tutto il sottoalbero), oltre e' un 413.
    :param level: accesso dell'utente richiesto sulla cartella.
    """
    from .rest import _TOOL_CONFIG

    if set(tools) & set(_TOOL_CONFIG):
        raise ValueError("Session tools cannot run on a target")
    # una nuova registrazione dello stesso kind la sostituisce: load() puo' girare piu' volte nei test
    _TARGETS[kind] = {"tools": tuple(tools), "check": check, "max_bytes": max_bytes, "level": level}


def subtree_size(folder):
    """Byte di tutti gli item del sottoalbero: in Girder `folder.size` conta solo gli item diretti."""
    ids, frontier = [folder["_id"]], [folder["_id"]]
    while frontier:
        frontier = [f["_id"] for f in Folder().find(
            {"parentId": {"$in": frontier}, "parentCollection": "folder"}, fields=["_id"])]
        ids += frontier
    rows = list(Item().collection.aggregate([
        {"$match": {"folderId": {"$in": ids}}},
        {"$group": {"_id": None, "size": {"$sum": "$size"}}},
    ]))
    return rows[0]["size"] if rows else 0


def _manifest(tool):
    from .settings import PluginSettings

    m = (Setting().get(PluginSettings.TOOL_MANIFESTS) or {}).get(tool)
    if not m or m["inputs"]["mode"] != "dataset":
        raise RestException(f"The tool '{tool}' has no approved manifest for whole datasets.", 400)
    return m


def _timeout(manifest, timeout):
    spec = manifest["params"].get("timeout")
    if spec is None:
        if timeout is not None:
            raise RestException("This tool takes no timeout.", 400)
        return None
    if timeout is None:
        return spec["default"]
    if not spec["min"] <= timeout <= spec["max"]:
        raise RestException(f"timeout must be between {spec['min']} and {spec['max']}.", 400)
    return timeout


def _target(kind, folder, tool, user):
    target = _TARGETS.get(kind)
    if target is None:
        raise RestException(f"Unknown target kind '{kind}'.", 400)
    if tool not in target["tools"]:
        raise RestException(f"The tool '{tool}' is not allowed on this target.", 400)
    Folder().requireAccess(folder, user=user, level=target["level"])
    if target["check"]:
        target["check"](folder, user)
    return target


LEGACY = "-"  # `variant` per derivatives/<base>, scritta prima delle varianti (come nel client)


def _group_input(folder, base, variant):
    """Variante letta dall'analisi di gruppo -> (nome, pipeline). Con una sola scelta la fa il server;
    con piu' di una (varianti e/o la cartella precedente le varianti) va indicata."""
    if variant != LEGACY:
        variants.validate_name(variant)
    top = variants.find_path(folder, "folder", ("derivatives",))
    found = []
    for f in Folder().find({"parentId": top["_id"], "parentCollection": "folder"}) if top else ():
        doc = f.get("diademaVariant") or {}
        name = doc["name"] if doc.get("tool") == base else LEGACY if f["name"] == base else None
        if name and Item().findOne({"folderId": f["_id"], "name": "dataset_description.json"}):
            found.append(name)
    found.sort()
    if variant and variant not in found:
        raise RestException(f"No results for variant '{variant}' of {base} in this dataset.", 400)
    if not variant and len(found) > 1:
        raise RestException(f"Several variants of {base} in this dataset: choose one with `variant` "
                            f"({', '.join(found)}; '{LEGACY}' is derivatives/{base}).", 400)
    variant = variant or (found[0] if found else None)
    variant = None if variant == LEGACY else variant
    return variant, variants.pipeline_name(base, {"variant": variant})


def launch(kind, folder, tool, user, *, timeout=None, force=False, variant=None):
    """Accoda un job `tool` sulla cartella; {"job_id", "status"}. 409 se un job e' gia' attivo (senza force)."""
    target = _target(kind, folder, tool, user)
    manifest = _manifest(tool)
    timeout = _timeout(manifest, timeout)
    # l'analisi di gruppo scarica solo gli IQM: la dimensione del dataset non conta
    derivative = manifest["inputs"].get("derivative")
    if derivative:
        variant, derivative = _group_input(folder, derivative, variant)
    elif variant:
        raise RestException("This tool takes no variant.", 400)
    size = 0 if derivative else subtree_size(folder)
    if target["max_bytes"] is not None and size > target["max_bytes"]:
        raise RestException(
            f"The dataset is too large for '{tool}' ({size} bytes, limit {target['max_bytes']}).", 413)

    if not _can_write_derivatives(Folder(), folder, "folder", derivative or tool, user):
        raise RestException("No write permission on the derivatives folder", 403)

    # claim atomico (anti doppio lancio), come _claim_session per le sessioni
    query = {"_id": folder["_id"]}
    if not force:
        query[f"diadema.{tool}.status"] = {"$nin": list(_ACTIVE)}
    folder_id = str(folder["_id"])
    state = (folder.get("diadema") or {}).get(tool) or {}
    previous = state.get("job_id")  # None vale anche "assente"
    if Folder().update(query, {"$set": {f"diadema.{tool}.status": "queued"}}, multi=False).matched_count == 0:
        active = (((Folder().load(folder["_id"], force=True).get("diadema") or {}).get(tool)) or {}).get("job_id")
        raise RestException(f"A '{tool}' job is already active on this folder (job {active}). Use force to relaunch.",
                            409, extra={"job_id": active})
    if force and state.get("status") in _ACTIVE and previous and ObjectId.is_valid(previous):
        old = Job().load(previous, force=True, exc=False)
        if old and (old.get("diademaTarget") or {}).get("folderId") == folder_id \
                and old["status"] not in (JobStatus.SUCCESS, JobStatus.ERROR, JobStatus.CANCELED):
            try:
                Job().cancelJob(old)
                Job().update({"_id": old["_id"]}, {"$set": {"diademaSupersededBy": ""}}, multi=False)
            except ValidationException:
                pass  # finito nel frattempo
    job = None
    try:
        job = Job().createJob(
            title=f"{manifest['title']} – {folder['name']}",
            type=f"bids_hive.{tool}",
            user=user,
            handler=HANDLER,
            public=False,
            kwargs={"tool_id": tool, "timeout": timeout,
                    "target": {"kind": kind, "folder_id": folder_id, "size": size},
                    **({"derivative": derivative} if derivative else {}),
                    **({"variant": variant} if variant else {})},
            otherFields={
                "tool": tool,
                "diademaCaps": [tool],
                "diademaTarget": {"kind": kind, "folderId": folder_id},
                # i derivati (report) vanno dentro la cartella bersaglio, anche nello spazio utente
                "diademaDerivativesRootId": folder_id,
                "meta": {"target": f"#folder/{folder_id}"},
            },
        )
        # stato e job_id insieme, prima di scheduleJob: un vecchio job (force) che si chiude fra il claim e
        # questo update puo' aver scritto 'error'; l'evento di claim deve gia' trovare il job_id giusto
        Folder().update({"_id": folder["_id"]}, {"$set": {
            f"diadema.{tool}.status": "queued", f"diadema.{tool}.job_id": str(job["_id"])}}, multi=False)
        Job().scheduleJob(job)
        if force:
            _mark_superseded(previous, str(job["_id"]))
    except Exception:
        # solo il proprio claim: un lancio forzato concorrente ha gia' scritto il suo job_id
        owned = str(job["_id"]) if job else previous
        Folder().update(
            {"_id": folder["_id"], f"diadema.{tool}.status": "queued", f"diadema.{tool}.job_id": owned},
            {"$set": {f"diadema.{tool}.status": "error"}}, multi=False)
        raise
    return {"job_id": str(job["_id"]), "status": "queued", **({"variant": variant} if variant else {})}


DATASET_KIND = "bids_hive.dataset"  # radice di un dataset BIDS: analisi di gruppo


def _check_dataset(folder, user):
    if not _is_dataset_root(folder):
        raise RestException("The folder is not the root of a BIDS dataset (no dataset_description.json).", 400)


def cancel(kind, folder, tool, user, *, job_id=None):
    """Annulla il job attivo del tool sulla cartella; {"job_id"}. 400 se non c'e' un job attivo,
    409 se `job_id` e' dato e il job corrente e' un altro."""
    _target(kind, folder, tool, user)
    state = ((folder.get("diadema") or {}).get(tool)) or {}
    if job_id and job_id != state.get("job_id"):
        raise RestException(f"Job {job_id} is not the current '{tool}' job of this folder.", 409)
    job_id = state.get("job_id")
    if state.get("status") not in _ACTIVE or not job_id:
        raise RestException(f"No active '{tool}' job on this folder.", 400)
    job = Job().load(ObjectId(job_id), force=True) if ObjectId.is_valid(job_id) else None
    mine = job and (job.get("diademaTarget") or {}).get("folderId") == str(folder["_id"])
    if mine and job["status"] not in (JobStatus.SUCCESS, JobStatus.ERROR, JobStatus.CANCELED):
        try:
            Job().cancelJob(job)  # lo stato della cartella lo scrive l'evento
            return {"job_id": job_id}
        except ValidationException:
            pass  # finito nel frattempo
    # job chiuso, sparito o di un'altra cartella (stato copiato): nessuno chiudera' piu' lo stato
    Folder().update(
        {"_id": folder["_id"], f"diadema.{tool}.job_id": job_id, f"diadema.{tool}.status": {"$in": list(_ACTIVE)}},
        {"$set": {f"diadema.{tool}.status": "cancelled"}},
        multi=False,
    )
    return {"job_id": job_id}


def _sync(event):
    """`jobs.job.update.after`: stato della cartella bersaglio guidato dal job (mai gli item)."""
    job = event.info["job"]
    target = job.get("diademaTarget")
    if job.get("handler") == HANDLER and target and not job.get("sessionFolderId"):
        update_folder_from_job(job, target["folderId"], job["tool"])


def bind():
    events.bind("jobs.job.update.after", "bids_hive_target", _sync)
    register_target(DATASET_KIND, tools=("mriqc-group",), check=_check_dataset)


# ── risultati dal worker (I3c) ───────────────────────────────────────────────


def _target_job(job_id):
    """(job, cartella bersaglio, tool) per il job token della richiesta; 409 se la cartella e' stata
    rilanciata o non e' piu' attiva per questo job (come le sessioni in _registered_pull_job)."""
    job = _running_pull_job(job_id)
    target = job.get("diademaTarget") or {}
    folder = Folder().load(target["folderId"], force=True, exc=False) if target.get("folderId") else None
    tool = job.get("tool")
    state = ((folder or {}).get("diadema") or {}).get(tool) or {}
    if state.get("job_id") != str(job["_id"]) or state.get("status") not in (*_ACTIVE, "completed"):
        raise RestException("Target relaunched or not active", 409)
    return job, folder, tool


def _kwargs(job):
    kwargs = job.get("kwargs") or {}
    return json.loads(kwargs) if isinstance(kwargs, str) else kwargs


def _owner_with_write(job, folder):
    """Il proprietario del job, con WRITE su bersaglio e derivati ricontrollato adesso: puo' averlo perso
    dopo il lancio."""
    from girder.models.user import User

    owner = User().load(job["userId"], force=True)
    pipeline = _kwargs(job).get("derivative") or job["tool"]
    if not (Folder().hasAccess(folder, user=owner, level=AccessType.WRITE)
            and _can_write_derivatives(Folder(), folder, "folder", pipeline, owner)):
        raise RestException("The owner no longer has WRITE on the target", 403)
    return owner


class TargetResults(Resource):
    """Rotte dei risultati dei job sui bersagli; registrate da `DiademaResource` sotto /bids_hive."""

    # access.token: il chiamante e' un worker col job token; l'autorizzazione vera e' in _target_job
    @access.token
    @autoDescribeRoute(
        Description("Uploads a file (raw body) of a target job under derivatives/<tool>/<dir>/ of the target.")
        .param("jobId", "Job ID", paramType="path")
        .param("name", "File name", required=True)
        .param("dir", "reports | logs (group analysis: root | logs)", required=True)
        .errorResponse("Invalid name or dir", 400)
        .errorResponse("Invalid token or permissions lost", 403)
        .errorResponse("Job not active", 409)
        .errorResponse("File too large", 413)
    )
    def uploadFile(self, jobId, name, dir):
        job, folder, tool = _target_job(jobId)
        derivative = _kwargs(job).get("derivative")  # scritto dal server al lancio, mai dal worker
        dirs = _DERIVATIVE_DIRS if derivative else _FILE_DIRS
        valid = _GROUP_NAME_RE.fullmatch(name) if dir == "root" \
            else _DERIVATIVE_NAME_RE.fullmatch(name) or _RUN_CONFIG_RE.fullmatch(name)
        if dir not in dirs or not valid:
            raise RestException("Invalid name or dir", 400)
        size = _body_size()
        owner = _owner_with_write(job, folder)
        parent = _pipeline_folder(folder, "folder", derivative or tool, owner)
        parent = _writable_folder(parent, () if dir == "root" else (dir,), owner)
        item = _store_body(parent, name, size, owner, job)
        variants.stamp(item, job)
        return {"item_id": str(item["_id"])}

    @access.token
    @autoDescribeRoute(
        Description("Records the summary of a target job: target folder -> completed.")
        .param("jobId", "Job ID", paramType="path")
        .jsonParam("data", "{results: {...}}", paramType="body", requireObject=True)
        .errorResponse("Invalid body", 400)
        .errorResponse("Invalid token or permissions lost", 403)
        .errorResponse("Job not active", 409)
        .errorResponse("Summary too large", 413)
    )
    def postResults(self, jobId, data):
        job, folder, tool = _target_job(jobId)
        results = data.get("results")
        if not isinstance(results, dict) or set(data) != {"results"}:
            raise RestException("The body must be {results: {...}}", 400)
        if _has_unsafe_keys(results):
            raise RestException("Disallowed keys in the results", 400)
        _drop_registry_host(results)
        if len(json.dumps(results)) > MAX_SUMMARY_BYTES:
            raise RestException("Summary too large: send the full report as a file", 413)
        owner = _owner_with_write(job, folder)
        key = f"diadema.{tool}"
        variant = _kwargs(job).get("variant")
        res = Folder().update(
            {"_id": folder["_id"], f"{key}.job_id": str(job["_id"]),
             f"{key}.status": {"$in": [*_ACTIVE, "completed"]}},
            {"$set": {f"{key}.results": results, f"{key}.status": "completed",
                      **({f"{key}.variant": variant} if variant else {})},
             "$unset": {f"{key}.error": "", **({} if variant else {f"{key}.variant": ""})}},
            multi=False,
        )
        if res.matched_count == 0:
            raise RestException("Target no longer active", 409)
        _record_version(str(job["_id"]), tool, results)
        derivative = _kwargs(job).get("derivative")
        if not derivative:  # la pipeline letta ha gia' il suo dataset_description
            try:
                _ensure_derivative_dataset(job, folder, tool, results, bidsignore=_BIDSIGNORE, new_version=True)
            except Exception as e:  # i risultati sono gia' scritti: un errore qui non li annulla
                logger.warning("[bids_hive] dataset_description not written (job=%s): %s", job["_id"],
                               type(e).__name__)
        try:
            _, root, root_type = _derivatives_root(job, folder)
            _write_provenance(_pipeline_folder(root, root_type, derivative or tool, owner), owner, job,
                              results.get(f"{tool}_version"), results)
        except Exception as e:  # la provenienza resta sugli item
            logger.warning("[bids_hive] provenance file not written (job=%s): %s", job["_id"], type(e).__name__)
        return {"completed": True}


class DatasetTools(Resource):
    """Lancio dei tool sull'intero dataset di bids_hive; registrate da `DiademaResource`."""

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Runs a dataset level tool (mriqc-group) on the root of a BIDS dataset.")
        .modelParam("folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path")
        .param("toolId", "Tool: mriqc-group", paramType="path")
        .param("timeout", "Timeout in seconds. Empty: the manifest default", required=False, dataType="integer")
        .param("force", "Cancel the active job and run again", required=False, dataType="boolean", default=False)
        .param("variant", "Variant of the derivatives read by the group analysis", required=False, default="")
        .errorResponse("Not a dataset root, or tool not available", 400)
        .errorResponse("Job already active", 409)
    )
    def run(self, folder, toolId, timeout, force, variant):
        _require_launcher(self.getCurrentUser())
        return launch(DATASET_KIND, folder, toolId, self.getCurrentUser(), timeout=timeout, force=force,
                      variant=variant)

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancels the active dataset level job.")
        .modelParam("folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path")
        .param("toolId", "Tool: mriqc-group", paramType="path")
        .param("jobId", "Cancel only if this is still the current job of the folder", required=False)
        .errorResponse("The job is not the current one", 409)
    )
    def cancelRun(self, folder, toolId, jobId):
        _require_launcher(self.getCurrentUser())
        return cancel(DATASET_KIND, folder, toolId, self.getCurrentUser(), job_id=jobId)


def bind_routes(resource):
    dataset = DatasetTools()
    resource.route("POST", ("dataset", ":folderId", "run", ":toolId"), dataset.run)
    resource.route("POST", ("dataset", ":folderId", "cancel", ":toolId"), dataset.cancelRun)
    results = TargetResults()
    resource.route("POST", ("job", ":jobId", "target", "file"), results.uploadFile)
    resource.route("POST", ("job", ":jobId", "target", "results"), results.postResults)
