"""
REST API per BIDS Hive: lancio, cancellazione, reset e risultati dei tool
(MRIQC, FreeSurfer, LST-AI) a livello di sessione BIDS e di batch.
"""

import json
import logging
import os
import re

import cherrypy
from bson import ObjectId
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, getCurrentToken, getCurrentUser
from girder.constants import AccessType, TokenScope
from girder.exceptions import AccessException, RestException, ValidationException
from girder.models.collection import Collection
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.notification import Notification
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from . import variants
from .bids import cached, load_folder, memo
from .bids import SESSION_FOLDER_NAME_RE as _SESSION_FOLDER_NAME_RE
from .bids import SUBJECT_FOLDER_NAME_RE as _SUBJECT_FOLDER_NAME_RE
from .bids import SKIP_DIRS as _SKIP_DIRS
from .bids import bids_prefix, direct_data_folders, is_unit, session_label, unit_error
from .bids import is_dataset_root as _is_dataset_root

from .pull_jobs import HANDLER, PullJobs, release_job
from .manifest import SESSION_MODES, param_value
from .models.batch import (
    DISPATCH_FAILED,
    DISPATCH_QUEUED,
    DISPATCH_SKIPPED,
    DiademaBatch,
)

logger = logging.getLogger(__name__)

# Tool storici di sessione: tipo e titolo dei job (anche di quelli Celery rimasti nello storico)
_TOOL_CONFIG = {
    "mriqc": {"job_type": "diadema_mriqc", "title_prefix": "DIADEMA MRI QC"},
    "freesurfer": {"job_type": "diadema_freesurfer", "title_prefix": "DIADEMA FreeSurfer"},
    "lstai": {"job_type": "diadema_lstai", "title_prefix": "DIADEMA LST-AI"},
}


def _manifest(tool_id):
    """Manifest approvato del tool, o None."""
    from .settings import PluginSettings

    return (cached("manifests", lambda: Setting().get(PluginSettings.TOOL_MANIFESTS)) or {}).get(tool_id)


def _tool_config(tool_id):
    """Configurazione di un tool di sessione (sempre un job pull), o None se non e' lanciabile per sessione.

    MRIQC vale anche senza manifest (task integrato nel worker); gli altri vogliono un manifest approvato.
    """
    manifest = _manifest(tool_id)
    if tool_id == "mriqc" or (tool_id in _TOOL_CONFIG and manifest):
        return _TOOL_CONFIG[tool_id]
    if not manifest or manifest["inputs"]["mode"] not in SESSION_MODES:
        return None
    return {"job_type": f"bids_hive.{tool_id}", "title_prefix": manifest["title"]}


def _require_tool(tool_id):
    cfg = _tool_config(tool_id)
    if cfg:
        return cfg
    if tool_id in _TOOL_CONFIG:
        raise RestException(f"no approved manifest for {tool_id}: approve it in Workers", 400)
    raise RestException(
        f"Unsupported tool: '{tool_id}'. Allowed values: {list(_TOOL_CONFIG)} "
        "and the tools with an approved session manifest", 400
    )


# parametri storici della route di lancio -> nomi del manifest di freesurfer
_FREESURFER_LEGACY = {"openmp": "openmpThreads", "no_isrunning": "noIsrunning",
                      "keep_subject_dir": "keepSubjectsDir"}


def _push_params(tool_id, p):
    """`p` con i parametri storici di freesurfer ricondotti al manifest (il nome del manifest vince)."""
    if tool_id != "freesurfer":
        return p
    out = dict(p)
    if out.get("hemi") == "both":  # entrambi gli emisferi: nessun flag
        out["hemi"] = ""
    if not out.get("keepSubjectsDir"):  # default False della route: non copre quello del manifest
        out.pop("keepSubjectsDir", None)
    for new, old in (*_FREESURFER_LEGACY.items(), ("timeout", "fsTimeout")):
        if out.get(new) in (None, ""):
            out[new] = out.get(old)
    return out


def _generic_param_values(tool_id, p):
    """Parametri generici del manifest, validati (400) e completati con i default."""
    p = _push_params(tool_id, p)
    out = {}
    for name, spec in ((_manifest(tool_id) or {}).get("params") or {}).items():
        if name in ("modality", "timeout"):
            continue
        try:
            value = param_value(spec, p.get(name))
        except ValueError as exc:
            raise RestException(f"{name} {exc}", 400)
        if value is not None:  # optional assente: il worker non mette il flag
            out[name] = value
    return out


def _require_tool_or_state(folder, tool_id):
    """Cancel e reset: vale anche uno stato gia' registrato sulla sessione, cosi' un manifest revocato
    non lascia il job bloccato. Solo ses- e sub-: lo stato dei bersagli dataset si gestisce dalle loro route."""
    name = folder.get("name") or ""
    if not ((_SESSION_FOLDER_NAME_RE.match(name) or _SUBJECT_FOLDER_NAME_RE.match(name))
            and (folder.get("diadema") or {}).get(tool_id)):
        _require_tool(tool_id)


# ── Validazione input (protezione da injection / path traversal) ─────────────

_ACTIVE_STATUSES = ("running", "queued", "processing", "uploading", "cancelling")
_PARTICIPANT_LABEL_RE = re.compile(r"^[a-zA-Z0-9]{1,64}$")
_ALLOWED_DIRECTIVES = (
    "-all", "-autorecon1", "-autorecon2", "-autorecon3",
    "-autorecon2-cp", "-autorecon2-wm",
)
_ALLOWED_HEMI = ("both", "lh", "rh")
_ALLOWED_MODALITIES = ("T1w", "T2w", "bold", "dwi")


def _validate_choice(value, allowed, name):
    if value and value not in allowed:
        raise RestException(
            f"Invalid value for {name}: '{value}'. Allowed: {list(allowed)}", 400
        )


def _modalities(value):
    """Le modalita' chieste: una, o piu' d'una come lista (batch), lista JSON o CSV (query string)."""
    if isinstance(value, str) and value.startswith("["):
        try:
            value = json.loads(value)
        except ValueError:
            raise RestException(f"Invalid value for modality: '{value}'", 400)
    if isinstance(value, str):
        value = _csv(value)
    if value and not all(isinstance(v, str) for v in value):
        raise RestException("Invalid value for modality", 400)
    return list(value or [])


def _validate_participant_label(label):
    if label and not _PARTICIPANT_LABEL_RE.match(label):
        raise RestException(
            "invalid participantLabel: only alphanumeric characters are allowed "
            "(BIDS, max 64)", 400
        )


# ── Propagazione bidirezionale stato item ↔ sessione BIDS ────────────────────
# item.diadema.<tool> e folder.diadema.<tool> sono documenti Mongo indipendenti:
# senza questo collegamento, avviare un tool su un item non si riflette mai sul
# pannello sessione (e viceversa), lasciando i due punti di vista disallineati.

def _session_nifti_query(session_folder, extra=None):
    """Query sugli item NIfTI di una sessione (qualunque profondita').

    Scende per `parentId` solo sulle cartelle (poche), poi una sola query item
    sull'indice `folderId` del core: niente childFiles per item. NIfTI = nome
    .nii/.nii.gz oppure campo `nifti` (scritto da nifti_viewer).
    """
    fids = [session_folder["_id"]]
    skip = {"name": {"$nin": list(_SKIP_DIRS)}}
    # un sub- senza sessioni diventato longitudinale non si porta dietro le ses-*
    if _SUBJECT_FOLDER_NAME_RE.match(session_folder.get("name") or ""):
        skip["name"]["$not"] = _SESSION_FOLDER_NAME_RE
    for fid in fids:  # la lista cresce durante l'iterazione: visita in ampiezza
        fids.extend(
            f["_id"]
            for f in Folder().find(
                {"parentId": fid, "parentCollection": "folder", **skip}, fields=["_id"]
            )
        )
    query = {
        "folderId": {"$in": fids},
        "$or": [
            {"name": {"$regex": r"\.nii(\.gz)?$", "$options": "i"}},
            {"nifti": {"$exists": True}},
        ],
    }
    query.update(extra or {})
    return query


def _list_session_nifti_items(session_folder, fields=None):
    """Elenca gli item NIfTI di una sessione BIDS (`fields`: proiezione opzionale)."""
    return list(Item().find(_session_nifti_query(session_folder), fields=fields))


def job_folder_status(status):
    """Stato DIADEMA della cartella per uno stato del job pull (None: nessun cambiamento)."""
    return {JobStatus.RUNNING: "running", JobStatus.QUEUED: "queued", JobStatus.CANCELED: "cancelled",
            JobStatus.ERROR: "error", JobStatus.SUCCESS: "error"}.get(status)


