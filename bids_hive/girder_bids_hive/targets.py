"""
Bersagli generici dei job pull (I3): un tool che lavora su un'intera cartella (per esempio uno staging da
validare con bids-validator, I4), non sulle sessioni.

E' l'unica superficie di bids_hive che un altro plugin importa: `register_target` nel proprio `load()`,
poi `launch` e `cancel` dalle proprie route REST. bids_hive non espone una route di lancio generica: il
plugin chiamante decide quali cartelle sono un bersaglio valido (`check`) e quali tool ammette.

Il job e' un normale job `diadema_pull` senza `sessionFolderId`: lo stato sta in `folder.diadema.<tool>`
della cartella bersaglio (stessi valori delle sessioni), lo scrive solo l'handler di questo modulo e
nessun item viene toccato. Nei kwargs va il riferimento alla cartella, non la lista dei file: per un
dataset intero supererebbe il limite del corpo del worker; il worker la percorre con il token dati.
"""

from bson import ObjectId
from girder import events
from girder.constants import AccessType
from girder.exceptions import RestException, ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from .pull_jobs import HANDLER
from .rest import _ACTIVE_STATUSES as _ACTIVE
from .rest import update_folder_from_job

_TARGETS = {}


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


def launch(kind, folder, tool, user, *, timeout=None, force=False):
    """Accoda un job `tool` sulla cartella; {"job_id", "status"}. 409 se un job e' gia' attivo (senza force)."""
    target = _target(kind, folder, tool, user)
    manifest = _manifest(tool)
    timeout = _timeout(manifest, timeout)
    size = subtree_size(folder)
    if target["max_bytes"] is not None and size > target["max_bytes"]:
        raise RestException(
            f"The dataset is too large for '{tool}' ({size} bytes, limit {target['max_bytes']}).", 413)

    # claim atomico (anti doppio lancio), come _claim_session per le sessioni
    query = {"_id": folder["_id"]}
    if not force:
        query[f"diadema.{tool}.status"] = {"$nin": list(_ACTIVE)}
    if Folder().update(query, {"$set": {f"diadema.{tool}.status": "queued"}}, multi=False).matched_count == 0:
        raise RestException(f"A '{tool}' job is already active on this folder. Use force to relaunch.", 409)
    folder_id = str(folder["_id"])
    previous = ((folder.get("diadema") or {}).get(tool) or {}).get("job_id")  # None vale anche "assente"
    job = None
    try:
        job = Job().createJob(
            title=f"{manifest['title']} – {folder['name']}",
            type=f"bids_hive.{tool}",
            user=user,
            handler=HANDLER,
            public=False,
            kwargs={"tool_id": tool, "timeout": timeout,
                    "target": {"kind": kind, "folder_id": folder_id, "size": size}},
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
    except Exception:
        # solo il proprio claim: un lancio forzato concorrente ha gia' scritto il suo job_id
        owned = str(job["_id"]) if job else previous
        Folder().update(
            {"_id": folder["_id"], f"diadema.{tool}.status": "queued", f"diadema.{tool}.job_id": owned},
            {"$set": {f"diadema.{tool}.status": "error"}}, multi=False)
        raise
    return {"job_id": str(job["_id"]), "status": "queued"}


def cancel(kind, folder, tool, user):
    """Annulla il job attivo del tool sulla cartella; {"job_id"}. 400 se non c'e' un job attivo."""
    _target(kind, folder, tool, user)
    state = ((folder.get("diadema") or {}).get(tool)) or {}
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