def update_folder_from_job(job, folder_id, tool):
    """Scrive su `folder.diadema.<tool>` lo stato guidato dal job pull (sessione o bersaglio, I3).

    Update condizionale sul job_id corrente della cartella (un vecchio job non tocca una cartella
    rilanciata) e sullo stato di partenza. Ritorna il risultato dell'update, o None se lo stato del
    job non cambia quello della cartella.
    """
    import datetime

    status, active = job["status"], list(_ACTIVE_STATUSES)
    new = job_folder_status(status)
    if new is None:
        return None
    # requeue del reaper: running -> queued; SUCCESS con cartella ancora attiva: i risultati non sono arrivati
    origin = {"running": ["queued"], "queued": ["running"]}.get(new, active)
    fields = {f"diadema.{tool}.status": new}
    if new == "error":
        msg = "Job finished without results."
        if status == JobStatus.ERROR:  # la causa, se nota (worker: OOM; reaper: worker perso)
            said = str((job.get("progress") or {}).get("message") or "")
            msg = said[:200] if said.startswith(("Out of memory", "Worker lost")) else "Error while running the job."
        fields[f"diadema.{tool}.error"] = {
            "message": msg,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
    return Folder().update(
        {
            "_id": ObjectId(folder_id),
            f"diadema.{tool}.job_id": str(job["_id"]),
            f"diadema.{tool}.status": {"$in": origin},
        },
        {"$set": fields},
        multi=False,
    )


_FINAL_NOTICE = {JobStatus.SUCCESS: "Done", JobStatus.ERROR: "Failed", JobStatus.CANCELED: "Cancelled"}


def _close_progress(job):
    """girder_jobs rimanda la notifica di progresso solo se cambia il progresso: cancel e reaper cambiano solo
    lo stato e l'avviso "running" resterebbe nel browser (#81)."""
    status, stamps = job.get("status"), job.get("timestamps") or []
    # `updated` coincide con l'ultimo timestamp solo nell'aggiornamento che ha cambiato lo stato
    if (job.get("handler") != HANDLER or status not in _FINAL_NOTICE or not job.get("progress")
            or not job.get("userId") or not stamps or stamps[-1]["time"] != job.get("updated")):
        return
    progress = job["progress"]
    Notification.initProgress(
        user={"_id": job["userId"]}, title=job["title"], total=progress.get("total"),
        current=progress.get("current"), state=JobStatus.toNotificationStatus(status),
        message=_FINAL_NOTICE[status], resource={"_id": job["_id"]}, resourceName="job",
        estimateTime=False, _id=str(job["_id"])).flush()


def _discard_empty_derivative(job):
    """Job di sessione finito senza risultati (errore o annullo): la cartella della variante prenotata al lancio,
    se e' rimasta vuota e nessun altro job attivo la aspetta, si toglie."""
    variant = variants.job_kwargs(job).get("variant")
    folder = Folder().load(job["sessionFolderId"], force=True, exc=False)
    if not folder:
        return
    _, root, root_type = _derivatives_root(job, folder)
    # shortcut: un lancio concorrente fra `reserve` e la creazione del job non si vede qui (la cartella verrebbe
    # ricreata al caricamento, senza `diademaVariant`); prenotazione con contatore se succede
    if not _variant_awaited(root, job["tool"], variant, job["_id"]):
        variants.discard_if_empty(root, root_type, variants.pipeline_name(job["tool"], variants.job_kwargs(job)))
    # le cartelle `<tool>-<impronta>` vuote lasciate dalle versioni precedenti, nello stesso derivatives/
    for old, doc in variants.empty_leftovers(root, root_type):
        if not _variant_awaited(root, doc["tool"], doc["name"], job["_id"]):
            Folder().remove(old)


def _variant_awaited(root, tool, variant, but_job):
    """Un altro job attivo scrivera' in quella variante sotto `root`?"""
    for other in Job().find({"handler": HANDLER, "tool": tool, "_id": {"$ne": but_job},
                             "status": {"$in": [JobStatus.INACTIVE, JobStatus.QUEUED, JobStatus.RUNNING]}}):
        if variants.job_kwargs(other).get("variant") == variant and other.get("sessionFolderId"):
            session = Folder().load(other["sessionFolderId"], force=True, exc=False)
            if session and _derivatives_root(other, session)[1]["_id"] == root["_id"]:
                return True
    return False


def sync_diadema_from_job(event):
    """`jobs.job.update.after`: stato DIADEMA della sessione guidato dal job `diadema_pull`.

    Update condizionale sul job_id corrente della sessione (un vecchio job non tocca una
    sessione rilanciata) e sullo stato di partenza; si propaga agli item solo se ha scritto.
    """
    job = event.info["job"]
    _close_progress(job)
    folder_id, tool = job.get("sessionFolderId"), job.get("tool")
    # solo il server crea job pull con sessionFolderId: vale anche se il manifest non e' piu' approvato
    if job.get("handler") != HANDLER or not folder_id or not tool:
        return
    res = update_folder_from_job(job, folder_id, tool)
    if job["status"] in (JobStatus.ERROR, JobStatus.CANCELED):
        try:
            _discard_empty_derivative(job)
        except Exception as exc:  # pulizia: non deve far fallire il PUT del job o il cancel
            logger.warning("[diadema] empty derivative folder not removed (job=%s): %s", job["_id"],
                           type(exc).__name__)
    if res is not None and res.matched_count == 1:
        new = job_folder_status(job["status"])
        # Job pull: lo stato va solo agli item in input (gli altri NIfTI non vengono elaborati)
        kwargs = job.get("kwargs") or {}
        if isinstance(kwargs, str):
            kwargs = json.loads(kwargs)
        inputs = kwargs.get("inputs")
        ids = [ObjectId(i["item_id"]) for i in inputs] if inputs else None
        try:
            _propagate_session_status_to_items(folder_id, tool, {"status": new}, item_ids=ids)
        except Exception as exc:  # un errore qui non deve far fallire il PUT del job o il cancel
            logger.warning(
                "[diadema] session→item propagation failed (folder=%s tool=%s): %s",
                folder_id, tool, exc,
            )


def _propagate_session_status_to_items(folder_id, tool_id, data, item_ids=None):
    """Dopo un aggiornamento diadema a livello sessione, propaga lo stato agli item.

    Stati attivi: a tutti gli item NIfTI (una nuova run riparte anche sopra
    stati terminali vecchi). Stati terminali: solo agli item ancora attivi
    ('completed' ne rimuove lo stato; gli altri campi, es. risultati per-item
    scritti dai task, restano); gli item gia' terminali o senza stato non si toccano.
    `item_ids` (opzionale) restringe la propagazione a quegli item (job pull: solo gli input).
    """
    status = data.get("status")
    if not status:
        return
    folder = Folder().load(folder_id, force=True, exc=False)
    if not folder:
        return
    key = f"diadema.{tool_id}.status"
    only = {} if item_ids is None else {"_id": {"$in": list(item_ids)}}
    if status in _ACTIVE_STATUSES:
        Item().update(_session_nifti_query(folder, only), {"$set": {key: status}}, multi=True)
        return
    op = {"$unset": {key: ""}} if status == "completed" else {"$set": {key: status}}
    Item().update(
        _session_nifti_query(folder, {**only, key: {"$in": list(_ACTIVE_STATUSES)}}),
        op,
        multi=True,
    )


def _public_workers(workers, reveal=()):
    """I worker senza `secret` (solo `hasSecret`), tranne quelli in `reveal`."""
    return [{**{k: v for k, v in w.items() if k != "secret"}, "hasSecret": bool(w.get("secret")),
             **({"secret": w["secret"]} if w["name"] in reveal else {})} for w in workers or []]


def hide_worker_secrets(event):
    """`GET system/setting` del core (admin) per `diadema.workers`: solo `hasSecret`, come bids_hive/settings.
    Chi riscrive il setting senza secret conserva quello salvato (validatore)."""
    from .settings import PluginSettings

    value = event.info.get("returnVal")
    key = PluginSettings.WORKERS
    # mai sul posto: con core.cache.enabled e' l'oggetto in cache, e perderebbe i secret
    if isinstance(value, dict):  # ?list=[...]
        if key in value:
            event.info["returnVal"][key] = _public_workers(value[key])
    elif isinstance(value, list) and value == Setting().get(key):  # ?key=: il parametro non arriva piu' qui
        event.addResponse(_public_workers(value))
        event.preventDefault()


def _internal_api_url() -> str:
    """URL per le chiamate sincrone del server verso sé stesso.

    Questi endpoint istanziano un GirderClient che richiama la stessa istanza
    Girder durante la gestione di una request del browser. Usare
    cherrypy.request.base farebbe ereditare lo schema/host pubblico (https://…
    via X-Forwarded-Proto dietro nginx), facendo uscire inutilmente la chiamata
    in rete (hairpin verso il proxy, host magari non risolvibile dal container).
    Restiamo invece su un loopback interno HTTP che non lascia il container.
    """
    return os.environ.get("GIRDER_INTERNAL_API_URL", "http://localhost:8080/api/v1")


# ── Batch multi-soggetto ─────────────────────────────────────────────────────
# Un batch è un fan-out: una sola richiesta HTTP genera N run di sessione
# indipendenti (N Girder Job pull). Non esiste un "job batch" lato
# worker; il documento batch registra solo *cosa* è stato lanciato, mentre
# l'unica fonte di verità sull'avanzamento resta folder.diadema.<tool>.status,
# esattamente come per una run singola.

# Tetto per singola richiesta: impedisce che un click riempia la coda con
# migliaia di job (KEDA crea un pod per job in coda).
_MAX_BATCH_TARGETS = 200

# Profondità massima di discesa dataset → sub-XX → (datatype) → ses-XX.
_BATCH_MAX_DEPTH = 4


def _count_by(rows, key):
    """Conteggio per valore di una chiave (i None diventano 'unknown')."""
    counts = {}
    for row in rows:
        value = row.get(key) or "unknown"
        counts[value] = counts.get(value, 0) + 1
    return counts


def _list_batch_targets(root_folder, user, max_depth=_BATCH_MAX_DEPTH, warnings=None):
    """Elenca le unita' (sessioni, o soggetti senza sessioni) analizzabili sotto una cartella.

    Scende ricorsivamente da `root_folder` (dataset root o sub-XX) cercando le
    cartelle 'ses-XX'. Una sessione è un target valido solo se contiene almeno
    un item NIfTI: il nome da solo non basta, una ses-XX vuota non ha nulla su
    cui far girare una pipeline (stessa regola di _folderHasNiftiItems lato
    client). Vengono considerate le cartelle leggibili dall'utente: il WRITE
    che il lancio richiede è sulla radice dei derivati, verificato al lancio.

    Ritorna una lista di dict ordinata per (subject_label, session_label). In `warnings` (se passata) finiscono
    gli avvisi sui soggetti misti: i loro dati fuori dalle ses-* non vengono elaborati.
    """
    targets = []

    def _descend(folder, depth, trail):
        name = folder.get("name") or ""
        subject = trail.get("subject")
        if _SUBJECT_FOLDER_NAME_RE.match(name):
            subject = name

        ses = name if _SESSION_FOLDER_NAME_RE.match(name) else None
        if ses or is_unit(folder):
            # Unita': non si scende oltre, gli item interni sono il payload.
            if Folder().hasAccess(folder, user, AccessType.READ):
                nifti_count = Item().collection.count_documents(_session_nifti_query(folder))
                if nifti_count:
                    targets.append({
                        "folder_id": str(folder["_id"]),
                        "subject_label": subject,
                        "session_label": ses,
                        "path": "/".join(filter(None, [subject, ses])),
                        "nifti_count": nifti_count,
                    })
            return

        if warnings is not None and Folder().hasAccess(folder, user, AccessType.READ):
            names = sorted(f["name"] for f in direct_data_folders(folder)
                           if Folder().hasAccess(f, user, AccessType.READ))
            if names:
                one = len(names) == 1
                warnings.append(
                    f"{name}: {', '.join(n + '/' for n in names)} {'is' if one else 'are'} outside the ses-* "
                    f"folders and {'is' if one else 'are'} not processed. "
                    f"Move {'it' if one else 'them'} into a ses-* folder")

        if depth <= 0:
            return
        for sub in Folder().find(
            {"parentId": folder["_id"], "parentCollection": "folder"}
        ):
            if sub["name"] not in _SKIP_DIRS:
                _descend(sub, depth - 1, {"subject": subject})

    _descend(root_folder, max_depth, {"subject": None})
    targets.sort(key=lambda t: (t["subject_label"] or "", t["session_label"] or ""))
    if warnings is not None:
        warnings.sort()
    return targets


# Tipi dei parametri di run. Nella route di sessione la coercizione la fa
# autoDescribeRoute (dataType=...); il batch riceve invece un JSON grezzo, dove
# i valori provenienti dagli <input> sono stringhe. I parametri generici dei
# manifest li converte param_value.
_RUN_PARAM_TYPES = {
    "timeout": int,
    "fsTimeout": int,
    "openmpThreads": int,
    "mprage": bool,
    "wsatlas": bool,
    "deface": bool,
    "noIsrunning": bool,
    "keepSubjectsDir": bool,
}

_TRUTHY = ("true", "1", "yes", "on")


def _coerce_run_params(p):
    """Converte i parametri di run ai tipi attesi dai task.

    I valori non convertibili sollevano 400 invece di propagarsi fino al worker
    come stringa e far fallire il task a metà pipeline.
    """
    out = dict(p)
    for name, caster in _RUN_PARAM_TYPES.items():
        if name not in out or out[name] is None or out[name] == "":
            continue
        value = out[name]
        if caster is bool:
            out[name] = (
                value if isinstance(value, bool)
                else str(value).strip().lower() in _TRUTHY
            )
            continue
        try:
            out[name] = caster(value)
        except (TypeError, ValueError):
            raise RestException(
                f"Invalid value for {name}: {value!r} "
                f"(expected {caster.__name__})", 400
            )
    return out


def _require_launcher(user):
    """Lancio, annullamento e reset riservati a `diadema.launch_users` (vuota = nessun limite)."""
    from .settings import PluginSettings

    allowed = Setting().get(PluginSettings.LAUNCH_USERS) or []
    if allowed and not user.get("admin") and str(user["_id"]) not in allowed:
        raise AccessException("Running DIADEMA tools is restricted to users enabled by the administrator")


def _validate_run_params(user, tool_id, p):
    """Valida i parametri di run comuni a sessione singola e batch.

    `p` è il dict dei parametri grezzi; solleva RestException(400/403).
    """
    _require_launcher(user)
    variants.validate_name(p.get("variant"))
    _validate_participant_label(p.get("participantLabel"))
    if tool_id in _TOOL_CONFIG:  # per i tool da manifest le modalita' ammesse le dice il manifest
        values = _modalities(p.get("modality"))
        for value in values:
            _validate_choice(value, _ALLOWED_MODALITIES, "modality")
    elif p.get("modality"):
        spec = _manifest(tool_id)["params"].get("modality")
        for value in _modalities(p["modality"]):
            _validate_choice(value, spec["values"] if spec else (), "modality")
    _generic_param_values(tool_id, p)
    selection = p.get("selection") or ""
    if selection:
        rules = _csv(selection) if isinstance(selection, str) else []
        if not rules or not all(_RULE_RE.fullmatch(r) for r in rules):
            raise RestException("selection must be a comma-separated list of all, highest-run, acq:<label>, "
                                "modality:<suffix>", 400)
        manifest = _manifest(tool_id)
        roles = manifest["inputs"].get("roles") if manifest else None
        known = {m.lower() for r in (roles or {}).values() for m in r["modalities"]}
        unknown = [r for r in rules if r.startswith("modality:") and r[9:].lower() not in known]
        if roles and unknown:
            raise RestException(f"selection: no input of this tool takes {', '.join(unknown)}", 400)
        if rules != ["all"] and not roles:
            raise RestException("selection applies only to tools that take one image per input: "
                                "this tool runs on every image (use modality or selectedFileIds)", 400)
    push = tool_id == "freesurfer"  # sempre col manifest (_require_tool)
    if push and str(p.get("extraFlags") or "").strip():
        raise RestException("extraFlags is not supported by the FreeSurfer worker: use the parameter 'flags' "
                            "(values allowed by the manifest)", 400)
    if not push:  # col manifest le direttive ammesse le dice il manifest
        _validate_choice(p.get("directive"), _ALLOWED_DIRECTIVES, "directive")
    _validate_choice(p.get("hemi"), _ALLOWED_HEMI, "hemi")
    root_id = p.get("derivativesRootId")
    if root_id:
        # radice dei derivati: qui basta leggerla; la scrittura la controlla _check_pull_root
        if not ObjectId.is_valid(root_id):
            raise RestException("invalid derivativesRootId", 400)
        if not Folder().load(root_id, user=user, level=AccessType.READ, exc=False):
            raise RestException("derivativesRootId not found", 400)


def _csv(value):
    """Lista senza doppioni da una stringa separata da virgole, nell'ordine dato."""
    return list(dict.fromkeys(v.strip() for v in str(value or "").split(",") if v.strip()))


_NO_FILE = "none"  # `<ruolo>FileId=none`: ruolo facoltativo lasciato vuoto di proposito


def _is_override_key(name):
    """`<ruolo>FileId` di un ruolo qualunque dei manifest, o `selectedFileIds`."""
    return name == "selectedFileIds" or name.endswith("FileId")


def _override_file_ids(p):
    """Id file di override presenti in `p` (CSV)."""
    return [i for name, value in p.items() if _is_override_key(name) and value != _NO_FILE for i in _csv(value)]


def _validate_override_file_format(p):
    """400 se un id di override non è un ObjectId (indipendente dalla sessione)."""
    for fid in _override_file_ids(p):
        if not ObjectId.is_valid(fid):
            raise RestException(f"Invalid file ID: {fid!r}", 400)


def _validate_override_files(user, folder, p, max_levels=16):
    """Verifica che i file di override siano leggibili e dentro la sessione.

    Risale file -> item -> cartelle fino a `folder` (profondità limitata). Va
    chiamata prima di claim e dispatch, per ogni sessione target.
    """
    _validate_override_file_format(p)
    for fid in _override_file_ids(p):
        try:
            f = File().load(fid, user=user, level=AccessType.READ, exc=False)
        except AccessException:
            f = None
        item = Item().load(f["itemId"], force=True) if f and f.get("itemId") else None  # file già verificato con READ
        cur = item["folderId"] if item else None
        for _ in range(max_levels):
            if not cur or cur == folder["_id"]:
                break
            parent = Folder().load(cur, force=True)  # solo risalita dell'albero
            cur = parent["parentId"] if parent and parent.get("parentCollection") == "folder" else None
        if cur != folder["_id"]:
            raise RestException(
                f"File {fid} does not belong to session {folder['name']!r}", 400
            )


# Modalita' che MRIQC gestisce (chiave minuscola -> forma canonica); le altre non sono input
_MRIQC_MODALITIES = {"t1w": "T1w", "t2w": "T2w", "bold": "bold", "dwi": "dwi"}


def _session_candidates(folder):
    """(item_id, file, modalita' rilevata, datatype) dei NIfTI della sessione."""
    from .bids import bids_detect_modality

    out = []
    for item in _list_session_nifti_items(folder):
        nifti = File().findOne(
            {"itemId": item["_id"], "name": {"$regex": r"\.nii(\.gz)?$", "$options": "i"}}
        )
        if not nifti:
            continue
        modality, datatype = bids_detect_modality(item.get("name", ""))
        if not modality:
            modality, datatype = bids_detect_modality(nifti.get("name", ""))
        out.append((str(item["_id"]), nifti, modality, datatype))
    return out


_CONTRAST_RE = re.compile(r"(^|_)ce-", re.IGNORECASE)  # acquisizioni con mezzo di contrasto


# regole chiuse per scegliere fra piu' immagini dello stesso ruolo (mai in silenzio): una lista separata da
# virgole, applicata in ordine
_RULE_RE = re.compile(r"all|highest-run|(acq|modality):[A-Za-z0-9]+")


class AmbiguousInputs(RestException):
    """Piu' candidati di quanti il server ne sceglierebbe: serve `selection` o i file. Nomi, mai id."""

    def __init__(self, roles):
        listed = "; ".join(f"{r['role']}: {', '.join(r['files'])}" for r in roles)
        super().__init__(
            f"Several images fit the same input ({listed}). Choose with selection= all, highest-run, "
            "acq:<label> or modality:<suffix> (comma-separated, applied in order), or pick the files.", 400,
            extra={"code": "ambiguous", "ambiguous": roles})
        self.roles = roles


def _apply_selection(selection, candidates, spec):
    """(candidati scelti, regole applicate), o (None, ...) se le regole non bastano. `modality:` vale solo per
    i ruoli che accettano quel suffisso; `highest-run` solo se i candidati differiscono unicamente per `run-`."""
    rules, chosen, applied = _csv(selection), candidates, []
    accepted = {m.lower() for m in spec["modalities"]}
    for rule in rules:
        kind, _, value = rule.partition(":")
        stems = [c[1].get("name", "").split(".")[0] for c in chosen]
        if kind == "modality":
            if value.lower() not in accepted:
                continue
            chosen = [c for c in chosen if (c[2] or "").lower() == value.lower()]
        elif kind == "acq":
            chosen = [c for c, s in zip(chosen, stems) if _entities(s).get("acq") == value]
        elif kind == "highest-run" and len(chosen) > 1:
            runs = [re.search(r"_run-([0-9]+)(?=_)", s) for s in stems]
            if not all(runs) or len({s.replace(r.group(0), "") for s, r in zip(stems, runs)}) != 1:
                return None, applied
            top = max(int(r.group(1)) for r in runs)
            chosen = [c for c, r in zip(chosen, runs) if int(r.group(1)) == top]
        applied.append(rule)
    limit = spec["max"] if "all" in rules else spec["auto"]
    return (chosen if 0 < len(chosen) <= limit else None), applied


def _readable_candidates(candidates, user):
    """Solo i candidati in cartelle che l'utente puo' leggere: gli altri per lui non ci sono (nemmeno il nome)."""
    folders = {str(i["_id"]): i["folderId"] for i in Item().find(
        {"_id": {"$in": [ObjectId(c[0]) for c in candidates]}}, fields=["folderId"])}
    readable = {fid: Folder().hasAccess(Folder().load(fid, force=True), user=user, level=AccessType.READ)
                for fid in set(folders.values())}
    return [c for c in candidates if readable.get(folders.get(c[0]))]


def _previous_inputs(folder, tool_id, variant):
    """{ruolo: [file_id]} dell'ultimo job della sessione con la stessa variante, o None."""
    for job in Job().find({"sessionFolderId": str(folder["_id"]), "tool": tool_id}, sort=[("created", -1)],
                          limit=20):
        kwargs = job.get("kwargs") or {}
        if isinstance(kwargs, str):
            kwargs = json.loads(kwargs)
        if kwargs.get("variant") == variant and kwargs.get("inputs"):
            out = {}
            for i in kwargs["inputs"]:
                out.setdefault(i.get("role"), []).append(i["file_id"])
            return out
    return None


def _role_inputs(folder, manifest, p, selected, user, skipped=(), previous=None):
    """inputs.mode roles. Per ruolo: i file di `<ruolo>FileId`; altrimenti quelli di `selectedFileIds` con
    le sue modalita'; altrimenti, fino a `auto`, i primi per nome (mai acquisizioni `ce-`). Due ruoli con
    `after` (superficie piale da T2 o da FLAIR) si escludono. Un file indicato e non usato e' un 400.
    Se i candidati sono piu' di `auto` decide `selection`, altrimenti il ruolo e' ambiguo (lo rifiuta chi
    chiama); non per i ruoli in `skipped` (una ripresa non li rilegge). `previous`: in una ripresa, i file del job
    precedente al posto della scelta automatica. Ritorna (input, ruoli ambigui, scelti: nomi per ruolo, con la
    regola se ha deciso una regola).
    Contano solo i file che `user` puo' leggere."""
    roles = manifest["inputs"]["roles"]
    candidates = sorted(_readable_candidates(_session_candidates(folder), user),
                        key=lambda c: (c[1].get("name", ""), c[0]))
    by_file = {str(c[1]["_id"]): c for c in candidates}
    overrides = {role: _csv(p.get(f"{role}FileId")) for role in roles}
    emptied = {role for role, ids in overrides.items() if ids == [_NO_FILE]}
    for role in emptied:
        overrides[role] = []

    def _fits(c, spec):
        return (c[2] or "").lower() in {m.lower() for m in spec["modalities"]}

    explicit = [role for role, spec in roles.items() if spec.get("after") and (
        overrides[role] or any(f in by_file and _fits(by_file[f], spec) for f in selected))]
    if len(explicit) > 1:
        raise RestException(f"Only one of the {' and '.join(r.upper() for r in explicit)} files can be used "
                            "to refine the pial surface", 400)
    picked, used, ambiguous, rules = {}, set(), [], {}
    selection = p.get("selection") or ""
    # prima gli override: la scelta automatica di un altro ruolo non deve prendersi quei file
    for role, spec in sorted(roles.items(), key=lambda kv: not overrides[kv[0]]):
        if role in emptied:
            picks = []
        elif overrides[role]:
            picks = [by_file[f] for f in overrides[role] if f in by_file and by_file[f][0] not in used]
            if len(picks) != len(overrides[role]):
                raise RestException(f"The {role} files must be NIfTI files of the session, used by one role only",
                                    400)
            # una modalita' non riconosciuta dal nome (_UNIT1, mprage.nii.gz) resta scelta di chi lancia
            wrong = [c[1]["name"] for c in picks if c[2] and not _fits(c, spec)]
            if wrong:
                raise RestException(f"The {role} input takes {'/'.join(spec['modalities'])} images, not "
                                    f"{', '.join(wrong)}", 400)
        elif selected:
            picks = [c for c in candidates if str(c[1]["_id"]) in selected and c[0] not in used and _fits(c, spec)]
        elif spec.get("after") and explicit:
            picks = []
        else:
            eligible = [c for c in candidates if c[0] not in used and _fits(c, spec)
                        and not _CONTRAST_RE.search(c[1].get("name", ""))]
            picks = eligible[:spec["auto"]]
            before = [c for c in candidates if c[0] not in used and str(c[1]["_id"]) in (previous or {}).get(role, ())]
            if previous is not None and (before or not spec["min"]):
                picks = before
            elif spec["auto"] and len(eligible) > spec["auto"] and role not in skipped:
                chosen, applied = _apply_selection(selection, eligible, spec)
                if chosen is None:  # i primi restano solo per il piano: chi chiama non accoda un run ambiguo
                    ambiguous.append({"role": role, "files": [c[1]["name"] for c in eligible],
                                      "max": spec["max"]})
                else:
                    picks = chosen
                    rules[role] = ",".join(applied)
        if len(picks) > spec["max"]:
            raise RestException(f"{manifest['name']} takes at most {spec['max']} {role} file(s)", 400)
        if len(picks) < spec["min"]:
            if role in emptied:
                raise RestException(f"The {role} input is required: it cannot be left empty", 400)
            raise RestException(f"No {'/'.join(spec['modalities'])} NIfTI file usable by {manifest['name']} "
                                "in the session", 400)
        used.update(c[0] for c in picks)
        picked[role] = picks
    unused = selected - {str(c[1]["_id"]) for picks in picked.values() for c in picks}
    if unused:  # per nome: un id non dice niente a chi ha scelto il file
        names = sorted(by_file[f][1]["name"] for f in unused if f in by_file)
        if len(names) < len(unused):
            names.append(f"{len(unused) - len(names)} file(s) that are not NIfTI files of the session")
        raise RestException(f"Selected files not usable by {manifest['name']}: {', '.join(names)}", 400)

    inputs = []
    for role, spec in roles.items():
        canonical = {m.lower(): m for m in spec["modalities"]}
        inputs += [{"item_id": item_id, "file_id": str(nifti["_id"]), "role": role, "_name": nifti.get("name", ""),
                    "modality": canonical.get((modality or "").lower(), spec["modalities"][0]),
                    "datatype": datatype or "anat", "_real_datatype": bool(datatype)}
                   for item_id, nifti, modality, datatype in picked[role]]
    unclear = {a["role"] for a in ambiguous}
    shown = [{"role": role, "files": [] if role in skipped else [c[1]["name"] for c in picked[role]],
              **({"rule": rules[role]} if role in rules else {})} for role in roles if role not in unclear]
    return inputs, ambiguous, shown


def _build_session_task_kwargs(folder, tool_id, p, user=None):
    """kwargs del job di un tool di sessione: input risolti dal server (mai percorsi scelti dal client).

    Usato identico da run singola e batch.
    """
    from .pull_jobs import TOKEN_DAYS
    from .settings import PluginSettings  # noqa: F401 (registra validatori e default)
    # manifest approvato (F1.h): restringe modalita' e timeout; senza (solo MRIQC), valgono le regole fisse
    manifest = _manifest(tool_id)
    name = manifest["name"] if manifest else "MRIQC"
    handled = set(manifest["inputs"].get("modalities") or ()) if manifest else None
    mparams = manifest["params"] if manifest else {}
    # variante (F4): prima dei parametri, perche' col solo nome si riprendono quelli della variante
    # nella provenienza solo parametri noti: niente testo libero del client, niente etichette del soggetto
    requested = {k: v for k, v in p.items()
                 if (k in _RUN_PARAM_TYPES or k in ("modality", "directive", "hemi") or k in mparams)
                 and v not in (None, "")}
    if not p.get("keepSubjectsDir"):
        requested.pop("keepSubjectsDir", None)
    _, root, root_type = _derivatives_root({"diademaDerivativesRootId": p.get("derivativesRootId") or None}, folder)
    p, variant, variant_params, tool_version = variants.resolve(
        root, root_type, tool_id, p, mparams, lambda values: _generic_param_values(tool_id, values),
        user or getCurrentUser())
    p = _push_params(tool_id, p)
    wanted = _modalities(p.get("modality"))
    if "modality" in mparams and not set(wanted) <= set(mparams["modality"]["values"]):
        raise RestException(f"modality not allowed by the {name} manifest", 400)
    selected = {f.strip() for f in (p.get("selectedFileIds") or "").split(",") if f.strip()}
    roles = bool(manifest) and manifest["inputs"]["mode"] == "roles"
    if roles:
        resume = manifest["inputs"].get("resume") or {}
        flags = {v for x in _generic_param_values(tool_id, p).values()
                 for v in (x if isinstance(x, list) else [x]) if isinstance(v, str)}
        resuming = bool(flags & set(resume.get("flags") or []))
        inputs, ambiguous, chosen = _role_inputs(
            folder, manifest, p, selected, user or getCurrentUser(), resume.get("skip_roles", ()) if resuming else (),
            _previous_inputs(folder, tool_id, variant) if resuming else None)
    else:
        canonical = _MRIQC_MODALITIES if tool_id == "mriqc" else {m.lower(): m for m in handled}
        inputs = []
        readable = _readable_candidates(_session_candidates(folder), user or getCurrentUser())
        for item_id, nifti, modality, datatype in readable:
            modality = canonical.get((modality or "").lower())
            if not modality or (wanted and modality not in wanted):
                continue
            if handled is not None and modality not in handled:
                continue
            if selected and str(nifti["_id"]) not in selected:
                continue
            inputs.append({"item_id": item_id, "file_id": str(nifti["_id"]), "modality": modality,
                           "datatype": datatype, "_name": nifti.get("name", "")})
        if not inputs:
            raise RestException(f"No NIfTI file usable by {name} in the session", 400)
        inputs.sort(key=lambda i: i["item_id"])
        chosen = [{"role": m, "files": sorted(i["_name"] for i in inputs if i["modality"] == m)}
                  for m in sorted({i["modality"] for i in inputs})]

    label = (p.get("participantLabel") or "").strip()
    # la sub-* piu' vicina (l'unita' stessa senza sessioni): l'etichetta non puo' indicare un altro soggetto
    cur = folder
    for _ in range(10):
        if _SUBJECT_FOLDER_NAME_RE.match(cur.get("name") or ""):
            if label and label != cur["name"][4:]:
                raise RestException(f"participantLabel does not match the subject folder {cur['name']}", 400)
            label = cur["name"][4:]
            break
        if cur.get("parentCollection") != "folder":
            break
        cur = load_folder(cur["parentId"])
        if not cur:
            break
    # il token dura TOKEN_DAYS: il timeout del tool resta sotto il giorno
    raw_timeout = p.get("timeout")
    spec = mparams.get("timeout")
    try:
        timeout = int((spec["default"] if spec else 1800) if raw_timeout in (None, "") else raw_timeout)
    except (TypeError, ValueError):
        raise RestException("invalid timeout", 400)
    if timeout <= 0:
        raise RestException("timeout must be positive", 400)
    if spec and not spec["min"] <= timeout <= spec["max"]:
        raise RestException(f"timeout must be between {spec['min']} and {spec['max']} seconds", 400)
    timeout = min(timeout, TOKEN_DAYS * 86400 - 3600)
    if not label:  # mai un'etichetta inventata: i derivati finirebbero su un altro soggetto
        raise RestException("No sub-XX folder above the session: launch this session alone with "
                            "participantLabel, or put it inside a sub-XX folder", 400)
    pl = label
    sl = session_label(folder)
    # figure del report (mosaici, anche del volto) solo se i derivati stanno nel dataset della sessione:
    # chi li legge vede gia' le immagini sorgente; altrove (radice esplicita o collection) no
    embed = _is_source_dataset(root, root_type, folder)
    aux = [] if roles else _bids_metadata(user or getCurrentUser(), folder, inputs, pl, sl)
    for it in inputs:  # nome BIDS originale (entita' acq-/run-/task-...) se coerente con sub/ses/modalita'
        name, real_datatype = it.pop("_name"), it.pop("_real_datatype", False)
        stem = _bids_stem(name, pl, sl, it["modality"])
        if stem:  # per i ruoli serve a `{entities}` nei nomi degli output
            it["stem"] = stem
        # percorso nel dataset, per SpatialReference/Sources (`bids:raw:`) dei derivati; fuori dal dataset o
        # senza cartella anat/ l'URI non si risolverebbe
        if stem and roles and embed and real_datatype:
            it["source"] = "/".join(filter(None, (f"sub-{pl}", sl and f"ses-{sl}", it["datatype"], name)))
    kwargs = {
        "tool_id": tool_id,
        "participant_label": pl,
        **({"session_label": sl} if sl else {}),  # mai null: i worker gia' distribuiti scriverebbero ses-None
        "inputs": inputs,
        "timeout": timeout,
        "embed_report_figures": embed,
        "variant": variant,
        "variant_params": variant_params,
        "requested": requested,
    }
    if tool_version:  # il worker si ferma subito se la sua e' un'altra
        kwargs["tool_version"] = tool_version
    if aux:
        kwargs["aux"] = aux
    generic = _generic_param_values(tool_id, p)
    if generic:
        kwargs["params"] = generic
    if roles and ambiguous:  # chiavi con `_`: le toglie chi chiama, mai nel job
        kwargs["_ambiguous"] = ambiguous
    kwargs["_selected"] = chosen
    if roles:  # la cartella del soggetto si carica come albero; il worker la tiene per sessione
        chosen = {v for x in generic.values() for v in (x if isinstance(x, list) else [x]) if isinstance(v, str)}
        resume = bool(chosen & set(manifest["inputs"].get("resume", {}).get("flags") or []))
        # albero solo se il manifest lo dichiara: con results.files (LST-AI) il .bidsignore nasconderebbe sub-*/
        kwargs.update(tree="tree" in manifest["results"], session_id=str(folder["_id"]), resume=resume)
    return kwargs


def _is_ancestor(root, folder):
    cur = folder
    for _ in range(32):
        if cur["_id"] == root["_id"]:
            return True
        if cur.get("parentCollection") != "folder":
            return False
        cur = load_folder(cur["parentId"])
        if not cur:
            return False
    return False


_BIDS_ENTITY = r"_[a-z]+-[A-Za-z0-9]+"
# metadati BIDS che accompagnano le immagini: `<entita'>_<suffisso><estensione>`
_METADATA_RE = re.compile(
    r"((?:[a-z]+-[A-Za-z0-9]+_)*)([A-Za-z0-9]+)(\.json|\.bval|\.bvec|\.tsv)")


def _entities(stem):
    return dict(part.split("-", 1) for part in stem.split("_") if "-" in part)


def _bids_metadata(user, folder, inputs, pl, sl):
    """Sidecar e file ereditati (principio di ereditarieta' BIDS) degli `inputs`, che devono avere `_name`.

    Scrive su ogni input `sidecars` (i file con lo stesso nome dell'immagine, nella sua cartella) e ritorna i
    file ereditati con il percorso relativo alla radice: cartella dei dati, sessione, soggetto, radice del
    dataset (con il suo dataset_description.json). Solo cartelle che l'utente puo' leggere.
    """
    subject = load_folder(folder["parentId"]) \
        if folder.get("parentCollection") == "folder" else None
    if subject and not _SUBJECT_FOLDER_NAME_RE.match(subject.get("name") or ""):
        subject = None
    root, cur = None, folder
    for _ in range(5):
        if _is_dataset_root(cur):
            root = cur
            break
        if cur.get("parentCollection") != "folder":
            break
        cur = load_folder(cur["parentId"])
        if not cur:
            break
    base = f"sub-{pl}" + (f"/ses-{sl}" if sl else "")
    levels = [(folder, base)] + ([(subject, f"sub-{pl}")] if subject else []) + ([(root, "")] if root else [])

    def read(where):
        if not Folder().hasAccess(where, user=user, level=AccessType.READ):
            return []
        ids = [i["_id"] for i in Folder().childItems(where, fields=["_id"])]
        return list(File().find({"itemId": {"$in": ids}}, sort=[("name", 1)]))

    def files_of(where):
        return cached(("files", where["_id"]), lambda: read(where))

    aux = {}
    for it in inputs:
        image = re.sub(r"\.nii(\.gz)?$", "", it["_name"], flags=re.IGNORECASE)
        entities = {"sub": pl, **({"ses": sl} if sl else {}),
                    **_entities(_bids_stem(it["_name"], pl, sl, it["modality"]) or "")}
        if it["modality"] == "bold":
            entities.setdefault("task", "rest")  # come il nome ricostruito dal worker
        item = Item().load(ObjectId(it["item_id"]), force=True)
        data = Folder().load(item["folderId"], force=True)
        places = levels if data["_id"] == folder["_id"] else [(data, f"{base}/{it['datatype']}"), *levels]
        sidecars = {}
        for where, path in places:
            for f in files_of(where):
                name = f.get("name") or ""
                if path == "" and name == "dataset_description.json":
                    aux[name] = str(f["_id"])
                    continue
                m = _METADATA_RE.fullmatch(name)
                if not m:
                    continue
                prefix, suffix, ext = m.groups()
                stem = prefix + suffix
                if suffix == it["modality"] and ext != ".tsv":
                    kind, own = ext, stem == image
                elif suffix == "events" and it["modality"] == "bold" and ext in (".tsv", ".json"):
                    kind, own = f"_events{ext}", prefix == image.rsplit("_", 1)[0] + "_"
                else:
                    continue
                if own and where["_id"] == data["_id"]:
                    sidecars.setdefault(kind, str(f["_id"]))
                elif _entities(stem).items() <= entities.items():
                    aux.setdefault(f"{path}/{name}" if path else name, str(f["_id"]))
        if sidecars:
            it["sidecars"] = [{"file_id": fid, "ext": ext} for ext, fid in sorted(sidecars.items())]
    return [{"file_id": fid, "path": path} for path, fid in sorted(aux.items())]


def _bids_stem(name, pl, sl, modality):
    """`sub-<pl>[_ses-<sl>](_<entita'>-<valore>)*_<modalita'>` dal nome del file, o None."""
    stem = re.sub(r"\.nii(\.gz)?$", "", name or "", flags=re.IGNORECASE)
    ses = f"_ses-{re.escape(sl)}" if sl else ""
    pattern = rf"sub-{re.escape(pl)}{ses}(?:{_BIDS_ENTITY})*_{re.escape(modality)}"
    if not sl and "_ses-" in stem:  # l'upload rifiuterebbe gli output dopo il calcolo
        return None
    if modality == "bold" and "_task-" not in stem:  # BIDS: il bold vuole l'entita' task
        return None
    return stem if re.fullmatch(pattern, stem) else None


def _can_write_derivatives(model, root, root_type, pipeline, user):
    """WRITE sulla cartella piu' profonda gia' esistente di <radice>/derivatives/<pipeline>: i derivati
    finiscono li', sul grezzo basta READ."""
    for names in (("derivatives", pipeline), ("derivatives",)):
        found = variants.find_path(root, root_type, names)
        if found:
            return Folder().hasAccess(found, user=user, level=AccessType.WRITE)
    return model.hasAccess(root, user=user, level=AccessType.WRITE)


def _writable_folder(parent, parts, owner):
    """`parent/<parts...>` (create se mancano) solo con WRITE sulla destinazione: si controlla prima di ogni
    creazione, perche' chi crea una cartella ne diventa ADMIN."""
    def require(folder):
        if not Folder().hasAccess(folder, user=owner, level=AccessType.WRITE):
            raise RestException("The owner has no WRITE permission on the destination folder", 403)

    for part in parts:
        child = Folder().findOne({"parentId": parent["_id"], "parentCollection": "folder", "name": part})
        if not child:
            require(parent)
            child = Folder().createFolder(parent, part, parentType="folder", creator=owner, reuseExisting=True)
        parent = child
    require(parent)
    return parent


def _check_pull_root(user, folder, p, pipeline, force=False):
    """La radice dei derivati (un `derivativesRootId` diverso dall'automatica e' 400) deve essere scrivibile
    dall'utente, cosi' l'errore emerge al lancio e non dopo l'esecuzione."""
    model, root, root_type = _write_root(
        {"diademaDerivativesRootId": p.get("derivativesRootId") or None}, folder
    )
    if not _can_write_derivatives(model, root, root_type, pipeline, user):
        raise RestException("No write permission on the derivatives root", 403)
    # Lo stato diadema.<tool> su sessione e item grezzi lo scrive il server: senza WRITE sulla sessione
    # non si annulla il job di un altro (force).
    if force and not Folder().hasAccess(folder, user=user, level=AccessType.WRITE):
        raise RestException("force requires WRITE permission on the session", 403)


def _session_parts(kwargs):
    """Cartella dell'unita' dentro la pipeline: albero `sub-X[_ses-Y]`, altrimenti `sub-X[/ses-Y]`."""
    pl, sl = kwargs["participant_label"], kwargs.get("session_label")
    if kwargs.get("tree"):
        return (bids_prefix(pl, sl)[:-1],)
    return (f"sub-{pl}", f"ses-{sl}") if sl else (f"sub-{pl}",)


def _legacy_results(folder, root, root_type, tool_id, named):
    """Sessione completata prima delle varianti (derivatives/<tool>/), con nome di variante vuoto; altrimenti None."""
    state = (folder.get("diadema") or {}).get(tool_id) or {}
    if named or state.get("status") != "completed" or state.get("variant"):
        return None
    top = variants.find_path(root, root_type, ("derivatives", tool_id))
    if not top or top.get("diademaVariant"):  # niente risultati li', o sono di un run di default (#96)
        return None
    job_id = state.get("job_id")
    job = Job().load(job_id, force=True, exc=False) if job_id and ObjectId.is_valid(job_id) else None
    updated = (job or {}).get("updated")
    return {"jobId": job_id, "finished": updated.isoformat() if updated else None, "folder": f"derivatives/{tool_id}"}


def _destination_reason(root, root_type, tool_id, variant, named):
    """Perche' il run non va in `derivatives/<tool>`; None se ci va."""
    if not variant:
        return None
    if named:
        return f"variant name '{variant}' chosen"
    specs = (_manifest(tool_id) or {}).get("params") or {}
    if variant != variants.default_name(specs, lambda values: _generic_param_values(tool_id, values)):
        return "parameters differ from the defaults"
    top = variants.find_path(root, root_type, ("derivatives", tool_id))
    if not top:
        return f"default results are already in derivatives/{tool_id}-{variant}"
    if not Folder().hasAccess(top, user=getCurrentUser(), level=AccessType.READ):
        return f"derivatives/{tool_id} cannot be used"
    if top.get("diademaVariant"):
        return f"derivatives/{tool_id} is registered with different parameters"
    return (f"derivatives/{tool_id} was not registered by BIDS Hive (results from before variants, "
            "or added by hand)")


def _plan_run(folder, tool_id, kwargs, root_id, named):
    """Dove va il run e cosa sostituisce (lancio, dry-run, batch): nessuna scrittura."""
    _, root, root_type = _derivatives_root({"diademaDerivativesRootId": root_id}, folder)
    pipeline = variants.pipeline_name(tool_id, kwargs)
    top = variants.find_path(root, root_type, ("derivatives", pipeline))
    selected = kwargs.pop("_selected")
    reason = _destination_reason(root, root_type, tool_id, kwargs["variant"], named)
    return {
        "selected": selected,
        **({"destinationReason": reason} if reason else {}),
        "variant": kwargs["variant"],
        "variantExists": bool(top and top.get("diademaVariant")),
        "folder": f"derivatives/{pipeline}",
        "rootId": str(root["_id"]),
        "rootName": root.get("name", ""),
        "parameters": kwargs["variant_params"],
        # quello che il run usa davvero, anche cio' che non definisce la variante (timeout, thread)
        "effective": {**{k: v for k, v in kwargs["requested"].items() if k == "modality"},
                      **(kwargs.get("params") or {}), "timeout": kwargs["timeout"]},
        "legacy": _legacy_results(folder, root, root_type, tool_id, named),
        "existing": variants.existing_results(root, root_type, pipeline, _session_parts(kwargs)),
    }


_JSON_BODY_ERROR = "Request body must be JSON (Content-Type: application/json)"
_FORM_BODY_ERROR = ("Request body not read by this route, which takes its parameters in the query string or as "
                    "application/x-www-form-urlencoded: nothing was done")
# leggono il corpo da se': file grezzi, e il claim dei worker (lo valida `_claim_body`)
_OWN_BODY = {"uploadDerivative", "uploadFile", "claimJob"}


def _check_request_body(handler, params):
    """400 se la route ignorerebbe il corpo: un `dryRun` non letto farebbe partire un job vero."""
    headers = cherrypy.request.headers
    if handler.__name__ in _OWN_BODY or (
            headers.get("Content-Length", "0") == "0" and not headers.get("Transfer-Encoding")):
        return
    content_type = headers.get("Content-Type", "").split(";")[0].strip().lower()
    if any(p["in"] == "body" for p in handler.description.params):
        # solo il Content-Type: il corpo si legge dopo il controllo di accesso (autoDescribeRoute da' 400 se non e' JSON)
        if content_type != "application/json":
            raise RestException(_JSON_BODY_ERROR)
    # JSON spedito come form (default di `curl -d`): cherrypy ne fa un nome di parametro, ignorato
    elif content_type != "application/x-www-form-urlencoded" or any(k.lstrip().startswith(("{", "[")) for k in params):
        raise RestException(_FORM_BODY_ERROR)


def _claim_session(folder, tool_id, force):
    """Claim atomico dello stato 'queued' su una sessione (anti double-run).

    Ritorna (True, None) se il claim è riuscito, (False, stato_corrente) se un
    job era già attivo. A differenza della run singola non solleva 409: il
    chiamante decide se è un errore (run singola) o uno skip (batch).
    """
    if force:
        _cancel_superseded(folder, tool_id)
        Folder().update(
            {"_id": folder["_id"]},
            {"$set": {f"diadema.{tool_id}.status": "queued"}},
            multi=False,
        )
        return True, None

    res = Folder().update(
        {
            "_id": folder["_id"],
            f"diadema.{tool_id}.status": {"$nin": list(_ACTIVE_STATUSES)},
        },
        {"$set": {f"diadema.{tool_id}.status": "queued"}},
        multi=False,
    )
    if res.matched_count == 0:
        current_status = (
            (Folder().load(folder["_id"], force=True).get("diadema") or {})
            .get(tool_id, {})
            .get("status")
        )
        return False, current_status
    return True, None


def _active_job_id(folder_id, tool_id):
    doc = Folder().load(folder_id, force=True) or {}
    return ((doc.get("diadema") or {}).get(tool_id) or {}).get("job_id")


def _cancel_superseded(folder, tool_id):
    """Rilancio forzato: il job attivo si annulla (non deve girare fino in fondo per poi fallire) e si marca
    subito come superato (lo storico dice da quale job)."""
    state = (folder.get("diadema") or {}).get(tool_id) or {}
    if state.get("status") not in _ACTIVE_STATUSES or not state.get("job_id"):
        return
    cancelled, detail, _ = _cancel_session_job(folder, tool_id)
    job = Job().load(state["job_id"], force=True) if cancelled else None
    # 'uploading' (FreeSurfer Celery): il job e' gia' SUCCESS ma il sotto-task di upload scrivera' ancora
    if job and not _is_foreign_job(job, folder) \
            and (job["status"] in (JobStatus.CANCELED, 824) or state["status"] == "uploading"):
        Job().update({"_id": job["_id"]}, {"$set": {"diademaSupersededBy": ""}}, multi=False)


def _mark_superseded(old_id, new_id):
    """Scrive sul job annullato da un rilancio forzato quale job l'ha sostituito."""
    job = Job().load(old_id, force=True, exc=False) if old_id and ObjectId.is_valid(old_id) else None
    if job and job.get("diademaSupersededBy") == "":
        message = f"Superseded by job {new_id}"
        Job().updateJob(job, log=message + "\n", progressMessage=message,
                        otherFields={"diademaSupersededBy": new_id})


def _record_version(job_id, tool, results):
    """Versione dello strumento anche sul job (lo storico non dipende dai risultati correnti della cartella)."""
    version = (results or {}).get(f"{tool}_version")
    if version and job_id and ObjectId.is_valid(job_id):
        Job().update({"_id": ObjectId(job_id)}, {"$set": {"diademaToolVersion": str(version)[:200]}}, multi=False)


_JOB_STATUS = {JobStatus.INACTIVE: "inactive", JobStatus.QUEUED: "queued", JobStatus.RUNNING: "running",
               JobStatus.SUCCESS: "completed", JobStatus.ERROR: "error", JobStatus.CANCELED: "cancelled",
               824: "cancelling"}
_HISTORY_DEPTH = 4


def _readable_folder_ids(folder, user):
    """La cartella e le sottocartelle leggibili dall'utente (dataset -> sub -> ses)."""
    def readable(parents):
        return [f for f in Folder().find({"parentId": {"$in": parents}, "parentCollection": "folder"})
                if Folder().hasAccess(f, user=user, level=AccessType.READ)]

    ids, frontier = [str(folder["_id"])], [folder["_id"]]
    for _ in range(_HISTORY_DEPTH):
        children = readable(frontier)
        # di derivatives/ servono solo le pipeline (bersagli dei job sul dataset, es. la validazione di un
        # derivato): sotto non ci sono job e gli alberi FreeSurfer pesano
        pipelines = readable([f["_id"] for f in children if f["name"] == "derivatives"])
        frontier = [f["_id"] for f in children if f["name"] != "derivatives"]
        ids += [str(f["_id"]) for f in children + pipelines]
    return ids


def hide_job_labels(event):
    """Job DIADEMA in `GET/PUT job...`: senza piu' READ sulla cartella il titolo non ripete soggetto, sessione o
    nome, e log e messaggio di avanzamento sono nascosti (il creatore continua a vedere i suoi job anche dopo una
    revoca). Cartella cancellata: ridotti per tutti, admin compreso (scelta prudente). Le notifiche live di
    girder_jobs non passano da qui (docs/bug-noti.md)."""
    value = event.info.get("returnVal")
    jobs = {str(j["_id"]): j for j in (value if isinstance(value, list) else [value])
            if isinstance(j, dict) and " – " in str(j.get("title")) and ObjectId.is_valid(str(j.get("_id")))}
    user = getCurrentUser()
    if not jobs or not user:  # senza utente: il token del job stesso
        return
    readable = {}
    for raw in Job().find({"_id": {"$in": [ObjectId(i) for i in jobs]}, "handler": HANDLER},
                          fields=["sessionFolderId", "diademaTarget"]):
        folder_id = raw.get("sessionFolderId") or (raw.get("diademaTarget") or {}).get("folderId")
        if folder_id not in readable:
            folder = Folder().load(folder_id, force=True, exc=False) if folder_id else None
            readable[folder_id] = bool(folder) and Folder().hasAccess(folder, user=user, level=AccessType.READ)
        if not readable[folder_id]:
            job = jobs[str(raw["_id"])]
            job["title"] = job["title"].split(" – ")[0]
            if job.get("log"):  # il log del tool contiene percorsi e nomi BIDS
                job["log"] = ["Log hidden: you no longer have read access to this data.\n"]
            if job.get("progress"):
                job["progress"]["message"] = ""


def _job_entry(job, users):
    """Voce dello storico: solo campi scelti, mai il documento (token, log, percorsi restano fuori)."""
    from girder.models.user import User

    kwargs = job.get("kwargs") or {}
    if isinstance(kwargs, str):
        kwargs = json.loads(kwargs)
    if job.get("handler") == HANDLER:
        inputs = kwargs.get("inputs") or []
        params = {k: kwargs[k] for k in ("timeout", "params", "variant") if kwargs.get(k) is not None}
        if inputs:
            params["modalities"] = sorted({i["modality"] for i in inputs if i.get("modality")})
            params["file_ids"] = [i["file_id"] for i in inputs]
        if job.get("diademaDerivativesRootId") and job.get("sessionFolderId"):
            params["derivativesRootId"] = str(job["diademaDerivativesRootId"])
    else:
        params = job.get("diademaParams") or {}
    uid = job.get("userId")
    if uid not in users:
        user = User().load(uid, force=True, exc=False) if uid else None
        users[uid] = {"id": str(uid), "login": (user or {}).get("login")}
    return {
        "job_id": str(job["_id"]),
        "tool": job.get("tool"),
        "session_folder_id": job.get("sessionFolderId"),
        "target_folder_id": (job.get("diademaTarget") or {}).get("folderId"),
        "user": users[uid],
        "params": params,
        "status": _JOB_STATUS.get(job["status"], str(job["status"])),
        "job_status": job["status"],
        "tool_version": job.get("diademaToolVersion"),
        "superseded_by": job.get("diademaSupersededBy") or None,
        "batch_id": job.get("diademaBatchId"),
        "created": job.get("created"),
        "updated": job.get("updated"),
    }


def _release_session_claim(folder_id, tool_id):
    """Rilascia il claim 'queued' dopo un dispatch fallito.

    Senza questo la sessione resterebbe bloccata in 'queued' e ogni run
    successiva verrebbe respinta con 409.
    """
    Folder().update(
        {"_id": folder_id},
        {"$set": {f"diadema.{tool_id}.status": "error"}},
        multi=False,
    )
    # Gli item marcati 'queued' al dispatch tornano liberi ('error')
    _propagate_session_status_to_items(folder_id, tool_id, {"status": "error"})


def _load_folder(folder_id, user, level=AccessType.WRITE):
    """Carica la cartella con `level`; None se assente, id malformato o senza permessi (exc=False non copre AccessException)."""
    try:
        return Folder().load(folder_id, user=user, level=level, exc=False)
    except (AccessException, ValidationException):
        return None


def _own_job_folder(folder_id, tool_id, user):
    """La cartella, anche senza WRITE, se il suo job corrente e' di `user` (ed e' di questa cartella)."""
    folder = Folder().load(folder_id, force=True, exc=False) if ObjectId.is_valid(folder_id) else None
    job_id = (((folder or {}).get("diadema") or {}).get(tool_id) or {}).get("job_id")
    job = Job().load(job_id, force=True, exc=False) if job_id and ObjectId.is_valid(job_id) else None
    # solo un job ancora vivo: fra claim e dispatch di un rilancio altrui il vecchio job chiuso risulta "corrente"
    own = (job and job.get("userId") == user["_id"] and job.get("sessionFolderId") == str(folder["_id"])
           and job.get("status") in (JobStatus.INACTIVE, JobStatus.QUEUED, JobStatus.RUNNING))
    return folder if own else None


def _batch_root_name(batch, user):
    """Nome della radice del batch, solo a chi la legge ancora."""
    root = _load_folder(batch["rootFolderId"], user, AccessType.READ)
    return batch.get("rootFolderName", "") if root else ""


def _cancel_session_job(folder, tool_id):
    """Annulla il job attivo di un tool su una sessione.

    Condiviso fra cancel singolo e cancel batch: la logica di cancellazione va
    tenuta in un posto solo, come per la propagazione di stato.
    Ritorna (True, job_id, None) oppure (False, motivo, http_status).
    """
    from bson import ObjectId

    tool_data = (folder.get("diadema") or {}).get(tool_id) or {}
    status = tool_data.get("status")
    job_id = tool_data.get("job_id")

    if status not in _ACTIVE_STATUSES:
        return False, f"No active job for '{tool_id}' (status: {status})", 400
    if not job_id:
        return False, f"job_id not found for '{tool_id}'", 400

    job = Job().load(ObjectId(job_id), force=True)
    if not job:
        return False, f"Job {job_id} not found", 404

    key = f"diadema.{tool_id}.status"
    active_items = _session_nifti_query(folder, {key: {"$in": list(_ACTIVE_STATUSES)}})

    # Job pull attivo di questa sessione: transizione vera a CANCELED, lo stato lo scrive l'evento
    foreign = _is_foreign_job(job, folder)
    terminal = job["status"] in (JobStatus.SUCCESS, JobStatus.ERROR, JobStatus.CANCELED)
    if job.get("handler") == HANDLER and not foreign and not terminal:
        try:
            Job().cancelJob(job)
        except ValidationException:
            return False, f"Job '{tool_id}' already finished on this session", 409
        return True, job_id, None

    # Job già chiuso, di un'altra sessione (stato ereditato da una copia) o Celery rimasto
    # dall'upgrade: nessun worker chiuderà più lo stato, lo si chiude qui.
    # Update condizionale sullo stato attivo: se la sessione si è chiusa dopo il load
    # del documento, non si sovrascrive nulla.
    res = Folder().update(
        # job_id: un rilancio successivo al load del documento non si tocca
        {"_id": folder["_id"], key: {"$in": list(_ACTIVE_STATUSES)}, f"diadema.{tool_id}.job_id": job_id},
        {"$set": {key: "cancelled"}},
        multi=False,
    )
    if res.matched_count == 0:
        return False, f"Job '{tool_id}' already finished on this session", 409
    Item().update(active_items, {"$set": {key: "cancelled"}}, multi=True)
    if not foreign and not terminal and job["status"] == 824:
        # le transizioni di default dei vecchi job Celery (senza handler) non ammettono 824 -> CANCELED
        Job().update({"_id": job["_id"]}, {"$set": {"status": JobStatus.CANCELED}})
    elif not foreign and not terminal:
        try:
            Job().updateJob(job, status=JobStatus.CANCELED)
        except ValidationException as exc:
            logger.warning("[diadema] cannot cancel the leftover job %s: %s", job_id, exc)
    return True, job_id, None


# 100 MiB: cherrypy limita comunque il corpo a server.max_request_body_size (default 100 MiB)
_MAX_DERIVATIVE_BYTES = 100 * 1024 * 1024
_DERIVATIVE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,254}")  # MRIQC 26: <nome>+iqms.json
# report: HTML nella radice della pipeline (come MRIQC); logs: derivatives/<tool>/logs/, escluso da .bidsignore
# figures: sub-<pl>/figures/ (figure dei report, layout di MRIQC)
_DERIVATIVE_DATATYPES = ("anat", "func", "dwi", "perf", "fmap", "pet", "report", "logs", "figures")
# config del run di MRIQC: tiene il suo nome (unico per run) in logs/
_RUN_CONFIG_RE = re.compile(r"config-[0-9]{8}-[0-9]{6}_[0-9a-f-]{36}\.toml")
_BIDSIGNORE = "logs/\n*.html\nfigures\n*+iqms.json\n*+iqms.parquet\ngroup_*.tsv\n*_stats.tsv\n"  # come MRIQC 26, + LST-AI
# in piu' per i comandi di una suite: estensioni e tabelle che il validatore non conosce
_SUITE_BIDSIGNORE = "*.lta\n*.stats\n*_volumes.tsv\n*_qc.tsv\n"
# albero di un tool (es. subjects dir di FreeSurfer): nomi non BIDS, ignorati per intero
_TREE_BIDSIGNORE = "logs/\nsub-*/\n"
_TREE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,254}")  # aparc+aseg.mgz
_TREE_MAX_DEPTH = 6


def _pipeline_folder(root, root_type, tool, owner):
    """`derivatives/<tool>` sotto la radice (creata se manca)."""
    parent, parent_type = root, root_type
    for part in ("derivatives", tool):
        parent = Folder().createFolder(parent, part, parentType=parent_type, creator=owner, reuseExisting=True)
        parent_type = "folder"
    return parent


def _job_pipeline_folder(job, root, root_type, tool, owner):
    """La cartella della variante del job; se nel frattempo e' stata tolta si ricrea con il suo `diademaVariant`."""
    kwargs = variants.job_kwargs(job)
    name = variants.pipeline_name(tool, kwargs)
    if "variant_params" in kwargs and not variants.find_path(root, root_type, ("derivatives", name)):
        variants.reserve(root, root_type, tool, kwargs, owner)
    return _pipeline_folder(root, root_type, name, owner)


def _ensure_text_item(folder, name, text, owner, update=None):
    """Crea `name` nella cartella se non c'e'. Un file gia' presente, magari dell'utente, si tocca solo se
    `update(contenuto)` ritorna il nuovo contenuto (None: resta com'e')."""
    import io

    from girder.models.upload import Upload

    # reuseExisting: due risultati concorrenti non creano "dataset_description.json (1)"
    item = Item().createItem(name, owner, folder, reuseExisting=True)
    old = next(Item().childFiles(item, limit=1), None)
    if old is not None:
        if update is None:
            return
        try:
            with File().open(old) as f:
                text = update(f.read().decode())
        except UnicodeDecodeError:  # non e' un file nostro: riscriverlo lo rovinerebbe
            return
        if text is None:
            return
    data = text.encode()
    new = Upload().uploadFromFile(io.BytesIO(data), len(data), name, "item", item, owner)
    if old is not None:
        # tutti tranne il nuovo, non solo `old`: due job concorrenti lascerebbero due file nell'item
        for f in list(Item().childFiles(item)):
            if f["_id"] != new["_id"]:
                File().remove(f)


def _add_missing_lines(current, wanted):
    """`current` piu' le righe di `wanted` che mancano (mai righe tolte); None se ci sono gia' tutte."""
    have = {line.strip() for line in current.splitlines()}
    missing = [line for line in wanted.splitlines() if line not in have]
    if not missing:
        return None
    return "".join(f"{line}\n" for line in (*current.splitlines(), *missing))


def _update_generator_version(current, generator, new_version=True):
    """Il dataset_description con la nuova `GeneratedBy.Version`, solo se lo stesso generatore (Name) l'ha
    scritto con un'altra versione; None altrimenti. Senza `new_version` si sostituisce solo `unknown`."""
    try:
        doc = json.loads(current)
        entry = doc["GeneratedBy"][0]
        if generator["Version"] == "unknown" or entry["Name"] != generator["Name"] \
                or entry.get("Version") == generator["Version"] \
                or not (new_version or entry.get("Version") == "unknown"):
            return None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    entry["Version"] = generator["Version"]
    entry.pop("CodeURL", None)  # indicherebbe la versione vecchia
    entry.pop("Container", None)
    if "Container" in generator:
        entry["Container"] = generator["Container"]
    return json.dumps(doc, indent=2) + "\n"


_IMAGE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,511}")


def _image_without_host(image):
    """Il riferimento dell'immagine senza l'host del registry (i derivati escono dall'istituto), o None se non
    valido. Host = primo componente con "." o ":" o "localhost", come per Docker."""
    if not isinstance(image, str) or "//" in image or not _IMAGE_RE.fullmatch(image):
        return None
    head, slash, rest = image.partition("/")
    if slash and ("." in head or ":" in head or head == "localhost"):
        image = rest
    return image or None

def _drop_registry_host(results):
    """`container_image` dei risultati senza host del registry, prima di salvarli: chi ha READ sui risultati non
    vede il registry interno. Valore non valido: tolto."""
    if "container_image" in results:
        image = _image_without_host(results.pop("container_image"))
        if image:
            results["container_image"] = image


# i derivati stanno in <dataset>/derivatives/<tool>/: il dataset sorgente (`bids:raw:`) e' due livelli sopra
_RAW_LINK = "../.."


def _is_source_dataset(root, root_type, folder):
    """True se la radice dei derivati e' il dataset BIDS che contiene `folder` (il piu' vicino: gli URI `bids:raw:` sono relativi a quello)."""
    return root_type == "folder" and _is_dataset_root(root) and _derivatives_root({}, folder)[1]["_id"] == root["_id"]


def _update_description(current, description, new_version=False):
    """Il dataset_description esistente con `DatasetLinks.raw` se manca, senza togliere campi ne' cambiare un
    `raw` gia' scritto; None se non c'e' nulla da cambiare. Una versione `unknown` si sostituisce sempre; le
    altre si aggiornano solo con
    `new_version` (report di un tool sul dataset, riscritti per intero): nei derivati di sessione i file
    vecchi risulterebbero prodotti dalla versione nuova."""
    text = _update_generator_version(current, description["GeneratedBy"][0], new_version)
    try:
        doc = json.loads(text or current)
        links = doc.get("DatasetLinks", {})
        if "DatasetLinks" in description and "raw" not in links:
            doc["DatasetLinks"] = {**links, **description["DatasetLinks"]}
            return json.dumps(doc, indent=2) + "\n"
    except (ValueError, TypeError, AttributeError):  # non e' un oggetto JSON: non si tocca
        pass
    return text


def _ensure_derivative_dataset(job, folder, tool, results, bidsignore=_BIDSIGNORE, new_version=False):
    """BIDS-Derivatives: dataset_description.json (DatasetType, GeneratedBy) e .bidsignore della pipeline."""
    from girder.models.user import User

    from .settings import PluginSettings

    owner = User().load(job["userId"], force=True)
    model, root, root_type = _write_root(job, folder)
    kwargs = variants.job_kwargs(job)
    pipeline = _job_pipeline_folder(job, root, root_type, tool, owner)
    manifest = (Setting().get(PluginSettings.TOOL_MANIFESTS) or {}).get(tool) or {}
    # `mriqc --version` stampa "MRIQC v25.1.0...": in GeneratedBy.Version va solo il numero
    raw = str(results.get(f"{tool}_version") or "")
    found = re.search(r"\d+(?:\.\d+)+\S*", raw)
    description = {
        # tool sul dataset intero (I3c): non sono in _TOOL_CONFIG, il nome viene dal manifest
        "Name": (_TOOL_CONFIG.get(tool) or {}).get("title_prefix") or manifest.get("title") or tool,
        "BIDSVersion": "1.9.0",
        "DatasetType": "derivative",
        "GeneratedBy": [{"Name": manifest.get("name") or tool,
                         "Version": found.group(0) if found else (raw or "unknown")}],
    }
    image = results.get("container_image")  # gia' senza host: _drop_registry_host in postResults
    if image:
        description["GeneratedBy"][0]["Container"] = {"Type": "docker", "Tag": image}
    # niente Authors: chi ha lanciato cosa resta dentro Girder (userId del job, creatore degli item), non esce
    # con il dataset esportato (decisione 2026-12-26)
    if kwargs.get("variant"):
        description["Name"] += f" ({kwargs['variant']})"
        description["GeneratedBy"][0]["Description"] = (
            f"Variant '{kwargs['variant']}', parameters: "
            f"{json.dumps(kwargs.get('variant_params') or {}, sort_keys=True)}")
    elif "variant_params" in kwargs:  # derivatives/<tool>: solo default
        description["GeneratedBy"][0]["Description"] = (
            f"Default parameters: {json.dumps(kwargs['variant_params'], sort_keys=True)}")
    if _is_source_dataset(root, root_type, folder):
        description["DatasetLinks"] = {"raw": _RAW_LINK}
        description["SourceDatasets"] = [{"URL": _RAW_LINK}]  # solo nei file nuovi
    _ensure_text_item(pipeline, "dataset_description.json", json.dumps(description, indent=2) + "\n", owner,
                      lambda current: _update_description(current, description, new_version))
    _ensure_text_item(pipeline, "README", f"{description['Name']}\n\nBIDS derivatives produced with "
                      f"{description['GeneratedBy'][0]['Name']} through BIDS Hive (Girder).\n"
                      f"Tool version{' and container image' if image else ''} in dataset_description.json; "
                      "each job has a provenance file in logs/.\nResearch results, not a diagnosis.\n", owner)
    _ensure_text_item(pipeline, ".bidsignore", bidsignore, owner,
                      lambda current: _add_missing_lines(current, bidsignore))


def _remove_legacy_iqm(job, folder, tool, parent, name):
    """`<nome>.json` di MRIQC 25.1 accanto al nuovo `<nome>+iqms.json`: si toglie solo se e' un item fra i
    derivati registrati dal run precedente dello stesso tool sulla stessa sessione, con quel solo file."""
    legacy = Item().findOne({"folderId": parent["_id"], "name": name.replace("+iqms", "")})
    if not legacy:
        return
    results = ((folder.get("diadema") or {}).get(tool) or {}).get("results") or {}
    if str(legacy["_id"]) in (results.get("derivative_item_ids") or []) \
            and [f["name"] for f in Item().childFiles(legacy)] == [legacy["name"]]:
        Item().remove(legacy)
    else:  # nel log del job (proprietario e admin), dove le etichette sub-/ses- sono ammesse
        Job().updateJob(job, log=f"Warning: {legacy['name']} from an earlier run was left next to {name}: "
                                 "it was not recognised as an upload of this session.\n")


# risorse effettive accettate dal worker nella provenienza, con il massimo di ciascuna
_RESOURCE_LIMITS = {"nprocs": 1024, "mem_gb": 4096, "openmp": 1024, "threads": 1024}


def _write_provenance(pipeline, owner, job, raw_version, results=None):
    """File di provenienza del job in `logs/` (in .bidsignore): sopravvive al download."""
    record = variants.finish(job, raw_version)
    peak = (results or {}).get("memory_peak_gib")  # picco del contenitore (cgroup), page cache compresa
    if type(peak) in (int, float) and 0 < peak <= 1_000_000:  # niente NaN o inf: il file resta JSON valido
        record["memoryPeakGiB"] = peak
    sent = (results or {}).get("resources")
    used = {k: v for k, v in (sent.items() if isinstance(sent, dict) else ())
            if k in _RESOURCE_LIMITS and type(v) in (int, float) and 0 < v <= _RESOURCE_LIMITS[k]}
    if used:  # es. nprocs vuoto al lancio: il valore che il worker ha ricavato dal cgroup
        record["effective"]["params"] = {**(record["effective"].get("params") or {}), **used}
    kwargs = variants.job_kwargs(job)
    pl, sl = kwargs.get("participant_label"), kwargs.get("session_label")
    name = (bids_prefix(pl, sl) if pl else "") + f"{job['tool']}-{job['_id']}_provenance.json"
    logs = _writable_folder(pipeline, ("logs",), owner)
    text = json.dumps(record, indent=2) + "\n"
    _ensure_text_item(logs, name, text, owner, lambda current: text)


def _running_pull_job(job_id):
    """Il job pull RUNNING il cui job token e' quello della richiesta. 400 id non valido; 403 token/job
    non validi; 409 job non RUNNING. Condivisa con i risultati dei bersagli (targets.py)."""
    try:
        oid = ObjectId(job_id)
    except Exception:
        raise RestException("invalid jobId", 400)
    job = Job().load(oid, force=True)
    tokens = (job or {}).get("diademaTokens") or []
    # Si confronta l'id con il job token registrato dal claim: ensureTokenScopes accetterebbe
    # qualunque token utente (USER_AUTH), anche quello del proprietario.
    if (
        not job
        or job.get("handler") != HANDLER
        or not tokens
        or str(getCurrentToken()["_id"]) != str(tokens[0])
    ):
        raise RestException("Token not valid for this job", 403)
    if job["status"] != JobStatus.RUNNING:
        raise RestException("The job is not running", 409)
    return job


def _registered_pull_job(job_id):
    """Guardia degli endpoint dei risultati: il token corrente deve essere il job token del claim.

    Ritorna (job, cartella sessione, tool). 400 id non valido; 403 token/job non validi;
    409 job non RUNNING o sessione rilanciata/non attiva.
    """
    job = _running_pull_job(job_id)
    tool = job.get("tool")
    session_id = job.get("sessionFolderId")
    folder = Folder().load(session_id, force=True, exc=False) if session_id else None
    state = ((folder or {}).get("diadema") or {}).get(tool) or {}
    if state.get("job_id") != str(job["_id"]) or state.get("status") not in (
        *_ACTIVE_STATUSES,
        "completed",
    ):
        raise RestException("Session relaunched or not active", 409)
    return job, folder, tool


def _job_file_ids(job):
    """I file che un job di sessione puo' leggere: input, sidecar e metadati ereditati, scelti dal
    server al lancio."""
    kwargs = job.get("kwargs") or {}
    if isinstance(kwargs, str):
        kwargs = json.loads(kwargs)
    inputs = kwargs.get("inputs") or []
    return {str(f.get("file_id")) for f in (
        *inputs, *(s for i in inputs for s in i.get("sidecars") or []), *(kwargs.get("aux") or []))}


def _reading_job(job_id):
    """Guardia delle letture: (job, proprietario, cartella bersaglio o None). Come per i risultati:
    job token del claim, job RUNNING, sessione o bersaglio non rilanciati."""
    from girder.models.user import User
    from .targets import _target_job

    job = _running_pull_job(job_id)
    target = None
    if job.get("diademaTarget") and not job.get("sessionFolderId"):
        _, target, _ = _target_job(job_id)
    else:
        _registered_pull_job(job_id)
    return job, User().load(job["userId"], force=True), target


def _body_size():
    """Content-Length del corpo grezzo di un derivato: 411 se manca, 413 oltre il limite."""
    import cherrypy

    try:
        size = int(cherrypy.request.headers.get("Content-Length", ""))
    except ValueError:
        raise RestException("Content-Length is required", 411)
    if size > _MAX_DERIVATIVE_BYTES:
        raise RestException("Derivative too large", 413)
    return size


def _store_body(parent, name, size, owner, job):
    """Il corpo della richiesta come file dell'item `name` in `parent` (stesso nome = file sostituito).

    I file vecchi si tolgono solo a upload riuscito: un upload incompleto o fallito non deve far
    perdere il derivato precedente. Condivisa con i risultati dei bersagli (targets.py).
    """
    import cherrypy
    from girder.models.upload import Upload
    from girder.utility import RequestBodyStream

    # Stessa semantica di bids_upload_derivative: stesso nome = file sostituito
    item = Item().createItem(name, owner, parent, reuseExisting=True)
    old_files = list(Item().childFiles(item))
    try:
        new = Upload().uploadFromFile(
            RequestBodyStream(cherrypy.request.body), size, name, "item", item, owner
        )
    except Exception:
        logger.warning("[diadema] derivative upload failed (job=%s)", job["_id"])
        # uploadFromFile non annulla l'upload parziale se solleva: lo si scarta qui
        for partial in list(Upload().find(
            {"parentType": "item", "parentId": item["_id"], "userId": owner["_id"]}
        )):
            Upload().cancelUpload(partial)
        raise
    if "itemId" not in new:  # corpo piu' corto del Content-Length: restituisce l'upload
        Upload().cancelUpload(new)
        raise RestException("Incomplete upload", 400)
    for old in old_files:
        if old["_id"] != new["_id"]:
            File().remove(old)
    return item


def _has_unsafe_keys(obj):
    """True se un dict annidato ha chiavi che iniziano con '$' o contengono '.' (operatori/path Mongo)."""
    if isinstance(obj, dict):
        return any(
            not isinstance(k, str) or k.startswith("$") or "." in k or _has_unsafe_keys(v)
            for k, v in obj.items()
        )
    if isinstance(obj, list):
        return any(_has_unsafe_keys(v) for v in obj)
    return False


def _derivatives_root(job, folder):
    """Radice dei derivati: `diademaDerivativesRootId`, altrimenti l'antenato BIDS piu' vicino (con
    dataset_description.json). Fuori da un dataset BIDS non si scrive (400)."""
    root_id = job.get("diademaDerivativesRootId")
    if root_id:
        root = Folder().load(root_id, force=True, exc=False)
        if not root:
            raise RestException("Cannot determine the derivatives root", 400)
        return Folder(), root, "folder"
    cur = folder
    for _ in range(16):
        if _is_dataset_root(cur):
            return Folder(), cur, "folder"
        if cur.get("parentCollection") != "folder":
            break
        cur = load_folder(cur["parentId"])
        if not cur:
            break
    raise RestException("This session is not inside a BIDS dataset: dataset_description.json not found above it "
                        "(put the subjects in a dataset folder with dataset_description.json)", 400)


def _in_derivative_dataset(folder):
    """True se la sessione sta in un dataset derivato: una cartella `derivatives` fino alla radice BIDS (anche senza
    dataset_description.json) o subito sopra (layout `derivatives/<pipeline>/`), o la radice piu' vicina con
    DatasetType "derivative"."""
    cur = folder
    for _ in range(16):
        if cur["name"] == "derivatives":
            return True
        if _is_dataset_root(cur):
            break
        if cur.get("parentCollection") != "folder":
            return False
        cur = load_folder(cur["parentId"])
        if not cur:
            return False
    up = cur
    for _ in range(2):  # genitore e nonno della radice: un antenato piu' lontano non conta
        if up.get("parentCollection") != "folder":
            break
        up = load_folder(up["parentId"])
        if not up:
            break
        if up["name"] == "derivatives":
            return True
    return cached(("derivative", cur["_id"]), lambda: _described_as_derivative(cur))


def _described_as_derivative(root):
    """DatasetType "derivative": dall'indice di bids_import sulla cartella, altrimenti dal file."""
    description = (root.get("bids") or {}).get("description")
    if not description:
        item = Item().findOne({"folderId": root["_id"], "name": "dataset_description.json"})
        # il file piu' recente, come bids_import; un errore di lettura (assetstore) non fa passare il lancio
        file = item and File().findOne({"itemId": item["_id"]}, sort=[("created", -1)])
        if not file:
            return False
        try:
            with File().open(file) as f:
                description = json.loads(f.read(1 << 20))
        except ValueError:  # JSON o codifica rotti: non derivato
            return False
    return isinstance(description, dict) and description.get("DatasetType") == "derivative"


def _write_root(job, folder):
    """`_derivatives_root` per lanciare o scrivere. Per i job di sessione (ricontrollati anche se gia' accodati):
    niente dataset derivati e la radice esplicita deve essere quella automatica. I job sul bersaglio no."""
    model, root, root_type = _derivatives_root(job, folder)
    if not job.get("diademaTarget") and _in_derivative_dataset(folder):
        raise RestException("Tools cannot run on a derivative dataset yet (a folder named derivatives is on the path, or DatasetType is derivative): launch them on the raw BIDS dataset", 400)
    if (job.get("diademaDerivativesRootId") and not job.get("diademaTarget")
            and root["_id"] != _derivatives_root({}, folder)[1]["_id"]):
        raise RestException("derivativesRootId must be the BIDS dataset folder of the session (the nearest one "
                            "above it with dataset_description.json): leave it out", 400)
    return model, root, root_type


def _prune_tree(job, folder, tool):
    """Dopo un run completo riuscito: toglie dalla cartella del soggetto (albero) o della sessione
    (results.files) i resti di un run precedente, cioe' gli item marcati `diademaTree` da questo tool per la stessa sessione e non ricaricati dal job. Il resto
    (file aggiunti a mano, di altre sessioni, in cartelle senza WRITE del proprietario) resta. Solo a
    risultati registrati: un job fallito non perde nulla."""
    from girder.models.user import User

    owner = User().load(job["userId"], force=True)
    model, root, root_type = _write_root(job, folder)
    kwargs = json.loads(job["kwargs"]) if isinstance(job.get("kwargs"), str) else job["kwargs"]
    if not _can_write_derivatives(model, root, root_type, variants.pipeline_name(tool, kwargs), owner):
        return
    parent, parent_type = root, root_type
    for name in ("derivatives", variants.pipeline_name(tool, kwargs), *_session_parts(kwargs)):
        parent = Folder().findOne({"parentId": parent["_id"], "parentCollection": parent_type, "name": name})
        if not parent:
            return
        parent_type = "folder"
    keep = set(job.get("diademaTreeItems") or [])
    if not keep:  # niente di caricato: non si tocca niente
        return
    session_id = job.get("sessionFolderId")
    others = locked = 0
    folders, todo = [], [parent]
    while todo:
        current = todo.pop()
        folders.append(current)
        todo += list(Folder().find({"parentId": current["_id"], "parentCollection": "folder"}))
    for current in reversed(folders):  # dalle foglie
        writable = Folder().hasAccess(current, user=owner, level=AccessType.WRITE)
        for item in list(Folder().childItems(current)):
            if item["_id"] in keep:
                continue
            mark = item.get("diademaTree") or {}
            if mark.get("tool") != tool or mark.get("sessionId") != session_id:
                others += 1
            elif not writable:
                locked += 1
            else:
                Item().remove(item)
        if writable and current["_id"] != parent["_id"] and not Folder().findOne({"parentId": current["_id"]}) \
                and not next(iter(Folder().childItems(current, limit=1)), None):
            Folder().remove(current)
    if others or locked:  # solo conteggi: i nomi possono contenere dati
        Job().updateJob(job, log=f"Files left in the subject folder: {others} files not written by this "
                                 f"session's runs, {locked} old files without write permission.\n")


def _is_foreign_job(job, folder):
    """True se il job appartiene a un'altra sessione (es. stato ereditato da una copia)."""
    owner = job.get("sessionFolderId")
    return bool(owner) and owner != str(folder["_id"])


class DiademaResource(Resource):
    def handleRoute(self, method, path, params):
        if method.upper() in ("POST", "PUT"):
            _check_request_body(self._matchRoute(method.lower(), path)[1], params)
        return super().handleRoute(method, path, params)

    def __init__(self):
        super().__init__()
        self.resourceName = "bids_hive"

        # Job DIADEMA consegnati ai worker registrati (F1.g), vedi pull_jobs.py
        pull = PullJobs()
        self.route("GET", ("job", "stats"), pull.stats)
        self.route("POST", ("workers", "claim"), pull.claimJob)
        self.route("GET", ("workers", "queue"), pull.queuedJobs)
        self.route("POST", ("workers", "test"), pull.testWorker)
        self.route("POST", ("workers", "manifest", "approve"), pull.approveManifest)
        self.route("GET", ("tools",), self.getTools)
        self.route("GET", ("instance",), self.getInstance)
        self.route("GET", ("folder", ":folderId", "jobs"), self.getJobHistory)
        self.route("POST", ("job", ":jobId", "derivative"), self.uploadDerivative)
        self.route("POST", ("job", ":jobId", "results"), self.postResults)
        self.route("GET", ("job", ":jobId", "files"), self.listJobFolder)
        self.route("GET", ("job", ":jobId", "file", ":fileId"), self.downloadJobFile)
        self.route("POST", ("job", ":jobId", "release"), self.releaseJob)
        self.route("GET", ("settings",), self.getSettings)
        self.route("GET", ("widget_settings",), self.getWidgetSettings)
        self.route("PUT", ("settings",), self.updateSettings)
        # Session-level endpoints (BIDS ses-XX / sub-XX folder)
        self.route("POST", ("session", ":folderId", "run", ":toolId"), self.runSessionTool)
        self.route("POST", ("session", ":folderId", "cancel", ":toolId"), self.cancelSessionJob)
        self.route("POST", ("session", ":folderId", "reset", ":toolId"), self.resetSessionJob)
        self.route("GET", ("session", ":folderId", "results"), self.getSessionResults)
        self.route("GET", ("session", ":folderId", "participant_label"), self.resolveSessionParticipantLabel)
        self.route("GET", ("session", ":folderId", "files"), self.getSessionFiles)
        # Batch multi-soggetto (dataset root / sub-XX)
        self.route("GET", ("batch", "targets"), self.listBatchTargets)
        self.route("POST", ("batch", "run", ":toolId"), self.runBatch)
        self.route("GET", ("batch", ":batchId", "status"), self.getBatchStatus)
        self.route("POST", ("batch", ":batchId", "cancel"), self.cancelBatch)
        self.route("GET", ("batch",), self.listBatches)

    # access.token: il chiamante e' un worker col job token (nessun utente); l'autorizzazione
    # vera e' in _registered_pull_job.
    @access.token
    @autoDescribeRoute(
        Description("Uploads a derivative (raw body) of the pull job, under derivatives/mriqc.")
        .param("jobId", "Job ID", paramType="path")
        .param("name", "Derivative file name", required=True)
        .param("path", "Only with datatype 'tree': folder inside the subject folder.", required=False, default="")
        .param("datatype", "anat | func | dwi | perf | fmap | pet", required=True)
        .param("toolVersion", "Version of the tool that produced the file", required=False, default="")
        .errorResponse("Invalid name or datatype", 400)
        .errorResponse("Invalid token or permissions lost", 403)
        .errorResponse("Job not active", 409)
        .errorResponse("Derivative too large", 413)
    )
    def uploadDerivative(self, jobId, name, datatype, path, toolVersion, params):
        from girder.models.user import User

        job, folder, tool = _registered_pull_job(jobId)
        kwargs = job.get("kwargs") or {}
        if isinstance(kwargs, str):
            kwargs = json.loads(kwargs)
        tree = datatype == "tree" and bool(kwargs.get("tree"))
        subdirs = path.split("/") if path else []
        if tree:
            if len(subdirs) > _TREE_MAX_DEPTH or not all(_TREE_NAME_RE.fullmatch(p) for p in (*subdirs, name)):
                raise RestException("Invalid name or path", 400)
        elif path or not _DERIVATIVE_NAME_RE.fullmatch(name) or datatype not in _DERIVATIVE_DATATYPES:
            raise RestException("Invalid name or datatype", 400)
        pl, sl = kwargs.get("participant_label"), kwargs.get("session_label")
        if not pl:
            raise RestException("Subject label missing from the job", 409)
        prefix = bids_prefix(pl, sl)
        if not tree and (not name.startswith(prefix) or (not sl and "_ses-" in name)) \
                and not (datatype == "logs" and _RUN_CONFIG_RE.fullmatch(name)):  # nomi BIDS: entita' sub/ses del job in testa, mai una sessione estranea
            raise RestException(f"The derivative name must start with {prefix}", 400)
        size = _body_size()
        owner = User().load(job["userId"], force=True)
        model, root, root_type = _write_root(job, folder)
        # Permesso verificato al momento dell'upload: il proprietario puo' averlo perso dopo il lancio
        if not _can_write_derivatives(model, root, root_type, variants.pipeline_name(tool, kwargs), owner):
            raise RestException("The owner no longer has WRITE on the derivatives root", 403)

        parent = _job_pipeline_folder(job, root, root_type, tool, owner)
        variants.check_version(parent, toolVersion)  # prima di scrivere: mai due versioni nella stessa variante
        if tree:  # convenzione SUBJECTS_DIR: derivatives/<tool>/sub-<pl>[_ses-<sl>]/<albero del soggetto>
            parts = (prefix[:-1], *subdirs)
        else:
            parts = {"report": (), "logs": ("logs",),
                     "figures": (f"sub-{pl}", "figures")}.get(datatype, (*_session_parts(kwargs), datatype))
        parent = _writable_folder(parent, parts, owner)
        item = _store_body(parent, name, size, owner, job)
        variants.stamp(item, job, toolVersion)
        if not tree and name.endswith("+iqms.json"):
            _remove_legacy_iqm(job, folder, tool, parent, name)
        # results.files (tree False): stessa marcatura dell'albero; i log restano
        if tree or (kwargs.get("tree") is False and datatype != "logs"):  # vedi _prune_tree
            mark = {"tool": tool, "sessionId": str(folder["_id"]), "jobId": str(job["_id"])}
            Item().update({"_id": item["_id"]}, {"$set": {"diademaTree": mark}}, multi=False)
            Job().update({"_id": job["_id"]}, {"$addToSet": {"diademaTreeItems": item["_id"]}}, multi=False)
        return {"item_id": str(item["_id"])}

    @access.token
    @autoDescribeRoute(
        Description("Downloads a file the pull job may read (job token).")
        .param("jobId", "Job ID", paramType="path")
        .param("fileId", "File ID", paramType="path")
        .errorResponse("Invalid token, or not a file of this job", 403)
        .errorResponse("Job not active", 409)
    )
    def downloadJobFile(self, jobId, fileId, params):
        job, owner, target_folder = _reading_job(jobId)
        file = File().load(fileId, force=True, exc=False) if ObjectId.is_valid(fileId) else None
        item = Item().load(file["itemId"], force=True, exc=False) if file and file.get("itemId") else None
        folder = Folder().load(item["folderId"], force=True, exc=False) if item else None
        if target_folder:  # job sul bersaglio: tutto il suo sottoalbero
            allowed = bool(folder) and _is_ancestor(target_folder, folder)
        else:  # job di sessione: solo i file scelti dal server al lancio (kwargs)
            allowed = str((file or {}).get("_id")) in _job_file_ids(job)
        # READ ricontrollato adesso: il proprietario puo' averlo perso dopo il lancio
        if not (allowed and folder and Folder().hasAccess(folder, user=owner, level=AccessType.READ)):
            raise RestException("Not a file of this job", 403)
        if file.get("linkUrl"):
            raise RestException("Link files have no content", 400)
        return File().download(file)

    @access.token
    @autoDescribeRoute(
        Description("Lists one folder of the target of a pull job (job token).")
        .param("jobId", "Job ID", paramType="path")
        .param("folderId", "Folder inside the target; default: the target.", required=False, default="")
        .errorResponse("The job has no target folder", 400)
        .errorResponse("Invalid token, or folder outside the target", 403)
        .errorResponse("Job not active", 409)
    )
    def listJobFolder(self, jobId, folderId, params):
        _, owner, target_folder = _reading_job(jobId)
        if not target_folder:
            raise RestException("The job has no target folder", 400)
        folder = target_folder
        if folderId:
            folder = Folder().load(folderId, force=True, exc=False) if ObjectId.is_valid(folderId) else None
        if not (folder and _is_ancestor(target_folder, folder)
                and Folder().hasAccess(folder, user=owner, level=AccessType.READ)):
            raise RestException("Folder not readable by this job", 403)
        items = [i["_id"] for i in Folder().childItems(folder, fields=["_id"])]
        return {
            "folders": [{"_id": str(f["_id"]), "name": f["name"]}
                        for f in Folder().childFolders(folder, "folder", user=owner)],
            "files": [{"_id": str(f["_id"]), "name": f["name"], "link": bool(f.get("linkUrl"))}
                      for f in File().find({"itemId": {"$in": items}}, sort=[("name", 1)])],
        }

    @access.token
    @autoDescribeRoute(
        Description("A worker that is shutting down gives its job back (job token).")
        .param("jobId", "Job ID", paramType="path")
        .errorResponse("Invalid token", 403)
        .errorResponse("Job not running", 409)
    )
    def releaseJob(self, jobId, params):
        release_job(_running_pull_job(jobId))
        return {}

    @access.token
    @autoDescribeRoute(
        Description("Records the pull job results: listed items and session -> completed.")
        .param("jobId", "Job ID", paramType="path")
        .jsonParam("data", "{results: {...}, items: {itemId: {...}}}", paramType="body",
                   requireObject=True)
        .errorResponse("Invalid body or items", 400)
        .errorResponse("Invalid token", 403)
        .errorResponse("Job not active", 409)
    )
    def postResults(self, jobId, data, params):
        from girder.models.user import User

        job, folder, tool = _registered_pull_job(jobId)
        results, per_item = data.get("results"), data.get("items")
        if (
            not isinstance(results, dict)
            or not isinstance(per_item, dict)
            or not all(isinstance(v, dict) for v in per_item.values())
        ):
            raise RestException("results and items must be objects", 400)
        if _has_unsafe_keys(results) or _has_unsafe_keys(per_item):
            raise RestException("Disallowed keys in the results", 400)
        _drop_registry_host(results)
        for values in per_item.values():  # FreeSurfer e LST-AI copiano i risultati anche sugli item
            _drop_registry_host(values)
        try:
            per_item = {ObjectId(k): v for k, v in per_item.items()}
        except Exception:
            raise RestException("Invalid item id", 400)
        ids = list(per_item)
        kwargs = job.get("kwargs") or {}
        if isinstance(kwargs, str):
            kwargs = json.loads(kwargs)
        # Solo gli item fra gli input del job
        allowed = {ObjectId(i["item_id"]) for i in kwargs.get("inputs") or []}
        if not set(ids) <= allowed:
            raise RestException("Item not among the job inputs", 400)
        # Tutto o niente: un item fuori sessione blocca la richiesta prima di qualunque scrittura
        docs = list(Item().find(_session_nifti_query(folder, {"_id": {"$in": ids}})))
        if len(docs) != len(ids):
            raise RestException("Items do not belong to the session", 400)

        key = f"diadema.{tool}"
        raw_version, variant = results.get(f"{tool}_version"), kwargs.get("variant")
        pipeline = variants.pipeline_name(tool, kwargs)
        # radice e dataset derivati ricontrollati prima di scrivere stato e risultati
        _, root, root_type = _write_root(job, folder)
        variants.check_version(variants.find_path(root, root_type, ("derivatives", pipeline)), raw_version)
        stamp = {f"{key}.variant": variant} if variant else {}
        # un job senza variante (accodato prima delle varianti) toglie quella di un run precedente, come targets.py
        clear = {} if variant else {"$unset": {f"{key}.variant": ""}}
        # Prima la sessione, condizionale su job_id e stato: un cancel/rilancio concorrente
        # non viene sovrascritto e, se la sessione non e' piu' nostra, nessun item viene scritto.
        res = Folder().update(
            {
                "_id": folder["_id"],
                f"{key}.job_id": str(job["_id"]),
                f"{key}.status": {"$in": [*_ACTIVE_STATUSES, "completed"]},
            },
            {"$set": {f"{key}.results": results, f"{key}.status": "completed", **stamp}, **clear},
            multi=False,
        )
        if res.matched_count == 0:
            raise RestException("Session no longer active", 409)
        for doc in docs:
            Item().update(
                {"_id": doc["_id"]},
                {"$set": {f"{key}.results": per_item[doc["_id"]], f"{key}.status": "completed", **stamp}, **clear},
                multi=False,
            )
        _record_version(str(job["_id"]), tool, results)
        # Gli item saltati dal worker (ancora attivi) tornano senza stato
        _propagate_session_status_to_items(folder["_id"], tool, {"status": "completed"})
        try:  # permessi del proprietario ricontrollati: puo' aver perso WRITE sulla pipeline dopo il lancio
            owner = User().load(job["userId"], force=True)
            model, root, root_type = _write_root(job, folder)
            if not _can_write_derivatives(model, root, root_type, pipeline, owner):
                raise AccessException("no WRITE on the derivatives")
        except Exception as e:
            logger.warning("[diadema] derivative files not written (job=%s): %s", job["_id"], type(e).__name__)
        else:
            try:
                suite = (_manifest(job["tool"]) or {}).get("suite")
                _ensure_derivative_dataset(job, folder, tool, results,
                                           _TREE_BIDSIGNORE if kwargs.get("tree")
                                           else _BIDSIGNORE + (_SUITE_BIDSIGNORE if suite else ""))
            except Exception as e:  # i risultati sono gia' scritti: un errore qui non li annulla
                logger.warning("[diadema] dataset_description not written (job=%s): %s", job["_id"],
                               type(e).__name__)
            try:
                _write_provenance(_job_pipeline_folder(job, root, root_type, tool, owner), owner, job, raw_version,
                                  results)
            except Exception as e:  # la provenienza resta sugli item
                logger.warning("[diadema] provenance file not written (job=%s): %s", job["_id"], type(e).__name__)
        # con l'albero non caricato per intero (tree_uploaded false) i file vecchi restano;
        # results.files (tree False) arriva qui solo a upload completato
        if kwargs.get("tree") is False or (
                kwargs.get("tree") and not kwargs.get("resume") and results.get("tree_uploaded") is True):
            try:
                _prune_tree(job, folder, tool)
            except Exception as e:  # i risultati restano validi
                logger.warning("[diadema] old derivatives not removed (job=%s): %s", job["_id"], type(e).__name__)
        return {"completed": True, "items": len(docs)}

    # ── Session (BIDS ses-XX / sub-XX) endpoints ──────────────────────────────

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Runs a DIADEMA tool on a BIDS session, or on a subject without sessions")
        .modelParam(
            "folderId",
            model=Folder,
            level=AccessType.READ,  # WRITE serve sui derivati (_check_pull_root)
            destName="folder",
            paramType="path",
            description="BIDS session folder ID (ses-*), or subject folder ID (sub-*) without sessions",
        )
        .param("toolId", "Tool to run (session tool, see GET bids_hive/tools)", paramType="path")
        .param(
            "participantLabel",
            "BIDS participant label (e.g. 003). Empty = auto-detect",
            required=False,
            default="",
        )
        .param(
            "modality",
            "MRIQC modality filter (T1w, T2w, bold, dwi). Empty = all",
            required=False,
            default="",
        )
        .param("timeout", "Timeout in seconds. Empty: 1800, or the manifest default", required=False,
               dataType="integer")
        .param("directive", "recon-all directive. Empty: -all, or the manifest default", required=False)
        .param("hemi", "Hemisphere: both | lh | rh. Empty: both", required=False)
        .param("openmpThreads", "OpenMP threads. Empty: 4, or the manifest default", required=False,
               dataType="integer")
        .param("mprage", "MGH MP-RAGE protocol", required=False, dataType="boolean")
        .param("wsatlas", "Skull stripping with atlas", required=False, dataType="boolean")
        .param("deface", "Volume defacing", required=False, dataType="boolean")
        .param("noIsrunning", "Skip the already-running check. Empty: true", required=False, dataType="boolean")
        .param("extraFlags", "Not supported by the FreeSurfer worker: use 'flags'",
               required=False, default="")
        .param("keepSubjectsDir", "Keep the subject folder (FreeSurfer worker: on the worker, for "
                                  "FREESURFER_KEEP_DAYS, to run later stages)", required=False, dataType="boolean",
               default=False)
        .param("fsTimeout", "FreeSurfer timeout in seconds. Empty: 14400, or the manifest default",
               required=False, dataType="integer")
        .param(
            "derivativesRootId",
            "Deprecated: accepted only if it is the BIDS dataset folder of the session",
            required=False,
            default="",
        )
        .param("force", "Force a re-run", required=False, dataType="boolean", default=False)
        .param("variant", "Variant name (letters and digits): results go to derivatives/<tool>-<variant>/. "
                          "Empty: derivatives/<tool>/ with default parameters (if that folder is free or already holds "
                          "them), otherwise a fingerprint of the parameters",
               required=False, default="")
        .param("replace", "Overwrite the results already present in the variant", required=False,
               dataType="boolean", default=False)
        .param("dryRun", "Only tell where the results would go and what they would replace", required=False,
               dataType="boolean", default=False)
        # Override file espliciti (opzionali — se vuoti usa auto-detect dalla sessione)
        .param("t1wFileId", "T1w file ID (override auto-detect, FreeSurfer/LST-AI; comma separated list "
                            "for FreeSurfer)", required=False, default="")
        .param("t2wFileId", "T2w file ID (override auto-detect, FreeSurfer)", required=False, default="")
        .param("flairFileId", "FLAIR file ID (override auto-detect, LST-AI)", required=False, default="")
        .param("selectedFileIds", "Selected file IDs (CSV, override auto-detect, MRIQC)", required=False, default="")
        .param("selection", "Rules when several images fit one input, comma-separated and applied in order: "
               "all, highest-run, acq:<label>, modality:<suffix>",
               required=False, default="")
        .errorResponse("Unsupported tool, or several images for one input (code `ambiguous`)", 400)
        .errorResponse("The folder is not a BIDS session or a subject without sessions", 400)
        .errorResponse("Job already running for this session/tool, or results to replace", 409)
        .errorResponse("Folder not found", 404)
    )
    def runSessionTool(
        self,
        folder,
        toolId,
        participantLabel,
        modality,
        timeout,
        directive,
        hemi,
        openmpThreads,
        mprage,
        wsatlas,
        deface,
        noIsrunning,
        extraFlags,
        keepSubjectsDir,
        fsTimeout,
        derivativesRootId,
        force,
        variant,
        replace,
        dryRun,
        t1wFileId,
        t2wFileId,
        flairFileId,
        selectedFileIds,
        selection,
        params,
    ):
        _require_tool(toolId)

        run_params = dict(
            participantLabel=participantLabel,
            modality=modality,
            timeout=timeout,
            directive=directive,
            hemi=hemi,
            openmpThreads=openmpThreads,
            mprage=mprage,
            wsatlas=wsatlas,
            deface=deface,
            noIsrunning=noIsrunning,
            extraFlags=extraFlags,
            keepSubjectsDir=keepSubjectsDir,
            fsTimeout=fsTimeout,
            derivativesRootId=derivativesRootId,
            t1wFileId=t1wFileId,
            t2wFileId=t2wFileId,
            flairFileId=flairFileId,
            selectedFileIds=selectedFileIds,
            selection=selection,
            variant=variant,
        )

        # i parametri generici dei manifest non sono dichiarati nella route: arrivano in `params`
        run_params = {**params, **run_params}
        if timeout is None and toolId == "mriqc":  # per gli altri tool pull vale il default del manifest
            run_params["timeout"] = 1800

        if error := unit_error(folder):
            raise RestException(error, 400)

        current_user = self.getCurrentUser()
        _validate_run_params(current_user, toolId, run_params)
        _validate_override_files(current_user, folder, run_params)

        # kwargs PRIMA del claim: se la costruzione fallisce la sessione resta invariata
        task_kwargs = _build_session_task_kwargs(folder, toolId, run_params, current_user)
        if ambiguous := task_kwargs.pop("_ambiguous", None):
            error = AmbiguousInputs(ambiguous)
            if not dryRun:
                raise error
            return {"dryRun": True, "code": "ambiguous", "ambiguous": ambiguous, "message": error.message}
        _check_pull_root(current_user, folder, run_params,
                         variants.pipeline_name(toolId, task_kwargs), force)
        plan = _plan_run(folder, toolId, task_kwargs, derivativesRootId or None, variant)
        if dryRun:
            return {"dryRun": True, **plan}
        if plan["existing"] and not replace:
            raise RestException(variants.replace_message(plan["folder"].split("/")[1], plan["existing"]), 409,
                                extra={"code": "results_exist", "existing": plan["existing"],
                                       "variant": plan["variant"], "folder": plan["folder"]})
        if plan["legacy"] and not replace:
            raise RestException(
                f"Results from before variants already exist in {plan['legacy']['folder']}: run with a variant "
                "name, or send replace=true to run anyway.", 409,
                extra={"code": "results_exist", "existing": None, "legacy": plan["legacy"],
                       "variant": plan["variant"], "folder": plan["folder"]})

        # ── Controllo double-run: claim atomico dello stato 'queued' ──────────
        claimed, current_status = _claim_session(folder, toolId, force)
        if not claimed:
            job_id = _active_job_id(folder["_id"], toolId)
            raise RestException(
                f"A '{toolId}' job is already running on this session "
                f"(status: {current_status}, job {job_id}). Use force=true to force it.",
                409,
                extra={"job_id": job_id, "status": current_status},
            )
        # ─────────────────────────────────────────────────────────────────────

        cfg = _tool_config(toolId)
        try:
            out = self._dispatchSessionTool(
                folder, toolId, cfg, current_user, task_kwargs,
                derivatives_root_id=derivativesRootId or None,
            )
            if force:
                _mark_superseded(((folder.get("diadema") or {}).get(toolId) or {}).get("job_id"), out["job_id"])
            out.update(variant=plan["variant"], folder=plan["folder"])
            return out
        except Exception:
            # Rilascia il claim 'queued' per non bloccare i run successivi
            _release_session_claim(folder["_id"], toolId)
            raise

    def _dispatchSessionTool(self, folder, toolId, cfg, current_user, task_kwargs,
                             derivatives_root_id=None):
        """Crea e mette in coda il job pull di una sessione."""
        folder_id = str(folder["_id"])
        _, root, root_type = _derivatives_root({"diademaDerivativesRootId": derivatives_root_id}, folder)
        variants.reserve(root, root_type, toolId, task_kwargs, current_user)
        # Solo gli input passano a 'queued'; stato e job_id sulla sessione PRIMA di
        # scheduleJob, cosi' l'evento di claim trova gia' il job_id giusto.
        input_ids = [ObjectId(i["item_id"]) for i in task_kwargs["inputs"]]
        Item().update(
            {"_id": {"$in": input_ids}},
            {"$set": {f"diadema.{toolId}.status": "queued"}},
            multi=True,
        )
        # i NIfTI non input non restano con stati vecchi (es. un 'error' di una run Celery)
        Item().update(
            _session_nifti_query(folder, {"_id": {"$nin": input_ids}}),
            {"$unset": {f"diadema.{toolId}.status": ""}},
            multi=True,
        )
        sl = task_kwargs.get("session_label")
        job = Job().createJob(
            # etichette BIDS: il job lo vedono solo il proprietario e gli admin (READ sui dati)
            title=f"{cfg['title_prefix']} – sub-{task_kwargs['participant_label']}"
            + (f" / ses-{sl}" if sl else ""),
            type=cfg["job_type"],
            user=current_user,
            handler=HANDLER,
            public=False,
            kwargs=task_kwargs,
            otherFields={
                "sessionFolderId": folder_id,
                "tool": toolId,
                "diademaCaps": [toolId],
                "diademaDerivativesRootId": derivatives_root_id,
                "meta": {"session": f"#folder/{folder_id}"},
            },
        )
        Folder().update(
            {"_id": folder["_id"]},
            {"$set": {
                f"diadema.{toolId}.status": "queued",
                f"diadema.{toolId}.job_id": str(job["_id"]),
            }},
            multi=False,
        )
        Job().scheduleJob(job)
        return {
            "job_id": str(job["_id"]),
            "session_folder_id": folder_id,
            "tool": toolId,
            "status": "queued",
        }

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Returns all the DIADEMA results for a BIDS session").modelParam(
            "folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path"
        )
    )
    def getSessionResults(self, folder, params):
        return {
            "folder_id": str(folder["_id"]),
            "folder_name": folder.get("name", ""),
            "diadema": folder.get("diadema") or {},
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("BIDS participant label for a session folder").modelParam(
            "folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path"
        ).param("hint", "Explicit value (optional)", required=False, default="")
    )
    def resolveSessionParticipantLabel(self, folder, hint, params):
        from girder_client import GirderClient, HttpError

        from .bids import bids_resolve_participant_label_from_folder, bids_resolve_session_label

        token = getCurrentToken()
        gc = GirderClient(apiUrl=_internal_api_url())
        gc.token = str(token["_id"])

        folder_id = str(folder["_id"])
        label = bids_resolve_participant_label_from_folder(gc, folder_id, hint or None) or None
        try:
            session = bids_resolve_session_label(gc, folder_id)
        except HttpError:
            session = None

        return {
            "label": label,
            "subject_id": f"sub-{label}" if label else None,
            "session_label": session,
            "session_id": f"ses-{session}" if session else None,
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Lists the NIfTI files in the BIDS session with the detected modality. "
            "Used by the frontend to show the file preview and allow the override."
        ).modelParam(
            "folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path"
        )
    )
    def getSessionFiles(self, folder, params):
        from girder_client import GirderClient, HttpError

        from .bids import (
            bids_detect_modality,
            bids_list_session_files,
            bids_resolve_participant_label_from_folder,
            bids_resolve_session_label,
            get_nifti_file_from_item,
        )

        token = getCurrentToken()
        gc = GirderClient(apiUrl=_internal_api_url())
        gc.token = str(token["_id"])

        folder_id = str(folder["_id"])
        if unit_error(folder):  # non lanciabile: il client chiede solo `unit`, niente scansione delle sessioni
            return {"folder_id": folder_id, "participant_label": None, "session_label": None,
                    "unit": False, "files": []}
        items = bids_list_session_files(gc, folder_id)

        files = []
        for item in items:
            name = item.get("name", "")
            modality, datatype = bids_detect_modality(name)

            # Cerca il file NIfTI specificatamente (l'item può contenere NIfTI + JSON)
            nifti_file = get_nifti_file_from_item(gc, str(item["_id"]))
            if nifti_file is None:
                continue

            # Se il nome item non ha modality (es. item named ".nii.gz"), prova dal nome file
            if not modality:
                modality, datatype = bids_detect_modality(nifti_file.get("name", ""))

            files.append({
                "item_id": str(item["_id"]),
                "name": name or nifti_file.get("name", ""),
                "modality": modality,
                "datatype": datatype,
                "file_id": str(nifti_file["_id"]),
            })

        participant_label = bids_resolve_participant_label_from_folder(gc, folder_id) or None
        try:
            session_label = bids_resolve_session_label(gc, folder_id)
        except HttpError:
            session_label = None

        return {
            "folder_id": folder_id,
            "participant_label": participant_label,
            "session_label": session_label,
            "unit": True,
            "files": files,
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancels a running DIADEMA job on a BIDS session (WRITE on the session, or your own job)")
        .modelParam(
            "folderId", model=Folder, force=True, destName="folder", paramType="path"  # permesso nel corpo
        ).param("toolId", "Tool ID (see GET bids_hive/tools)", paramType="path")
        .param("jobId", "Cancel only if this is still the current job of the folder", required=False)
        .errorResponse("The job is not the current one", 409)
    )
    def cancelSessionJob(self, folder, toolId, jobId, params):
        user = self.getCurrentUser()
        _require_launcher(user)
        # come cancelBatch: WRITE sulla sessione, oppure il job corrente e' di chi chiede
        folder = _load_folder(folder["_id"], user) or _own_job_folder(str(folder["_id"]), toolId, user)
        if not folder:
            raise AccessException("Write access denied for the session folder.")
        _require_tool_or_state(folder, toolId)
        # si annulla l'id letto da questo documento: un rilancio successivo al load non viene toccato
        if jobId and jobId != ((folder.get("diadema") or {}).get(toolId) or {}).get("job_id"):
            raise RestException(f"Job {jobId} is not the current '{toolId}' job of this folder.", 409)

        cancelled, detail, code = _cancel_session_job(folder, toolId)
        if not cancelled:
            raise RestException(detail, code)
        return {"cancelled": True, "job_id": detail, "tool": toolId}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Resets a stuck DIADEMA tool on a BIDS session").modelParam(
            "folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path"
        ).param("toolId", "Tool ID (see GET bids_hive/tools)", paramType="path")
    )
    def resetSessionJob(self, folder, toolId, params):
        _require_launcher(self.getCurrentUser())
        _require_tool_or_state(folder, toolId)

        diadema = folder.get("diadema") or {}
        tool_data = diadema.get(toolId) or {}
        job_id = tool_data.get("job_id")

        if job_id:
            import datetime

            from bson import ObjectId

            try:
                job = Job().load(ObjectId(job_id), force=True)
                # Mai toccare un job di un'altra sessione (stato ereditato da copia)
                if job and not _is_foreign_job(job, folder) and job.get("handler") == HANDLER:
                    # Job pull: transizione vera (cancelJob), mai $set forzato
                    if job["status"] in (JobStatus.INACTIVE, JobStatus.QUEUED, JobStatus.RUNNING):
                        try:
                            Job().cancelJob(job)
                        except ValidationException:
                            pass
                elif job and not _is_foreign_job(job, folder):
                    Job().update(
                        {"_id": job["_id"]},
                        {"$set": {"status": 5, "updated": datetime.datetime.utcnow()}},
                        multi=False,
                    )
            except Exception as exc:
                logger.warning("resetSessionJob: force-cancel job %s non-fatal: %s", job_id, exc)

        Folder().update(
            {"_id": folder["_id"]},
            {"$set": {f"diadema.{toolId}.status": "cancelled"}},
            multi=False,
        )
        # Libera anche gli item (resta job_id): altrimenti restano 'running' per sempre
        Item().update(
            _session_nifti_query(folder),
            {"$unset": {f"diadema.{toolId}.status": ""}},
            multi=True,
        )
        return {"reset": True, "tool": toolId, "job_id": job_id}

    # ── Batch multi-soggetto ──────────────────────────────────────────────────

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Lists the BIDS sessions and subjects without sessions under a folder that can be run in batch "
            "(dataset root or sub-XX). Used by the launch dialog."
        )
        .modelParam(
            "folderId",
            model=Folder,
            level=AccessType.READ,
            destName="folder",
            paramType="query",
            description="Root folder ID (dataset root or sub-XX)",
        )
        .param("toolId", "Tool whose current status is reported for each target", required=True)
        .errorResponse("Unsupported tool", 400)
    )
    @memo()  # antenati comuni a tutte le sessioni letti una volta (#64)
    def listBatchTargets(self, folder, toolId, params):
        _require_tool(toolId)

        user = self.getCurrentUser()
        warnings = []
        targets = _list_batch_targets(folder, user, warnings=warnings)

        # Stato corrente per target: serve al client per disabilitare le
        # sessioni con un job già attivo invece di farle rifiutare dal claim.
        for target in targets:
            tfolder = Folder().load(target["folder_id"], force=True, exc=False) or {}
            target["status"] = (
                ((tfolder.get("diadema") or {}).get(toolId) or {}).get("status")
            )

        return {
            "root": {
                "id": str(folder["_id"]),
                "name": folder.get("name", ""),
                "is_dataset_root": _is_dataset_root(folder),
            },
            "tool": toolId,
            "max_targets": _MAX_BATCH_TARGETS,
            "targets": targets,
            "warnings": warnings,
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description(
            "Runs a DIADEMA tool on several BIDS sessions (or subjects without sessions) with a single request. "
            "Creates N independent jobs on the tool queue."
        )
        .param("toolId", "Tool to run (session tool, see GET bids_hive/tools)", paramType="path")
        .jsonParam(
            "body",
            "Payload batch: {rootFolderId, targets:[{folderId}], params:{..., variant}, "
            "force, skipCompleted, replace, dryRun}",
            requireObject=True,
            paramType="body",
        )
        .errorResponse("Unsupported tool / invalid payload / too many targets", 400)
        .errorResponse("Root folder not found", 404)
    )
    @memo()  # antenati comuni a tutte le sessioni letti una volta (#64)
    def runBatch(self, toolId, body, params):
        cfg = _require_tool(toolId)

        raw_targets = body.get("targets") or []
        if not isinstance(raw_targets, list) or not raw_targets:
            raise RestException("targets must be a non-empty list", 400)
        if len(raw_targets) > _MAX_BATCH_TARGETS:
            raise RestException(
                f"Too many targets: {len(raw_targets)} (maximum {_MAX_BATCH_TARGETS} "
                f"per request). Split the batch.",
                400,
            )

        user = self.getCurrentUser()
        run_params = body.get("params") or {}
        if not isinstance(run_params, dict):
            raise RestException("params must be an object", 400)
        if str(run_params.get("participantLabel") or "").strip():  # varrebbe per tutte le sessioni
            raise RestException("participantLabel is not allowed in a batch: each session takes the label "
                                "of its own subject folder", 400)

        # I parametri sono comuni a tutti i target: si coercono e validano una
        # volta sola, prima di mettere qualsiasi cosa in coda (nessun batch
        # parzialmente lanciato per un valore non valido).
        run_params = _coerce_run_params(run_params)
        _validate_run_params(user, toolId, run_params)
        _validate_override_file_format(run_params)

        root_folder = Folder().load(
            body.get("rootFolderId"), user=user, level=AccessType.READ, exc=True
        )

        force = bool(body.get("force"))
        skip_completed = bool(body.get("skipCompleted", True))
        replace, dry_run = body.get("replace") is True, body.get("dryRun") is True

        results, variant, parameters, exists, effective, reason = [], None, None, False, None, None
        for raw in raw_targets:
            folder_id = raw.get("folderId") if isinstance(raw, dict) else raw
            entry = {
                "folderId": str(folder_id),
                "subjectLabel": (raw or {}).get("subjectLabel") if isinstance(raw, dict) else None,
                "sessionLabel": (raw or {}).get("sessionLabel") if isinstance(raw, dict) else None,
                "path": (raw or {}).get("path") if isinstance(raw, dict) else None,
                "jobId": None,
                "dispatch": DISPATCH_SKIPPED,
                "message": None,
            }
            results.append(entry)

            # Permessi verificati per singolo target: un id fuori dal proprio
            # perimetro non deve far fallire l'intero batch, va solo saltato.
            folder = _load_folder(folder_id, user, AccessType.READ)
            if not folder:
                entry["message"] = "folder not found or insufficient permissions"
                continue

            # Etichette dal server: quelle del client sono solo un suggerimento
            # per la resa, non vanno considerate attendibili.
            name = folder.get("name") or ""
            entry["sessionLabel"] = name if _SESSION_FOLDER_NAME_RE.match(name) else None
            if _SUBJECT_FOLDER_NAME_RE.match(name):
                entry["subjectLabel"] = name

            if error := unit_error(folder):
                entry["message"] = error
                continue

            # Gli override file sono comuni al batch ma validi solo nella
            # sessione che li contiene: il target che non li rispetta si salta.
            try:
                _validate_override_files(user, folder, run_params)
            except RestException as exc:
                entry["message"] = exc.message
                continue

            # kwargs PRIMA del claim: un target senza input o con kwargs non costruibili resta intatto
            try:
                task_kwargs = _build_session_task_kwargs(folder, toolId, run_params, user)
                _check_pull_root(user, folder, run_params,
                                 variants.pipeline_name(toolId, task_kwargs), force)
                plan = _plan_run(folder, toolId, task_kwargs, run_params.get("derivativesRootId") or None,
                                 run_params.get("variant"))
            except (RestException, AccessException) as exc:  # variants.resolve: WRITE mancante sulla variante
                entry["message"] = str(exc)
                continue
            except Exception as exc:
                logger.exception(
                    "[diadema] batch %s: cannot build kwargs on folder %s", toolId, folder_id
                )
                entry["dispatch"] = DISPATCH_FAILED
                entry["message"] = str(exc)
                continue

            ambiguous = task_kwargs.pop("_ambiguous", None)
            if dry_run:  # non nel documento del batch
                sl = task_kwargs.get("session_label")
                entry["path"] = entry["path"] or "/".join(filter(None, (
                    f"sub-{task_kwargs['participant_label']}", sl and f"ses-{sl}")))
                if not ambiguous:
                    entry["selected"] = plan["selected"]
                if "destinationReason" in plan:
                    reason = entry["destinationReason"] = plan["destinationReason"]
            variant = entry["variant"] = plan["variant"]
            parameters, exists = plan["parameters"], exists or plan["variantExists"]
            effective = plan["effective"]
            if plan["legacy"]:
                entry["legacy"] = plan["legacy"]
            entry["folder"], entry["existing"] = plan["folder"], plan["existing"]
            state = (folder.get("diadema") or {}).get(toolId) or {}
            # si salta solo se questa variante ha gia' i risultati della sessione
            if skip_completed and not force and state.get("status") == "completed" and plan["existing"]:
                entry["message"] = "already completed (skipCompleted)"
                continue
            # completata prima delle varianti (parametri ignoti): senza nome e con i default vale come fatta
            if (skip_completed and not force and state.get("status") == "completed" and not state.get("variant")
                    and not run_params.get("variant")
                    and plan["variant"] == variants.default_name(
                        (_manifest(toolId) or {}).get("params") or {},
                        lambda values: _generic_param_values(toolId, values))):
                entry["code"] = "legacy_results"
                entry["message"] = (f"already completed before variants (derivatives/{toolId}); "
                                    "set a variant name or turn off skipCompleted to run it again")
                continue
            if dry_run and not force and state.get("status") in _ACTIVE_STATUSES:
                entry["activeJobId"] = state.get("job_id")
                entry["message"] = f"job already running (status: {state['status']}, job {state.get('job_id')})"
                continue
            if ambiguous:  # dopo "gia' completata": quella non chiede di scegliere niente
                entry.pop("existing", None)
                entry.update(code="ambiguous", ambiguous=ambiguous, message=AmbiguousInputs(ambiguous).message)
                continue
            if plan["existing"] and not replace:
                entry["code"] = "results_exist"
                entry["message"] = variants.replace_message(plan["folder"].split("/")[1], plan["existing"])
                continue
            if dry_run:
                entry["dispatch"] = "would_queue"
                continue

            claimed, current_status = _claim_session(folder, toolId, force)
            if not claimed:
                entry["activeJobId"] = _active_job_id(folder["_id"], toolId)
                entry["message"] = f"job already running (status: {current_status}, job {entry['activeJobId']})"
                continue

            try:
                dispatched = self._dispatchSessionTool(
                    folder, toolId, cfg, user, task_kwargs,
                    derivatives_root_id=run_params.get("derivativesRootId") or None,
                )
            except Exception as exc:
                # Un target che esplode non deve abortire i restanti: si
                # rilascia il claim e si prosegue.
                logger.exception(
                    "[diadema] batch %s: dispatch failed on folder %s", toolId, folder_id
                )
                _release_session_claim(folder["_id"], toolId)
                entry["dispatch"] = DISPATCH_FAILED
                entry["message"] = str(exc)
                continue

            if force:
                _mark_superseded(((folder.get("diadema") or {}).get(toolId) or {}).get("job_id"),
                                 dispatched["job_id"])
            entry["dispatch"] = DISPATCH_QUEUED
            entry["jobId"] = dispatched["job_id"]

        if dry_run:
            return {
                "dryRun": True, "tool": toolId, "variant": variant, "targets": results,
                "parameters": parameters, "effective": effective, "variantExists": exists,
                **({"destinationReason": reason} if reason else {}),
                "wouldQueue": sum(e["dispatch"] == "would_queue" for e in results),
                "wouldSkip": sum(e["dispatch"] == DISPATCH_SKIPPED for e in results),
                "replaces": sum(e["dispatch"] == "would_queue" and bool(e.get("existing")) for e in results),
            }

        batch = DiademaBatch().createBatch(
            creator=user,
            tool_id=toolId,
            root_folder=root_folder,
            params=run_params,
            targets=results,
        )
        batch_id = str(batch["_id"])

        # Retro-link sui Job: permette di risalire al batch dalla vista Jobs di
        # Girder e serve a cancelBatch.
        for entry in results:
            if entry["jobId"]:
                Job().update(
                    {"_id": ObjectId(entry["jobId"])},
                    {"$set": {"diademaBatchId": batch_id}},
                    multi=False,
                )

        counts = _count_by(results, "dispatch")
        out = {
            "batch_id": batch_id,
            "tool": toolId,
            "queued": counts.get(DISPATCH_QUEUED, 0),
            "skipped": counts.get(DISPATCH_SKIPPED, 0),
            "failed": counts.get(DISPATCH_FAILED, 0),
            "targets": results,
            "variant": variant,
        }
        return out

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Aggregated status of a batch: a single request instead of N polls "
            "per session."
        ).modelParam(
            "batchId",
            model=DiademaBatch,
            level=AccessType.READ,
            destName="batch",
            paramType="path",
        )
    )
    def getBatchStatus(self, batch, params):
        tool_id = batch["toolId"]
        targets = batch.get("targets") or []

        # Letture in blocco: una query per le folder e una per i job, non N+N.
        folder_ids = [ObjectId(t["folderId"]) for t in targets if ObjectId.is_valid(t.get("folderId") or "")]
        folders = {
            str(f["_id"]): f
            for f in Folder().find({"_id": {"$in": folder_ids}})
        }
        job_ids = [ObjectId(t["jobId"]) for t in targets if ObjectId.is_valid(t.get("jobId") or "")]
        jobs = {
            str(j["_id"]): j
            for j in (Job().find({"_id": {"$in": job_ids}}) if job_ids else [])
        }

        user = self.getCurrentUser()
        out_targets, hidden, hidden_active = [], 0, False
        for target in targets:
            folder = folders.get(target["folderId"])
            # READ ricontrollato a ogni richiesta: dopo una revoca niente etichette, percorso o stato
            if not folder or not Folder().hasAccess(folder, user=user, level=AccessType.READ):
                hidden += 1
                # il job di questo batch, non lo stato della cartella: un rilancio altrui non deve trasparire
                own_job = jobs.get(target.get("jobId") or "")
                hidden_active = hidden_active or (own_job or {}).get("status") in (
                    JobStatus.INACTIVE, JobStatus.QUEUED, JobStatus.RUNNING, 824)
                continue
            state = (folder.get("diadema") or {}).get(tool_id) or {}
            status = state.get("status")
            job = jobs.get(target.get("jobId") or "")
            if state.get("job_id") != target.get("jobId"):  # lo stato della cartella e' di un altro run
                if target.get("jobId"):  # job cancellato dal DB: non e' piu' attivo
                    status = _JOB_STATUS.get((job or {}).get("status"), "cancelled")
                    status = "queued" if status == "inactive" else status
                elif status in _ACTIVE_STATUSES:
                    status = None
            elif status == "completed" and (job or {}).get("status") in (JobStatus.QUEUED, JobStatus.RUNNING, 824):
                # la cartella e' chiusa all'arrivo dei risultati, il job non ancora (o rimesso in coda, #98)
                status = "queued" if job["status"] == JobStatus.QUEUED else "running"
            if not status:
                # Target mai lanciato (skipped/failed): l'esito del dispatch è
                # l'unico stato che abbia senso mostrare.
                status = target.get("dispatch")

            out_targets.append({
                "folderId": target["folderId"],
                "subjectLabel": target.get("subjectLabel"),
                "sessionLabel": target.get("sessionLabel"),
                "path": target.get("path"),
                "jobId": target.get("jobId"),
                "dispatch": target.get("dispatch"),
                "status": status,
                "message": target.get("message"),
                **({k: target[k] for k in ("code", "ambiguous") if target.get(k)}),
                "progress": (job or {}).get("progress"),
            })

        summary = _count_by(out_targets, "status")
        summary["total"] = len(out_targets)
        done = not hidden_active and not any(
            t["status"] in _ACTIVE_STATUSES
            for t in out_targets
        )
        params_out = batch.get("params") or {}
        if hidden:  # gli id dei file di override possono stare in una sessione non piu' leggibile
            params_out = {k: v for k, v in params_out.items() if not _is_override_key(k)}

        return {
            "batch_id": str(batch["_id"]),
            "tool": tool_id,
            # risolta al lancio (None: derivatives/<tool>): al client serve per riagganciare il batch
            "variant": next((t["variant"] for t in targets if "variant" in t), None),
            "root_folder_id": str(batch["rootFolderId"]),
            "root_folder_name": _batch_root_name(batch, user),
            "created": batch.get("created"),
            "params": params_out,
            "summary": summary,
            "done": done,
            "targets": out_targets,
            "notAccessible": hidden,
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancels all the still active jobs of a batch").modelParam(
            "batchId",
            model=DiademaBatch,
            level=AccessType.WRITE,
            destName="batch",
            paramType="path",
        )
    )
    def cancelBatch(self, batch, params):
        tool_id = batch["toolId"]
        user = self.getCurrentUser()
        _require_launcher(user)
        cancelled, skipped = [], []

        for target in batch.get("targets") or []:
            folder = _load_folder(target["folderId"], user) or _own_job_folder(target["folderId"], tool_id, user)
            if not folder:
                skipped.append({"folderId": target["folderId"], "reason": "insufficient permissions"})
                continue
            # solo il job lanciato dal batch: un rilancio successivo (anche di altri) non si tocca
            job_id = ((folder.get("diadema") or {}).get(tool_id) or {}).get("job_id")
            if not target.get("jobId") or job_id != target["jobId"]:
                skipped.append({"folderId": target["folderId"], "reason": "not part of this batch"})
                continue
            ok, detail, _code = _cancel_session_job(folder, tool_id)
            if ok:
                cancelled.append({"folderId": target["folderId"], "jobId": detail})
            else:
                skipped.append({"folderId": target["folderId"], "reason": detail})

        return {
            "batch_id": str(batch["_id"]),
            "cancelled": len(cancelled),
            "skipped": len(skipped),
            "details": {"cancelled": cancelled, "skipped": skipped},
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Lists the DIADEMA batches of the current user")
        .param("rootFolderId", "Filter by root folder", required=False, default="")
        .param("limit", "Maximum number of batches", required=False, dataType="integer", default=20)
    )
    def listBatches(self, rootFolderId, limit, params):
        user = self.getCurrentUser()
        query = {"creatorId": user["_id"]}
        if rootFolderId:
            try:
                query["rootFolderId"] = ObjectId(rootFolderId)
            except Exception:
                raise RestException(f"invalid rootFolderId: {rootFolderId}", 400)

        batches = DiademaBatch().find(
            query, limit=int(limit), sort=[("created", -1)]
        )
        return [
            {
                "batch_id": str(b["_id"]),
                "tool": b["toolId"],
                "root_folder_id": str(b["rootFolderId"]),
                "root_folder_name": _batch_root_name(b, user),
                "created": b.get("created"),
                "targets_count": len(b.get("targets") or []),
            }
            for b in batches
        ]

    # ── Settings endpoints ────────────────────────────────────────────────────

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("History of the tool jobs on a folder and its subfolders (dataset, subject, session): tool, "
                    "who launched it, parameters, status, version. Needs READ on the folder.")
        .modelParam("folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path")
        .param("toolId", "Only this tool", required=False, default="")
        .param("limit", "Maximum number of jobs (newest first)", required=False, dataType="integer", default=50)
    )
    def getJobHistory(self, folder, toolId, limit, params):
        ids = _readable_folder_ids(folder, self.getCurrentUser())
        query = {"$or": [{"sessionFolderId": {"$in": ids}}, {"diademaTarget.folderId": {"$in": ids}}]}
        if toolId:
            query["tool"] = toolId
        users = {}
        return [_job_entry(j, users)
                for j in Job().find(query, limit=max(1, min(limit, 500)), sort=[("created", -1)])]

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Approved tool manifests, without command: launch form and results widgets (F1.h).")
    )
    def getTools(self, params):
        from .manifest import public_outputs, public_view
        from .settings import PluginSettings

        return {t: {**public_view(m), "outputs": public_outputs(m),
                    **({"min_version": m["min_version"]} if m.get("min_version") else {}),
                    "level": "session" if m["inputs"]["mode"] in SESSION_MODES else "dataset"}
                for t, m in (Setting().get(PluginSettings.TOOL_MANIFESTS) or {}).items()}

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Returns the instance banner and the landing collection (null if not readable by the caller)")
    )
    def getInstance(self):
        from datetime import datetime, timezone

        from .settings import PluginSettings, parse_until

        value = Setting().get(PluginSettings.INSTANCE)
        banner = dict(value["banner"])
        if banner["until"] and parse_until(banner["until"]) < datetime.now(timezone.utc):
            banner["enabled"] = False
        if not banner["enabled"]:
            banner["text"] = ""  # una bozza non pubblicata non si legge da anonimo
        landing = value["landingCollection"]
        if landing:
            # collezione privata o cancellata: null, senza rivelarne l'esistenza
            doc = Collection().load(landing, force=True)
            if not doc or not Collection().hasAccess(doc, getCurrentUser(), AccessType.READ):
                landing = None
        return {"banner": banner, "landingCollection": landing}

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Returns only the display settings of the results widget")
    )
    def getWidgetSettings(self, params):
        from .settings import PluginSettings

        keys = [
            PluginSettings.WIDGET_ENABLED,
            PluginSettings.WIDGET_FIELDS_MRIQC,
            PluginSettings.WIDGET_FIELDS_FREESURFER,
            PluginSettings.PANEL_MODES,
        ]
        out = {key: Setting().get(key) for key in keys}
        # solo l'esito per l'utente corrente: la lista degli abilitati resta all'admin
        try:
            _require_launcher(self.getCurrentUser())
            out["can_launch"] = True
        except AccessException:
            out["can_launch"] = False
        return out

    @access.admin
    @autoDescribeRoute(
        Description("Returns the current DIADEMA plugin configuration")
    )
    def getSettings(self, params):
        from .settings import PluginSettings

        keys = [
            PluginSettings.WIDGET_ENABLED,
            PluginSettings.WIDGET_FIELDS_MRIQC,
            PluginSettings.WIDGET_FIELDS_FREESURFER,
            PluginSettings.PANEL_MODES,
            PluginSettings.LAUNCH_USERS,
            PluginSettings.WORKERS,
        ]
        values = {key: Setting().get(key) for key in keys}
        values[PluginSettings.WORKERS] = _public_workers(values[PluginSettings.WORKERS])
        return values

    @access.admin
    @autoDescribeRoute(
        Description(
            "Updates one or more DIADEMA plugin configuration values"
        ).jsonParam(
            "settings",
            "JSON object with {key: value} pairs",
            requireObject=True,
            paramType="body",
        )
    )
    def updateSettings(self, settings, params):
        from .settings import PluginSettings

        allowed_keys = {
            PluginSettings.WIDGET_ENABLED,
            PluginSettings.WIDGET_FIELDS_MRIQC,
            PluginSettings.WIDGET_FIELDS_FREESURFER,
            PluginSettings.PANEL_MODES,
            PluginSettings.LAUNCH_USERS,
            PluginSettings.WORKERS,
        }
        unknown = set(settings.keys()) - allowed_keys
        if unknown:
            raise RestException(
                f"Unknown keys: {sorted(unknown)}. "
                f"Valid keys: {sorted(allowed_keys)}",
                400,
            )
        updated = {}
        # tutte validate prima di scriverne una: un errore non lascia un salvataggio a metà
        for key, value in settings.items():
            Setting().validate({"key": key, "value": value})
        # solo i secret generati dal server ora (worker nuovo o `regenerate`) tornano in chiaro, una volta
        saved = {w["name"]: w["secret"] for w in Setting().get(PluginSettings.WORKERS) or []}
        supplied = {w["secret"] for w in settings.get(PluginSettings.WORKERS) or []
                    if isinstance(w.get("secret"), str) and not w.get("regenerate")}
        for key, value in settings.items():
            Setting().set(key, value)
            updated[key] = Setting().get(key)  # valore dopo il validatore (es. duplicati rimossi)
            logger.info("[bids_hive] Settings updated: %s", key)  # niente valori: workers contiene i secret
        if PluginSettings.WORKERS in updated:
            reveal = {w["name"] for w in updated[PluginSettings.WORKERS]
                      if w["secret"] != saved.get(w["name"]) and w["secret"] not in supplied}
            updated[PluginSettings.WORKERS] = _public_workers(updated[PluginSettings.WORKERS], reveal)
        return {"updated": updated}
