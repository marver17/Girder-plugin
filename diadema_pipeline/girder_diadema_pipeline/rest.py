"""
REST API per DIADEMA Pipeline: lancio, cancellazione, reset e risultati dei tool
(MRIQC, FreeSurfer, LST-AI) a livello di item, di sessione BIDS e di batch.
"""

import logging
import os
import re
import shlex

from bson import ObjectId
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, filtermodel, getApiUrl, getCurrentToken
from girder.constants import AccessType, TokenScope
from girder.exceptions import AccessException, RestException, ValidationException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.token import Token
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from .models.batch import (
    DISPATCH_FAILED,
    DISPATCH_QUEUED,
    DISPATCH_SKIPPED,
    DiademaBatch,
)

logger = logging.getLogger(__name__)

# Margine fra soft_time_limit (timeout applicativo del tool) e time_limit (kill
# duro Celery): dà al task il tempo di gestire SoftTimeLimitExceeded, fare
# cleanup e marcare lo stato 'error' prima dell'uccisione forzata del processo.
_CELERY_TIMEOUT_MARGIN_S = 300

# Tool supportati → coda Celery + task name (da aggiungere man mano)
_TOOL_CONFIG = {
    "mriqc": {
        "queue": "diadema_mriqc",
        "job_type": "diadema_mriqc",
        "title_prefix": "DIADEMA MRI QC",
        "result_field": "diadema_mriqc",
    },
    "freesurfer": {
        "queue": "freesurfer",
        "job_type": "diadema_freesurfer",
        "title_prefix": "DIADEMA FreeSurfer",
        "result_field": "diadema_freesurfer",
    },
    "lstai": {
        "queue": "lstai",
        "job_type": "diadema_lstai",
        "title_prefix": "DIADEMA LST-AI",
        "result_field": "diadema_lstai",
    },
}


# ── Validazione input (protezione da injection / path traversal) ─────────────

_ACTIVE_STATUSES = ("running", "queued", "processing", "uploading")
_PARTICIPANT_LABEL_RE = re.compile(r"^[a-zA-Z0-9]{1,64}$")
# Flag (-x/--x) o valore semplice (es. "-openmp 4"); niente path o shell-metachar
_EXTRA_FLAG_RE = re.compile(r"^-{0,2}[A-Za-z0-9_=\-\.]+$")
_ALLOWED_DIRECTIVES = (
    "-all", "-autorecon1", "-autorecon2", "-autorecon3",
    "-autorecon2-cp", "-autorecon2-wm",
)
_ALLOWED_HEMI = ("both", "lh", "rh")
_ALLOWED_MODALITIES = ("T1w", "T2w", "bold", "dwi")
_ALLOWED_INPUT_TYPES = ("T1+FLAIR", "T1 only")
_ALLOWED_DIR_ROOT = os.environ.get("DIADEMA_DATA_ROOT", "/data/diadema")


def _validate_choice(value, allowed, name):
    if value and value not in allowed:
        raise RestException(
            f"Valore non valido per {name}: '{value}'. Ammessi: {list(allowed)}", 400
        )


def _validate_participant_label(label):
    if label and not _PARTICIPANT_LABEL_RE.match(label):
        raise RestException(
            "participantLabel non valido: ammessi solo caratteri alfanumerici "
            "(BIDS, max 64)", 400
        )


def _validate_output_dir(path_str, name):
    """Le directory esplicite devono essere assolute e sotto la radice dati."""
    if not path_str:
        return
    if ".." in path_str.split(os.sep) or not os.path.isabs(path_str):
        raise RestException(f"{name} deve essere un path assoluto senza '..'", 400)
    resolved = os.path.realpath(path_str)
    if not (resolved == _ALLOWED_DIR_ROOT
            or resolved.startswith(_ALLOWED_DIR_ROOT + os.sep)):
        raise RestException(
            f"{name} deve trovarsi sotto {_ALLOWED_DIR_ROOT}", 400
        )


def _validate_threshold(threshold):
    if threshold is not None and not (0.0 <= threshold <= 1.0):
        raise RestException(
            f"threshold deve essere in [0.0, 1.0], ricevuto: {threshold}", 400
        )


def _validate_extra_flags(extra_flags, user):
    """Flag extra recon-all: solo admin, formato whitelistato per token."""
    if not (extra_flags or "").strip():
        return
    if not user.get("admin"):
        raise RestException("extraFlags è riservato agli amministratori", 403)
    try:
        tokens = shlex.split(extra_flags)
    except ValueError as exc:
        raise RestException(f"extraFlags non parsabile: {exc}", 400)
    for tok in tokens:
        if not _EXTRA_FLAG_RE.match(tok):
            raise RestException(
                f"extraFlags contiene un token non ammesso: '{tok}'", 400
            )


def _tool_soft_time_limit(tool_id, task_kwargs):
    """Ricava il soft time limit Celery (secondi) dal timeout applicativo del tool.

    I task usano un proprio loop di polling per il timeout (meccanismo primario,
    indipendente dal pool); questo è un backstop Celery nel caso il processo si
    blocchi in modo che il poll non intercetti, o prima ancora che la subprocess
    parta. NB: i time limit Celery sono effettivi solo con pool prefork; con
    --pool=solo (config attuale dei worker) non vengono applicati, ma impostarli
    è corretto-per-costruzione e diventa attivo se si passa a prefork.
    Restituisce None se non determinabile (nessun limite imposto).
    """
    # Tutti i task espongono il timeout come kwarg "timeout"
    # (freesurfer riceve fsTimeout già mappato su "timeout").
    raw = task_kwargs.get("timeout")
    if tool_id == "lstai" and not raw:
        raw = 3600  # default del task LST-AI (non passa timeout esplicito)
    try:
        val = int(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def _worker_callback_url() -> str:
    url = os.environ.get("GIRDER_WORKER_CALLBACK_URL") or getApiUrl()
    if "localhost" in url or "127.0.0.1" in url:
        url = url.replace("127.0.0.1", "girder").replace("localhost", "girder")
    return url


# ── Propagazione bidirezionale stato item ↔ sessione BIDS ────────────────────
# item.diadema.<tool> e folder.diadema.<tool> sono documenti Mongo indipendenti:
# senza questo collegamento, avviare un tool su un item non si riflette mai sul
# pannello sessione (e viceversa), lasciando i due punti di vista disallineati.

_SESSION_FOLDER_NAME_RE = re.compile(r"^ses[-_][a-zA-Z0-9]+$", re.IGNORECASE)
_SUBJECT_FOLDER_NAME_RE = re.compile(r"^sub[-_][a-zA-Z0-9]+$", re.IGNORECASE)
# Stati terminali gestiti puntualmente dai task (risultati per-item specifici,
# es. metriche MRIQC per modalità): un fan-out generico li sovrascriverebbe
# con un risultato di sessione privo di dettaglio, quindi non li propaghiamo qui.
_NON_FANOUT_STATUSES = ("completed",)


def _find_ancestor_session_folder(start_folder_id, max_levels=8):
    """Risale da una cartella fino all'antenato 'ses-XX' più vicino, o None."""
    fid = start_folder_id
    for _ in range(max_levels):
        if not fid:
            return None
        folder = Folder().load(fid, force=True, exc=False)
        if not folder:
            return None
        if _SESSION_FOLDER_NAME_RE.match(folder.get("name") or ""):
            return folder
        if folder.get("parentCollection", "folder") != "folder":
            return None
        fid = folder.get("parentId")
    return None


def _is_nifti_item(item):
    name = (item.get("name") or "").lower()
    if name.endswith(".nii.gz") or name.endswith(".nii"):
        return True
    files = list(Item().childFiles(item, limit=5))
    return any((f.get("name") or "").lower().endswith((".nii.gz", ".nii")) for f in files)


def _list_session_nifti_items(session_folder):
    """Elenca ricorsivamente gli item NIfTI dentro una cartella sessione BIDS."""
    items = []

    def _collect(folder):
        for item in Item().find({"folderId": folder["_id"]}):
            if _is_nifti_item(item):
                items.append(item)
        for sub in Folder().find({"parentId": folder["_id"], "parentCollection": "folder"}):
            _collect(sub)

    _collect(session_folder)
    return items


def _propagate_item_status_to_session(item, tool_id, data):
    """Dopo un aggiornamento diadema a livello item, aggiorna l'aggregato sessione."""
    if "status" not in data:
        return
    session_folder = _find_ancestor_session_folder(item.get("folderId"))
    if not session_folder:
        return
    session_items = _list_session_nifti_items(session_folder)
    if not session_items:
        return

    item_id_str = str(item["_id"])
    statuses = []
    for sitem in session_items:
        if str(sitem["_id"]) == item_id_str:
            statuses.append(data["status"])
        else:
            statuses.append(((sitem.get("diadema") or {}).get(tool_id) or {}).get("status"))

    if any(s == "error" for s in statuses):
        agg_status = "error"
    elif any(s in _ACTIVE_STATUSES for s in statuses):
        agg_status = next(s for s in statuses if s in _ACTIVE_STATUSES)
    elif statuses and all(s == "completed" for s in statuses):
        agg_status = "completed"
    else:
        # Stato non abbastanza significativo da propagare (es. misto/assente)
        return

    Folder().update(
        {"_id": session_folder["_id"]},
        {
            "$set": {
                f"diadema.{tool_id}.status": agg_status,
                f"diadema.{tool_id}.items.{item_id_str}.status": data["status"],
            }
        },
        multi=False,
    )


def _propagate_session_status_to_items(folder_id, tool_id, data):
    """Dopo un aggiornamento diadema a livello sessione, propaga lo stato non
    terminale agli item NIfTI figli (il completamento resta gestito dai task,
    che scrivono risultati per-item più precisi)."""
    status = data.get("status")
    if not status or status in _NON_FANOUT_STATUSES:
        return
    folder = Folder().load(folder_id, force=True, exc=False)
    if not folder:
        return
    for sitem in _list_session_nifti_items(folder):
        Item().update(
            {"_id": sitem["_id"]},
            {"$set": {f"diadema.{tool_id}.status": status}},
            multi=False,
        )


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
# indipendenti (N Girder Job + N task Celery). Non esiste un "task batch" lato
# worker; il documento batch registra solo *cosa* è stato lanciato, mentre
# l'unica fonte di verità sull'avanzamento resta folder.diadema.<tool>.status,
# esattamente come per una run singola.

# Tetto per singola richiesta: impedisce che un click riempia la coda con
# migliaia di messaggi (i pod KEDA vengono creati uno per messaggio).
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


def _list_batch_targets(root_folder, user, max_depth=_BATCH_MAX_DEPTH):
    """Elenca le sessioni BIDS analizzabili sotto una cartella.

    Scende ricorsivamente da `root_folder` (dataset root o sub-XX) cercando le
    cartelle 'ses-XX'. Una sessione è un target valido solo se contiene almeno
    un item NIfTI: il nome da solo non basta, una ses-XX vuota non ha nulla su
    cui far girare una pipeline (stessa regola di _folderHasNiftiItems lato
    client). Vengono considerate solo le cartelle su cui l'utente ha permesso
    di scrittura, perché è quello che il lancio richiederà poi davvero.

    Ritorna una lista di dict ordinata per (subject_label, session_label).
    """
    targets = []

    def _descend(folder, depth, trail):
        name = folder.get("name") or ""
        subject = trail.get("subject")
        if _SUBJECT_FOLDER_NAME_RE.match(name):
            subject = name

        if _SESSION_FOLDER_NAME_RE.match(name):
            # Sessione: non si scende oltre, gli item interni sono il payload.
            if Folder().hasAccess(folder, user, AccessType.WRITE):
                nifti_count = len(_list_session_nifti_items(folder))
                if nifti_count:
                    targets.append({
                        "folder_id": str(folder["_id"]),
                        "subject_label": subject,
                        "session_label": name,
                        "path": "/".join(filter(None, [subject, name])),
                        "nifti_count": nifti_count,
                    })
            return

        if depth <= 0:
            return
        for sub in Folder().find(
            {"parentId": folder["_id"], "parentCollection": "folder"}
        ):
            _descend(sub, depth - 1, {"subject": subject})

    _descend(root_folder, max_depth, {"subject": None})
    targets.sort(key=lambda t: (t["subject_label"] or "", t["session_label"] or ""))
    return targets


def _is_dataset_root(folder):
    """True se la cartella contiene dataset_description.json (radice BIDS)."""
    return (
        Item().findOne({"folderId": folder["_id"], "name": "dataset_description.json"})
        is not None
    )


# Tipi dei parametri di run. Nella route di sessione la coercizione la fa
# autoDescribeRoute (dataType=...); il batch riceve invece un JSON grezzo, dove
# i valori provenienti dagli <input> sono stringhe. Senza questa tabella
# _validate_threshold confronterebbe un float con una stringa.
_RUN_PARAM_TYPES = {
    "timeout": int,
    "fsTimeout": int,
    "openmpThreads": int,
    "threshold": float,
    "keepWorkDir": bool,
    "mprage": bool,
    "wsatlas": bool,
    "deface": bool,
    "noIsrunning": bool,
    "keepSubjectsDir": bool,
    "useGpu": bool,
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
                f"Valore non valido per {name}: {value!r} "
                f"(atteso {caster.__name__})", 400
            )
    return out


def _validate_run_params(user, p):
    """Valida i parametri di run comuni a sessione singola e batch.

    `p` è il dict dei parametri grezzi; solleva RestException(400/403).
    """
    _validate_participant_label(p.get("participantLabel"))
    _validate_choice(p.get("modality"), _ALLOWED_MODALITIES, "modality")
    _validate_choice(p.get("directive"), _ALLOWED_DIRECTIVES, "directive")
    _validate_choice(p.get("hemi"), _ALLOWED_HEMI, "hemi")
    _validate_output_dir(p.get("outputBaseDir"), "outputBaseDir")
    _validate_output_dir(p.get("subjectsDir"), "subjectsDir")
    _validate_extra_flags(p.get("extraFlags"), user)
    _validate_threshold(p.get("threshold"))


def _build_session_task_kwargs(folder_id, tool_id, p):
    """Costruisce (celery_task, task_kwargs) per una run di sessione.

    Estratto da runSessionTool per essere riusato identico dal batch: i default
    dei PluginSettings vanno applicati in un solo posto, altrimenti batch e run
    singola divergono silenziosamente sulle directory di output.
    """
    from .settings import PluginSettings

    if tool_id == "mriqc":
        from .tasks import run_mriqc_task as celery_task

        # selectedFileIds: CSV di file ID → override auto-detect (es. "id1,id2")
        selected_ids = [
            f.strip() for f in (p.get("selectedFileIds") or "").split(",") if f.strip()
        ]
        task_kwargs = dict(
            session_folder_id=folder_id,
            participant_label=p.get("participantLabel") or "",
            modality_filter=p.get("modality") or "",
            selected_file_ids=selected_ids or None,
            timeout=p.get("timeout"),
            output_base_dir=(
                p.get("outputBaseDir")
                or Setting().get(PluginSettings.MRIQC_OUTPUT_DIR)
                or None
            ),
            keep_work_dir=p.get("keepWorkDir"),
            derivatives_root_id=p.get("derivativesRootId") or None,
        )
    elif tool_id == "freesurfer":
        from .tasks import run_freesurfer_task as celery_task

        task_kwargs = dict(
            session_folder_id=folder_id,
            participant_label=p.get("participantLabel") or "",
            override_t1w_file_id=p.get("t1wFileId") or None,
            override_t2w_file_id=p.get("t2wFileId") or None,
            directive=p.get("directive"),
            hemi=p.get("hemi"),
            openmp_threads=p.get("openmpThreads"),
            mprage=p.get("mprage"),
            wsatlas=p.get("wsatlas"),
            deface=p.get("deface"),
            no_isrunning=p.get("noIsrunning"),
            extra_flags=p.get("extraFlags"),
            subjects_dir=(
                p.get("subjectsDir")
                or Setting().get(PluginSettings.SUBJECTS_DIR)
                or None
            ),
            keep_subjects_dir=p.get("keepSubjectsDir"),
            timeout=p.get("fsTimeout"),
            derivatives_root_id=p.get("derivativesRootId") or None,
        )
    else:  # lstai
        from .tasks import run_lstai_task as celery_task

        task_kwargs = dict(
            session_folder_id=folder_id,
            participant_label=p.get("participantLabel") or "",
            override_t1w_file_id=p.get("t1wFileId") or None,
            override_flair_file_id=p.get("flairFileId") or None,
            threshold=p.get("threshold"),
            use_gpu=p.get("useGpu"),
            output_base_dir=Setting().get(PluginSettings.LSTAI_OUTPUT_DIR) or None,
        )

    return celery_task, task_kwargs


def _claim_session(folder, tool_id, force):
    """Claim atomico dello stato 'queued' su una sessione (anti double-run).

    Ritorna (True, None) se il claim è riuscito, (False, stato_corrente) se un
    job era già attivo. A differenza della run singola non solleva 409: il
    chiamante decide se è un errore (run singola) o uno skip (batch).
    """
    if force:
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


def _load_writable_folder(folder_id, user):
    """Carica la cartella con WRITE; None se assente, id malformato o senza permessi (exc=False non copre AccessException)."""
    try:
        return Folder().load(folder_id, user=user, level=AccessType.WRITE, exc=False)
    except (AccessException, ValidationException):
        return None


def _cancel_session_job(folder, tool_id):
    """Porta a 'cancelling' il job attivo di un tool su una sessione.

    Condiviso fra cancel singolo e cancel batch: la logica di cancellazione va
    tenuta in un posto solo, come per la propagazione di stato.
    Ritorna (True, job_id, None) oppure (False, motivo, http_status).
    """
    from bson import ObjectId

    tool_data = (folder.get("diadema") or {}).get(tool_id) or {}
    status = tool_data.get("status")
    job_id = tool_data.get("job_id")

    if status not in _ACTIVE_STATUSES:
        return False, f"Nessun job attivo per '{tool_id}' (stato: {status})", 400
    if not job_id:
        return False, f"job_id non trovato per '{tool_id}'", 400

    job = Job().load(ObjectId(job_id), force=True)
    if not job:
        return False, f"Job {job_id} non trovato", 404

    # Update diretto: 824 (CANCELING) non è una transizione valida da ogni stato
    # e girder_jobs rifiuterebbe l'updateJob.
    Job().update({"_id": job["_id"]}, {"$set": {"status": 824}}, multi=False)
    Folder().update(
        {"_id": folder["_id"]},
        {"$set": {f"diadema.{tool_id}.status": "cancelling"}},
        multi=False,
    )
    return True, job_id, None


class DiademaResource(Resource):
    def __init__(self):
        super().__init__()
        self.resourceName = "diadema_pipeline"

        self.route("POST", (":id", "run", ":toolId"), self.runTool)
        self.route("POST", (":id", "cancel", ":toolId"), self.cancelJob)
        self.route("POST", (":id", "reset", ":toolId"), self.resetJob)
        self.route("POST", ("job", ":jobId", "force_cancelled"), self.forceJobCancelled)
        self.route("PUT", (":id", "processing", ":toolId"), self.updateProcessing)
        self.route("GET", (":id", "results"), self.getResults)
        self.route("GET", (":id", "derivatives_root"), self.resolveDerivativesRoot)
        self.route("GET", (":id", "participant_label"), self.resolveParticipantLabel)
        self.route("DELETE", (":id", "results", ":toolId"), self.deleteResults)
        self.route("POST", ("cleanup_stuck_jobs",), self.cleanupStuckJobs)
        self.route("GET", ("settings",), self.getSettings)
        self.route("PUT", ("settings",), self.updateSettings)
        # Session-level endpoints (BIDS ses-XX / sub-XX folder)
        self.route("POST", ("session", ":folderId", "run", ":toolId"), self.runSessionTool)
        self.route("POST", ("session", ":folderId", "cancel", ":toolId"), self.cancelSessionJob)
        self.route("POST", ("session", ":folderId", "reset", ":toolId"), self.resetSessionJob)
        self.route("PUT", ("session", ":folderId", "processing", ":toolId"), self.updateSessionProcessing)
        self.route("GET", ("session", ":folderId", "results"), self.getSessionResults)
        self.route("GET", ("session", ":folderId", "participant_label"), self.resolveSessionParticipantLabel)
        self.route("GET", ("session", ":folderId", "files"), self.getSessionFiles)
        # Batch multi-soggetto (dataset root / sub-XX)
        self.route("GET", ("batch", "targets"), self.listBatchTargets)
        self.route("POST", ("batch", "run", ":toolId"), self.runBatch)
        self.route("GET", ("batch", ":batchId", "status"), self.getBatchStatus)
        self.route("POST", ("batch", ":batchId", "cancel"), self.cancelBatch)
        self.route("GET", ("batch",), self.listBatches)

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Avvia un tool DIADEMA su un item NIfTI")
        .modelParam(
            "id",
            model=Item,
            level=AccessType.WRITE,
            destName="item",
            description="ID dell'item Girder",
        )
        .param(
            "toolId", "Tool da eseguire: mriqc | freesurfer | lstai", paramType="path"
        )
        .param("fileId", "ID file specifico (opzionale)", required=False)
        # Parametri comuni
        .param(
            "participantLabel",
            "BIDS participant label (es. 003). Vuoto = rilevazione automatica da nome file/cartella",
            required=False,
            default="",
        )
        # Parametri MRIQC
        .param(
            "modality",
            "Modalità MRI (T1w, T2w, bold, dwi)",
            required=False,
            default="T1w",
        )
        .param(
            "timeout",
            "Timeout in secondi",
            required=False,
            dataType="integer",
            default=1800,
        )
        .param(
            "outputBaseDir",
            "Directory output persistente per MRIQC "
            "(default: $DIADEMA_MRIQC_OUTPUT_DIR o /data/diadema/mriqc)",
            required=False,
            default="",
        )
        .param(
            "keepWorkDir",
            "Conserva la work dir MRIQC dopo l'esecuzione",
            required=False,
            dataType="boolean",
            default=False,
        )
        # Parametri FreeSurfer
        .param(
            "directive",
            "Direttiva recon-all: -all | -autorecon1 | -autorecon2 | "
            "-autorecon3 | -autorecon2-cp | -autorecon2-wm",
            required=False,
            default="-all",
        )
        .param("hemi", "Emisfero: both | lh | rh", required=False, default="both")
        .param(
            "openmpThreads",
            "Thread OpenMP per recon-all (1-16)",
            required=False,
            dataType="integer",
            default=4,
        )
        .param(
            "mprage",
            "Usa protocollo MGH MP-RAGE (-mprage)",
            required=False,
            dataType="boolean",
            default=False,
        )
        .param(
            "wsatlas",
            "Skull stripping con atlas (-wsatlas)",
            required=False,
            dataType="boolean",
            default=False,
        )
        .param(
            "deface",
            "Defacing del volume (-deface)",
            required=False,
            dataType="boolean",
            default=False,
        )
        .param(
            "noIsrunning",
            "Salta check 'already running' (raccomandato in container)",
            required=False,
            dataType="boolean",
            default=True,
        )
        .param(
            "extraFlags",
            "Flag extra verbatim per recon-all",
            required=False,
            default="",
        )
        .param(
            "subjectsDir",
            "Directory SUBJECTS_DIR FreeSurfer "
            "(default: $DIADEMA_SUBJECTS_DIR o /data/diadema/subjects)",
            required=False,
            default="",
        )
        .param(
            "keepSubjectsDir",
            "Conserva la cartella soggetto dopo l'esecuzione",
            required=False,
            dataType="boolean",
            default=True,
        )
        .param(
            "fsTimeout",
            "Timeout FreeSurfer in secondi (default 14400 = 4h)",
            required=False,
            dataType="integer",
            default=14400,
        )
        # Parametri LST-AI
        .param(
            "inputType",
            "Tipo input (T1+FLAIR, T1 only)",
            required=False,
            default="T1+FLAIR",
        )
        .param(
            "flairFileId",
            "ID file FLAIR (necessario se inputType=T1+FLAIR)",
            required=False,
        )
        .param(
            "threshold",
            "Soglia lesioni (0.0-1.0)",
            required=False,
            dataType="float",
            default=0.5,
        )
        .param("useGpu", "Usa GPU", required=False, dataType="boolean", default=True)
        .param(
            "derivativesRootId",
            "ID folder Girder da usare come radice del dataset BIDS per i derivatives "
            "(lascia vuoto per stima automatica: risale la gerarchia cercando dataset_description.json)",
            required=False,
            default="",
        )
        .param(
            "force",
            "Forza riesecuzione anche se il tool è già in corso o completato",
            required=False,
            dataType="boolean",
            default=False,
        )
        .errorResponse("Tool non supportato", 400)
        .errorResponse("Job già in corso per questo item/tool", 409)
        .errorResponse("Item non trovato", 404)
    )
    def runTool(
        self,
        item,
        toolId,
        fileId,
        participantLabel,
        modality,
        timeout,
        outputBaseDir,
        keepWorkDir,
        directive,
        hemi,
        openmpThreads,
        mprage,
        wsatlas,
        deface,
        noIsrunning,
        extraFlags,
        subjectsDir,
        keepSubjectsDir,
        fsTimeout,
        inputType,
        flairFileId,
        threshold,
        useGpu,
        derivativesRootId,
        force,
        params,
    ):
        if toolId not in _TOOL_CONFIG:
            raise RestException(
                f"Tool non supportato: '{toolId}'. Valori ammessi: {list(_TOOL_CONFIG)}",
                400,
            )

        # ── Validazione input utente ──────────────────────────────────────────
        _validate_participant_label(participantLabel)
        _validate_choice(modality, _ALLOWED_MODALITIES, "modality")
        _validate_choice(directive, _ALLOWED_DIRECTIVES, "directive")
        _validate_choice(hemi, _ALLOWED_HEMI, "hemi")
        _validate_choice(inputType, _ALLOWED_INPUT_TYPES, "inputType")
        _validate_output_dir(outputBaseDir, "outputBaseDir")
        _validate_output_dir(subjectsDir, "subjectsDir")
        _validate_extra_flags(extraFlags, self.getCurrentUser())
        _validate_threshold(threshold)
        # ─────────────────────────────────────────────────────────────────────

        # ── Controllo double-run: claim atomico dello stato 'queued' ──────────
        # Un update condizionale evita la race check-then-set fra richieste
        # concorrenti: solo una transizione a 'queued' può riuscire.
        if force:
            Item().update(
                {"_id": item["_id"]},
                {"$set": {f"diadema.{toolId}.status": "queued"}},
                multi=False,
            )
        else:
            res = Item().update(
                {
                    "_id": item["_id"],
                    f"diadema.{toolId}.status": {"$nin": list(_ACTIVE_STATUSES)},
                },
                {"$set": {f"diadema.{toolId}.status": "queued"}},
                multi=False,
            )
            if res.matched_count == 0:
                current_status = (
                    (Item().load(item["_id"], force=True).get("diadema") or {})
                    .get(toolId, {})
                    .get("status")
                )
                raise RestException(
                    f"Un job '{toolId}' è già in corso su questo item "
                    f"(stato: {current_status}). Usa force=true per forzare.",
                    409,
                )
        # ─────────────────────────────────────────────────────────────────────

        # ── Lettura configurazione dal DB (Settings admin) ────────────────────
        from .settings import PluginSettings

        _settings_mriqc_dir = Setting().get(PluginSettings.MRIQC_OUTPUT_DIR) or None
        _settings_subjects_dir = Setting().get(PluginSettings.SUBJECTS_DIR) or None
        _settings_lstai_dir = Setting().get(PluginSettings.LSTAI_OUTPUT_DIR) or None
        # ─────────────────────────────────────────────────────────────────────

        cfg = _TOOL_CONFIG[toolId]

        # Importa il task corretto in modo lazy
        if toolId == "mriqc":
            from .tasks import run_mriqc_task as celery_task

            task_kwargs = dict(
                participant_label=participantLabel,
                modality=modality,
                timeout=timeout,
                # Priorità: kwarg esplicito → settings admin → env var → default
                output_base_dir=outputBaseDir or _settings_mriqc_dir or None,
                keep_work_dir=keepWorkDir,
                derivatives_root_id=derivativesRootId or None,
            )
        elif toolId == "freesurfer":
            from .tasks import run_freesurfer_task as celery_task

            task_kwargs = dict(
                participant_label=participantLabel,
                directive=directive,
                hemi=hemi,
                openmp_threads=openmpThreads,
                mprage=mprage,
                wsatlas=wsatlas,
                deface=deface,
                no_isrunning=noIsrunning,
                extra_flags=extraFlags,
                # Priorità: kwarg esplicito → settings admin → env var → default
                subjects_dir=subjectsDir or _settings_subjects_dir or None,
                keep_subjects_dir=keepSubjectsDir,
                timeout=fsTimeout,
                derivatives_root_id=derivativesRootId or None,
            )
        else:  # lstai
            from .tasks import run_lstai_task as celery_task

            task_kwargs = dict(
                participant_label=participantLabel,
                input_type=inputType,
                flair_file_id=flairFileId,
                threshold=threshold,
                use_gpu=useGpu,
                output_base_dir=_settings_lstai_dir or None,
            )

        # Da qui in poi lo stato 'queued' è già stato rivendicato: in caso di
        # errore prima del dispatch va rilasciato, altrimenti l'item resta
        # bloccato e i run successivi ricevono 409.
        # Timeout applicativo del tool → backstop Celery (soft/hard time limit).
        soft_limit = _tool_soft_time_limit(toolId, task_kwargs)

        try:
            file_doc, celery_job, job_id = self._dispatchTool(
                item, toolId, cfg, fileId, celery_task, task_kwargs,
                soft_time_limit=soft_limit,
            )
        except Exception:
            Item().update(
                {"_id": item["_id"]},
                {"$set": {f"diadema.{toolId}.status": "error"}},
                multi=False,
            )
            raise

        return {
            "job_id": job_id,
            "celery_task_id": celery_job.id,
            "item_id": str(item["_id"]),
            "tool": toolId,
            "status": "queued",
        }

    def _dispatchTool(self, item, toolId, cfg, fileId, celery_task, task_kwargs,
                      soft_time_limit=None):
        """Risolve il file, crea Job/token e invia il task Celery."""
        # Trova il file
        if fileId:
            file_doc = File().load(
                fileId, user=self.getCurrentUser(), level=AccessType.READ
            )
            if file_doc is None:
                raise RestException(f"File {fileId} non trovato", 404)
        else:
            files = list(Item().childFiles(item, limit=1))
            if not files:
                raise RestException("L'item non contiene file", 400)
            file_doc = files[0]

        current_user = self.getCurrentUser()
        job = Job().createJob(
            title=f"{cfg['title_prefix']} – {item['name']}",
            type=cfg["job_type"],
            user=current_user,
            public=False,
            otherFields={
                "itemId": str(item["_id"]),
                "fileId": str(file_doc["_id"]),
                "tool": toolId,
            },
        )
        job_id = str(job["_id"])
        job_token = Job().createJobToken(job)
        job_token_id = str(job_token["_id"])

        job_info_spec = {
            "method": "PUT",
            "url": f"{_worker_callback_url()}/job/{job_id}",
            "reference": job_id,
            "headers": {"Girder-Token": job_token_id},
            "logPrint": True,
        }

        token = Token().createToken(
            user=current_user,
            days=1,
            scope=[TokenScope.DATA_READ, TokenScope.DATA_WRITE, f"jobs.job_{job_id}"],
        )

        Job().updateJob(job, status=JobStatus.QUEUED)

        # Scrivi subito lo stato 'queued' in item.diadema così:
        # - il check double-run funziona anche prima che il worker parta
        # - dopo un refresh la pagina vede lo stato e riprende il polling
        Item().update(
            {"_id": item["_id"]},
            {
                "$set": {
                    f"diadema.{toolId}.status": "queued",
                    f"diadema.{toolId}.job_id": job_id,
                }
            },
            multi=False,
        )

        apply_kwargs = dict(
            kwargs=dict(
                item_id=str(item["_id"]),
                file_id=str(file_doc["_id"]),
                file_name=file_doc["name"],
                job_id=job_id,
                job_token_id=job_token_id,
                **task_kwargs,
            ),
            headers={
                "girder_client_token": str(token["_id"]),
                "girder_api_url": _worker_callback_url(),
                "jobInfoSpec": job_info_spec,
            },
            queue=cfg["queue"],
        )
        if soft_time_limit:
            apply_kwargs["soft_time_limit"] = soft_time_limit
            apply_kwargs["time_limit"] = soft_time_limit + _CELERY_TIMEOUT_MARGIN_S

        celery_job = celery_task.apply_async(**apply_kwargs)

        Job().updateJob(job, otherFields={"celeryTaskId": celery_job.id})

        return file_doc, celery_job, job_id

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Anteprima del participant label BIDS che verrebbe rilevato automaticamente per questo item."
        )
        .modelParam("id", model=Item, level=AccessType.READ, destName="item")
        .param(
            "hint",
            "Valore esplicito (come da form). Vuoto = auto-detect puro.",
            required=False,
            default="",
        )
    )
    def resolveParticipantLabel(self, item, hint, params):
        from girder_client import GirderClient

        from .tasks._helpers import bids_resolve_participant_label

        token = getCurrentToken()
        gc = GirderClient(apiUrl=_internal_api_url())
        gc.token = str(token["_id"])

        item_id = str(item["_id"])
        resolved = bids_resolve_participant_label(gc, item_id, hint or None)

        # Determina la sorgente per l'UI
        hint_clean = (hint or "").strip().lstrip("sub-").lstrip("sub_")
        import re

        item_name = item.get("name", "")
        m_file = re.search(
            r"(?:^|[_\-.])sub[-_]([a-zA-Z0-9]+)", item_name, re.IGNORECASE
        )

        if hint_clean and re.sub(r"[^a-zA-Z0-9]", "", hint_clean):
            source = "manual"
        elif m_file and m_file.group(1) == resolved:
            source = "filename"
        elif resolved != "001":
            source = "folder"
        else:
            source = "fallback"

        return {
            "label": resolved,
            "subject_id": f"sub-{resolved}",
            "source": source,
            "item_name": item_name,
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Stima la cartella radice del dataset BIDS per i derivatives di un item. "
            "Risale la gerarchia cercando dataset_description.json; fallback alla collection."
        )
        .modelParam("id", model=Item, level=AccessType.READ, destName="item")
        .param(
            "overrideId",
            "ID folder da usare come radice (override, opzionale)",
            required=False,
            default="",
        )
    )
    def resolveDerivativesRoot(self, item, overrideId, params):
        """Restituisce il path breadcrumb della radice BIDS stimata (o dell'override)."""

        user = self.getCurrentUser()

        def _folder_path(folder_id):
            """Costruisce il breadcrumb folder/sottofolder/../nome.

            Si ferma al primo antenato non leggibile dall'utente: né il suo nome
            né quello di ciò che sta sopra entrano nel breadcrumb.
            """
            parts = []
            fid = folder_id
            for _ in range(15):
                try:
                    f = Folder().load(fid, user=user, level=AccessType.READ)
                    if not f:
                        break
                    parts.append(f["name"])
                    parent_type = f.get("parentCollection", "folder")
                    fid = str(f.get("parentId", ""))
                    if parent_type == "collection" or not fid:
                        # aggiungi il nome collection
                        from girder.models.collection import Collection

                        try:
                            col = Collection().load(f.get("parentId"), user=user, level=AccessType.READ)
                            if col:
                                parts.append(col["name"])
                        except Exception:
                            pass  # collection non leggibile: nome omesso
                        break
                except Exception:
                    break
            parts.reverse()
            return " / ".join(parts) if parts else "(root)"

        if overrideId:
            # Verifica che la folder esista e restituisce il suo path
            # Permessi dell'utente corrente: niente force, per non rivelare nomi
            # di cartelle non leggibili. Id malformato -> 400, assente -> 404,
            # esistente ma non leggibile -> 403 (AccessException di Girder).
            try:
                oid = ObjectId(overrideId)
            except Exception:
                raise RestException(f"overrideId non valido: {overrideId}", 400)
            folder = Folder().load(oid, user=self.getCurrentUser(), level=AccessType.READ, exc=False)
            if not folder:
                raise RestException("Folder non trovata", 404)
            path = _folder_path(overrideId)
            return {
                "resolved": True,
                "root_id": overrideId,
                "root_type": "folder",
                "breadcrumb": path,
                "derivatives_path": f"{path} / derivatives / mriqc / sub-xxx / anat",
                "source": "override",
            }

        # Stima automatica: risale la gerarchia
        folder_id = str(item.get("folderId", ""))
        if not folder_id:
            return {"resolved": False, "error": "Item senza folderId"}

        current_id = folder_id
        for _ in range(10):
            # Antenato non leggibile: la ricerca si ferma qui, senza usarlo.
            try:
                f = Folder().load(current_id, user=user, level=AccessType.READ)
            except AccessException:
                break
            if not f:
                break
            # Cerca dataset_description.json nella folder corrente
            desc = list(
                Item().find(
                    {"folderId": f["_id"], "name": "dataset_description.json"},
                    limit=1,
                )
            )
            if desc:
                path = _folder_path(current_id)
                return {
                    "resolved": True,
                    "root_id": current_id,
                    "root_type": "folder",
                    "breadcrumb": path,
                    "derivatives_path": f"{path} / derivatives / mriqc / sub-xxx / anat",
                    "source": "auto",
                }
            parent_type = f.get("parentCollection", "folder")
            parent_id = str(f.get("parentId", ""))
            if not parent_id or parent_type == "collection":
                # Fallback: radice collection
                from girder.models.collection import Collection

                try:
                    col = Collection().load(f.get("parentId"), user=user, level=AccessType.READ)
                    col_name = col["name"] if col else "collection"
                    folder_path = _folder_path(folder_id)
                    return {
                        "resolved": True,
                        "root_id": parent_id,
                        "root_type": "collection",
                        "breadcrumb": col_name,
                        "derivatives_path": f"{col_name} / derivatives / mriqc / sub-xxx / anat",
                        "source": "fallback_collection",
                        "warning": (
                            "dataset_description.json non trovato nella gerarchia. "
                            "I derivatives verranno salvati nella radice della collection. "
                            "Considera di specificare manualmente il Dataset root ID."
                        ),
                    }
                except Exception:
                    break
            current_id = parent_id

        return {
            "resolved": False,
            "error": "Impossibile determinare la radice del dataset",
        }

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Restituisce tutti i risultati DIADEMA per un item").modelParam(
            "id", model=Item, level=AccessType.READ, destName="item"
        )
    )
    @filtermodel(model=Item)
    def getResults(self, item, params):
        return item

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancella i risultati di un tool dall'item")
        .modelParam("id", model=Item, level=AccessType.WRITE, destName="item")
        .param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
    )
    def deleteResults(self, item, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)
        Item().update(
            {"_id": item["_id"]},
            {"$unset": {f"diadema.{toolId}": ""}},
            multi=False,
        )
        return {"message": f"Risultati {toolId} cancellati"}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description(
            "Forza lo stato di un job DIADEMA a CANCELLED (5), "
            "bypassa la validazione delle transizioni di stato di Girder. "
            "Usato dai worker quando la transizione CANCELING(824)→CANCELLED(5) "
            "viene rifiutata dalla normale API."
        ).param("jobId", "ID del job Girder", paramType="path")
    )
    def forceJobCancelled(self, jobId, params):
        from bson import ObjectId

        try:
            oid = ObjectId(jobId)
        except Exception:
            raise RestException(f"jobId non valido: {jobId}", 400)

        job = Job().load(oid, force=True)
        if not job:
            raise RestException(f"Job {jobId} non trovato", 404)

        # Solo il proprietario del job o un admin può forzarne la cancellazione:
        # l'endpoint bypassa la validazione delle transizioni, quindi va protetto
        # esplicitamente (modelParam non si applica a un jobId arbitrario).
        user = self.getCurrentUser()
        if not user.get("admin") and str(job.get("userId")) != str(user["_id"]):
            raise RestException(
                "Solo il proprietario del job o un amministratore può forzarne "
                "la cancellazione",
                403,
            )

        # Aggiornamento diretto MongoDB — bypassa la validazione delle transizioni
        Job().update(
            {"_id": oid},
            {
                "$set": {
                    "status": 5,
                    "updated": __import__("datetime").datetime.utcnow(),
                }
            },
            multi=False,
        )
        return {"forced": True, "job_id": jobId, "status": 5}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description(
            "Resetta forzatamente un tool DIADEMA bloccato (es. stuck in cancelling). "
            "Imposta job a CANCELLED (direct MongoDB) e item.diadema a 'cancelled'."
        )
        .modelParam("id", model=Item, level=AccessType.WRITE, destName="item")
        .param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
    )
    def resetJob(self, item, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)

        diadema = item.get("diadema") or {}
        tool_data = diadema.get(toolId) or {}
        job_id = tool_data.get("job_id")

        # Forza il job a CANCELLED (5) via update diretto, bypass validazione Girder
        if job_id:
            import datetime

            from bson import ObjectId

            try:
                Job().update(
                    {"_id": ObjectId(job_id)},
                    {"$set": {"status": 5, "updated": datetime.datetime.utcnow()}},
                    multi=False,
                )
            except Exception as exc:
                logger.warning(
                    "resetJob: force-cancel job %s non-fatal: %s", job_id, exc
                )

        # Aggiorna item.diadema
        Item().update(
            {"_id": item["_id"]},
            {"$set": {f"diadema.{toolId}.status": "cancelled"}},
            multi=False,
        )
        return {"reset": True, "tool": toolId, "job_id": job_id}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancella un job DIADEMA in corso")
        .modelParam("id", model=Item, level=AccessType.WRITE, destName="item")
        .param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
        .errorResponse("Tool non supportato", 400)
        .errorResponse("Nessun job attivo", 400)
        .errorResponse("Job non trovato", 404)
    )
    def cancelJob(self, item, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)

        diadema = item.get("diadema") or {}
        tool_data = diadema.get(toolId) or {}
        status = tool_data.get("status")
        job_id = tool_data.get("job_id")

        if status not in ("running", "queued", "processing", "uploading"):
            raise RestException(
                f"Nessun job attivo per '{toolId}' (stato: {status})", 400
            )
        if not job_id:
            raise RestException(f"job_id non trovato per '{toolId}'", 400)

        from bson import ObjectId

        job = Job().load(ObjectId(job_id), force=True)
        if not job:
            raise RestException(f"Job {job_id} non trovato", 404)

        # Forza lo stato CANCELING (824) direttamente su MongoDB,
        # bypassando la validazione delle transizioni di stato di Girder
        # (che non ammette tutte le transizioni verso 824 da stati intermedi)
        Job().update(
            {"_id": job["_id"]},
            {"$set": {"status": 824}},
            multi=False,
        )

        # Aggiorna subito item.diadema per feedback immediato in UI
        Item().update(
            {"_id": item["_id"]},
            {"$set": {f"diadema.{toolId}.status": "cancelling"}},
            multi=False,
        )
        return {"cancelled": True, "job_id": job_id, "tool": toolId}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description(
            "Aggiorna i dati di elaborazione DIADEMA per un tool (usato dai worker)"
        )
        .modelParam(
            "id",
            model=Item,
            level=AccessType.WRITE,
            destName="item",
            description="ID dell'item Girder",
        )
        .param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
        .jsonParam(
            "data",
            "Campi da aggiornare: status, results, error, job_id",
            requireObject=True,
            paramType="body",
        )
        .errorResponse("Tool non supportato", 400)
    )
    def updateProcessing(self, item, toolId, data, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)
        Item().update(
            {"_id": item["_id"]},
            {"$set": {f"diadema.{toolId}.{k}": v for k, v in data.items()}},
            multi=False,
        )
        try:
            _propagate_item_status_to_session(item, toolId, data)
        except Exception as exc:
            logger.warning(
                "[diadema] propagazione item→sessione fallita (item=%s tool=%s): %s",
                item["_id"], toolId, exc,
            )
        return {"updated": True, "tool": toolId, "fields": list(data.keys())}

    @access.admin
    @autoDescribeRoute(
        Description("Marca job DIADEMA bloccati come ERROR")
        .param(
            "dryRun",
            "Solo mostra senza modificare",
            dataType="boolean",
            required=False,
            default=False,
        )
        .param(
            "limit",
            "Numero massimo di job da processare",
            dataType="integer",
            required=False,
            default=100,
        )
    )
    def cleanupStuckJobs(self, dryRun, limit, params):
        import datetime

        job_types = [cfg["job_type"] for cfg in _TOOL_CONFIG.values()]
        # Stadi "attivi" + CANCELING (824)
        stuck_statuses = [JobStatus.QUEUED, JobStatus.RUNNING, 824]
        stuck = list(
            Job().find(
                {
                    "type": {"$in": job_types},
                    "status": {"$in": stuck_statuses},
                },
                limit=limit,
            )
        )
        if not dryRun:
            for job in stuck:
                # Usa update diretto MongoDB per evitare errori di transizione di stato
                Job().update(
                    {"_id": job["_id"]},
                    {
                        "$set": {
                            "status": JobStatus.ERROR,
                            "updated": datetime.datetime.utcnow(),
                        }
                    },
                    multi=False,
                )
        return {
            "dry_run": dryRun,
            "jobs_found": len(stuck),
            "limit": limit,
            "action": "none" if dryRun else "marked_as_error",
            "jobs": [
                {"id": str(j["_id"]), "type": j.get("type"), "title": j.get("title")}
                for j in stuck
            ],
        }

    # ── Session (BIDS ses-XX / sub-XX) endpoints ──────────────────────────────

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Avvia un tool DIADEMA su una sessione BIDS (cartella ses-XX o sub-XX)")
        .modelParam(
            "folderId",
            model=Folder,
            level=AccessType.WRITE,
            destName="folder",
            paramType="path",
            description="ID cartella sessione BIDS (ses-XX o sub-XX)",
        )
        .param("toolId", "Tool da eseguire: mriqc | freesurfer | lstai", paramType="path")
        .param(
            "participantLabel",
            "BIDS participant label (es. 003). Vuoto = rilevazione automatica",
            required=False,
            default="",
        )
        .param(
            "modality",
            "Filtro modalità MRIQC (T1w, T2w, bold, dwi). Vuoto = tutte",
            required=False,
            default="",
        )
        .param("timeout", "Timeout in secondi", required=False, dataType="integer", default=1800)
        .param("outputBaseDir", "Directory output persistente MRIQC", required=False, default="")
        .param("keepWorkDir", "Conserva work dir MRIQC", required=False, dataType="boolean", default=False)
        .param("directive", "Direttiva recon-all", required=False, default="-all")
        .param("hemi", "Emisfero: both | lh | rh", required=False, default="both")
        .param("openmpThreads", "Thread OpenMP", required=False, dataType="integer", default=4)
        .param("mprage", "Protocollo MGH MP-RAGE", required=False, dataType="boolean", default=False)
        .param("wsatlas", "Skull stripping con atlas", required=False, dataType="boolean", default=False)
        .param("deface", "Defacing del volume", required=False, dataType="boolean", default=False)
        .param("noIsrunning", "Salta check already running", required=False, dataType="boolean", default=True)
        .param("extraFlags", "Flag extra per recon-all", required=False, default="")
        .param("subjectsDir", "Directory SUBJECTS_DIR FreeSurfer", required=False, default="")
        .param("keepSubjectsDir", "Conserva cartella soggetto", required=False, dataType="boolean", default=True)
        .param("fsTimeout", "Timeout FreeSurfer in secondi", required=False, dataType="integer", default=14400)
        .param("threshold", "Soglia lesioni LST-AI (0.0-1.0)", required=False, dataType="float", default=0.5)
        .param("useGpu", "Usa GPU (LST-AI)", required=False, dataType="boolean", default=True)
        .param(
            "derivativesRootId",
            "ID folder radice dataset BIDS per derivatives",
            required=False,
            default="",
        )
        .param("force", "Forza riesecuzione", required=False, dataType="boolean", default=False)
        # Override file espliciti (opzionali — se vuoti usa auto-detect dalla sessione)
        .param("t1wFileId", "ID file T1w (override auto-detect, FreeSurfer/LST-AI)", required=False, default="")
        .param("t2wFileId", "ID file T2w (override auto-detect, FreeSurfer)", required=False, default="")
        .param("flairFileId", "ID file FLAIR (override auto-detect, LST-AI)", required=False, default="")
        .param("selectedFileIds", "ID file selezionati (CSV, override auto-detect, MRIQC)", required=False, default="")
        .errorResponse("Tool non supportato", 400)
        .errorResponse("Job già in corso per questa sessione/tool", 409)
        .errorResponse("Cartella non trovata", 404)
    )
    def runSessionTool(
        self,
        folder,
        toolId,
        participantLabel,
        modality,
        timeout,
        outputBaseDir,
        keepWorkDir,
        directive,
        hemi,
        openmpThreads,
        mprage,
        wsatlas,
        deface,
        noIsrunning,
        extraFlags,
        subjectsDir,
        keepSubjectsDir,
        fsTimeout,
        threshold,
        useGpu,
        derivativesRootId,
        force,
        t1wFileId,
        t2wFileId,
        flairFileId,
        selectedFileIds,
        params,
    ):
        if toolId not in _TOOL_CONFIG:
            raise RestException(
                f"Tool non supportato: '{toolId}'. Valori ammessi: {list(_TOOL_CONFIG)}", 400
            )

        run_params = dict(
            participantLabel=participantLabel,
            modality=modality,
            timeout=timeout,
            outputBaseDir=outputBaseDir,
            keepWorkDir=keepWorkDir,
            directive=directive,
            hemi=hemi,
            openmpThreads=openmpThreads,
            mprage=mprage,
            wsatlas=wsatlas,
            deface=deface,
            noIsrunning=noIsrunning,
            extraFlags=extraFlags,
            subjectsDir=subjectsDir,
            keepSubjectsDir=keepSubjectsDir,
            fsTimeout=fsTimeout,
            threshold=threshold,
            useGpu=useGpu,
            derivativesRootId=derivativesRootId,
            t1wFileId=t1wFileId,
            t2wFileId=t2wFileId,
            flairFileId=flairFileId,
            selectedFileIds=selectedFileIds,
        )

        current_user = self.getCurrentUser()
        _validate_run_params(current_user, run_params)

        # ── Controllo double-run: claim atomico dello stato 'queued' ──────────
        claimed, current_status = _claim_session(folder, toolId, force)
        if not claimed:
            raise RestException(
                f"Un job '{toolId}' è già in corso su questa sessione "
                f"(stato: {current_status}). Usa force=true per forzare.",
                409,
            )
        # ─────────────────────────────────────────────────────────────────────

        cfg = _TOOL_CONFIG[toolId]
        celery_task, task_kwargs = _build_session_task_kwargs(
            str(folder["_id"]), toolId, run_params
        )
        soft_limit = _tool_soft_time_limit(toolId, task_kwargs)
        try:
            return self._dispatchSessionTool(
                folder, toolId, cfg, current_user, celery_task, task_kwargs,
                soft_time_limit=soft_limit,
            )
        except Exception:
            # Rilascia il claim 'queued' per non bloccare i run successivi
            _release_session_claim(folder["_id"], toolId)
            raise

    def _dispatchSessionTool(self, folder, toolId, cfg, current_user,
                             celery_task, task_kwargs, soft_time_limit=None):
        """Crea Job/token e invia il task Celery a livello sessione."""
        folder_id = str(folder["_id"])
        job = Job().createJob(
            title=f"{cfg['title_prefix']} – {folder['name']} (sessione)",
            type=cfg["job_type"],
            user=current_user,
            public=False,
            otherFields={
                "sessionFolderId": folder_id,
                "tool": toolId,
            },
        )
        job_id = str(job["_id"])
        job_token = Job().createJobToken(job)
        job_token_id = str(job_token["_id"])

        job_info_spec = {
            "method": "PUT",
            "url": f"{_worker_callback_url()}/job/{job_id}",
            "reference": job_id,
            "headers": {"Girder-Token": job_token_id},
            "logPrint": True,
        }

        token = Token().createToken(
            user=current_user,
            days=1,
            scope=[TokenScope.DATA_READ, TokenScope.DATA_WRITE, f"jobs.job_{job_id}"],
        )

        Job().updateJob(job, status=JobStatus.QUEUED)

        Folder().update(
            {"_id": folder["_id"]},
            {
                "$set": {
                    f"diadema.{toolId}.status": "queued",
                    f"diadema.{toolId}.job_id": job_id,
                }
            },
            multi=False,
        )

        apply_kwargs = dict(
            kwargs=dict(
                job_id=job_id,
                job_token_id=job_token_id,
                **task_kwargs,
            ),
            headers={
                "girder_client_token": str(token["_id"]),
                "girder_api_url": _worker_callback_url(),
                "jobInfoSpec": job_info_spec,
            },
            queue=cfg["queue"],
        )
        if soft_time_limit:
            apply_kwargs["soft_time_limit"] = soft_time_limit
            apply_kwargs["time_limit"] = soft_time_limit + _CELERY_TIMEOUT_MARGIN_S

        celery_job = celery_task.apply_async(**apply_kwargs)

        Job().updateJob(job, otherFields={"celeryTaskId": celery_job.id})

        return {
            "job_id": job_id,
            "celery_task_id": celery_job.id,
            "session_folder_id": folder_id,
            "tool": toolId,
            "status": "queued",
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Aggiorna i dati di elaborazione DIADEMA per un tool a livello sessione (usato dai worker)")
        .modelParam("folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path")
        .param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
        .jsonParam("data", "Campi da aggiornare", requireObject=True, paramType="body")
    )
    def updateSessionProcessing(self, folder, toolId, data, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)
        oid = folder["_id"]
        Folder().update(
            {"_id": oid},
            {"$set": {f"diadema.{toolId}.{k}": v for k, v in data.items()}},
            multi=False,
        )
        try:
            _propagate_session_status_to_items(oid, toolId, data)
        except Exception as exc:
            logger.warning(
                "[diadema] propagazione sessione→item fallita (folder=%s tool=%s): %s",
                oid, toolId, exc,
            )
        return {"updated": True, "tool": toolId, "fields": list(data.keys())}

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Restituisce tutti i risultati DIADEMA per una sessione BIDS").modelParam(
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
        Description("Participant label BIDS per una cartella sessione").modelParam(
            "folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path"
        ).param("hint", "Valore esplicito (opzionale)", required=False, default="")
    )
    def resolveSessionParticipantLabel(self, folder, hint, params):
        from girder_client import GirderClient

        from .tasks._helpers import bids_resolve_participant_label_from_folder, bids_resolve_session_label

        token = getCurrentToken()
        gc = GirderClient(apiUrl=_internal_api_url())
        gc.token = str(token["_id"])

        folder_id = str(folder["_id"])
        label = bids_resolve_participant_label_from_folder(gc, folder_id, hint or None)
        session = bids_resolve_session_label(gc, folder_id)

        return {
            "label": label,
            "subject_id": f"sub-{label}",
            "session_label": session,
            "session_id": f"ses-{session}" if session else None,
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Elenca i file NIfTI nella sessione BIDS con modalità rilevata. "
            "Usato dal frontend per mostrare la preview file e permettere l'override."
        ).modelParam(
            "folderId", model=Folder, level=AccessType.READ, destName="folder", paramType="path"
        )
    )
    def getSessionFiles(self, folder, params):
        from girder_client import GirderClient

        from .tasks._helpers import (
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

        participant_label = bids_resolve_participant_label_from_folder(gc, folder_id)
        session_label = bids_resolve_session_label(gc, folder_id)

        return {
            "folder_id": folder_id,
            "participant_label": participant_label,
            "session_label": session_label,
            "files": files,
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancella un job DIADEMA in corso su una sessione BIDS").modelParam(
            "folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path"
        ).param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
    )
    def cancelSessionJob(self, folder, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)

        cancelled, detail, code = _cancel_session_job(folder, toolId)
        if not cancelled:
            raise RestException(detail, code)
        return {"cancelled": True, "job_id": detail, "tool": toolId}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Resetta un tool DIADEMA bloccato su una sessione BIDS").modelParam(
            "folderId", model=Folder, level=AccessType.WRITE, destName="folder", paramType="path"
        ).param("toolId", "Tool: mriqc | freesurfer | lstai", paramType="path")
    )
    def resetSessionJob(self, folder, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)

        diadema = folder.get("diadema") or {}
        tool_data = diadema.get(toolId) or {}
        job_id = tool_data.get("job_id")

        if job_id:
            import datetime

            from bson import ObjectId

            try:
                Job().update(
                    {"_id": ObjectId(job_id)},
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
        return {"reset": True, "tool": toolId, "job_id": job_id}

    # ── Batch multi-soggetto ──────────────────────────────────────────────────

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Elenca le sessioni BIDS lanciabili in batch sotto una cartella "
            "(dataset root o sub-XX). Usato dalla modale di lancio."
        )
        .modelParam(
            "folderId",
            model=Folder,
            level=AccessType.READ,
            destName="folder",
            paramType="query",
            description="ID cartella radice (dataset root o sub-XX)",
        )
        .param("toolId", "Tool di cui riportare lo stato corrente per target", required=True)
        .errorResponse("Tool non supportato", 400)
    )
    def listBatchTargets(self, folder, toolId, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(f"Tool non supportato: {toolId}", 400)

        user = self.getCurrentUser()
        targets = _list_batch_targets(folder, user)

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
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description(
            "Avvia un tool DIADEMA su più sessioni BIDS con un'unica richiesta. "
            "Crea N job indipendenti (uno per sessione) sulla coda del tool."
        )
        .param("toolId", "Tool da eseguire: mriqc | freesurfer | lstai", paramType="path")
        .jsonParam(
            "body",
            "Payload batch: {rootFolderId, targets:[{folderId}], params:{...}, "
            "force, skipCompleted}",
            requireObject=True,
            paramType="body",
        )
        .errorResponse("Tool non supportato / payload non valido / troppi target", 400)
        .errorResponse("Cartella radice non trovata", 404)
    )
    def runBatch(self, toolId, body, params):
        if toolId not in _TOOL_CONFIG:
            raise RestException(
                f"Tool non supportato: '{toolId}'. Valori ammessi: {list(_TOOL_CONFIG)}", 400
            )

        raw_targets = body.get("targets") or []
        if not isinstance(raw_targets, list) or not raw_targets:
            raise RestException("targets deve essere una lista non vuota", 400)
        if len(raw_targets) > _MAX_BATCH_TARGETS:
            raise RestException(
                f"Troppi target: {len(raw_targets)} (massimo {_MAX_BATCH_TARGETS} "
                f"per richiesta). Suddividi il batch.",
                400,
            )

        user = self.getCurrentUser()
        run_params = body.get("params") or {}
        if not isinstance(run_params, dict):
            raise RestException("params deve essere un oggetto", 400)

        # I parametri sono comuni a tutti i target: si coercono e validano una
        # volta sola, prima di mettere qualsiasi cosa in coda (nessun batch
        # parzialmente lanciato per un valore non valido).
        run_params = _coerce_run_params(run_params)
        _validate_run_params(user, run_params)

        root_folder = Folder().load(
            body.get("rootFolderId"), user=user, level=AccessType.READ, exc=True
        )

        force = bool(body.get("force"))
        skip_completed = bool(body.get("skipCompleted", True))
        cfg = _TOOL_CONFIG[toolId]

        results = []
        for raw in raw_targets:
            folder_id = raw.get("folderId") if isinstance(raw, dict) else raw
            entry = {
                "folderId": str(folder_id),
                "subjectLabel": (raw or {}).get("subjectLabel") if isinstance(raw, dict) else None,
                "sessionLabel": (raw or {}).get("sessionLabel") if isinstance(raw, dict) else None,
                "path": (raw or {}).get("path") if isinstance(raw, dict) else None,
                "jobId": None,
                "celeryTaskId": None,
                "dispatch": DISPATCH_SKIPPED,
                "message": None,
            }
            results.append(entry)

            # Permessi verificati per singolo target: un id fuori dal proprio
            # perimetro non deve far fallire l'intero batch, va solo saltato.
            folder = _load_writable_folder(folder_id, user)
            if not folder:
                entry["message"] = "cartella non trovata o permessi insufficienti"
                continue

            # Etichette dal server: quelle del client sono solo un suggerimento
            # per la resa, non vanno considerate attendibili.
            entry["sessionLabel"] = folder.get("name")

            current = ((folder.get("diadema") or {}).get(toolId) or {}).get("status")
            if skip_completed and current == "completed" and not force:
                entry["message"] = "già completata (skipCompleted)"
                continue

            claimed, current_status = _claim_session(folder, toolId, force)
            if not claimed:
                entry["message"] = f"job già in corso (stato: {current_status})"
                continue

            try:
                celery_task, task_kwargs = _build_session_task_kwargs(
                    str(folder["_id"]), toolId, run_params
                )
                dispatched = self._dispatchSessionTool(
                    folder, toolId, cfg, user, celery_task, task_kwargs,
                    soft_time_limit=_tool_soft_time_limit(toolId, task_kwargs),
                )
            except Exception as exc:
                # Un target che esplode non deve abortire i restanti: si
                # rilascia il claim e si prosegue.
                logger.exception(
                    "[diadema] batch %s: dispatch fallito su folder %s", toolId, folder_id
                )
                _release_session_claim(folder["_id"], toolId)
                entry["dispatch"] = DISPATCH_FAILED
                entry["message"] = str(exc)
                continue

            entry["dispatch"] = DISPATCH_QUEUED
            entry["jobId"] = dispatched["job_id"]
            entry["celeryTaskId"] = dispatched["celery_task_id"]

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
        return {
            "batch_id": batch_id,
            "tool": toolId,
            "queued": counts.get(DISPATCH_QUEUED, 0),
            "skipped": counts.get(DISPATCH_SKIPPED, 0),
            "failed": counts.get(DISPATCH_FAILED, 0),
            "targets": results,
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description(
            "Stato aggregato di un batch: una sola richiesta al posto di N poll "
            "per sessione."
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
        folder_ids = [ObjectId(t["folderId"]) for t in targets if t.get("folderId")]
        folders = {
            str(f["_id"]): f
            for f in Folder().find({"_id": {"$in": folder_ids}})
        }
        job_ids = [ObjectId(t["jobId"]) for t in targets if t.get("jobId")]
        jobs = {
            str(j["_id"]): j
            for j in (Job().find({"_id": {"$in": job_ids}}) if job_ids else [])
        }

        out_targets = []
        for target in targets:
            folder = folders.get(target["folderId"])
            status = (
                ((folder.get("diadema") or {}).get(tool_id) or {}).get("status")
                if folder else None
            )
            if not status:
                # Target mai lanciato (skipped/failed): l'esito del dispatch è
                # l'unico stato che abbia senso mostrare.
                status = target.get("dispatch")

            job = jobs.get(target.get("jobId") or "")
            out_targets.append({
                "folderId": target["folderId"],
                "subjectLabel": target.get("subjectLabel"),
                "sessionLabel": target.get("sessionLabel"),
                "path": target.get("path"),
                "jobId": target.get("jobId"),
                "dispatch": target.get("dispatch"),
                "status": status,
                "message": target.get("message"),
                "progress": (job or {}).get("progress"),
            })

        summary = _count_by(out_targets, "status")
        summary["total"] = len(out_targets)
        done = not any(
            t["status"] in _ACTIVE_STATUSES or t["status"] == "cancelling"
            for t in out_targets
        )

        return {
            "batch_id": str(batch["_id"]),
            "tool": tool_id,
            "root_folder_id": str(batch["rootFolderId"]),
            "root_folder_name": batch.get("rootFolderName", ""),
            "created": batch.get("created"),
            "params": batch.get("params") or {},
            "summary": summary,
            "done": done,
            "targets": out_targets,
        }

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Annulla tutti i job ancora attivi di un batch").modelParam(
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
        cancelled, skipped = [], []

        for target in batch.get("targets") or []:
            folder = _load_writable_folder(target["folderId"], user)
            if not folder:
                skipped.append({"folderId": target["folderId"], "reason": "permessi insufficienti"})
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
        Description("Elenca i batch DIADEMA dell'utente corrente")
        .param("rootFolderId", "Filtra per cartella radice", required=False, default="")
        .param("limit", "Numero massimo di batch", required=False, dataType="integer", default=20)
    )
    def listBatches(self, rootFolderId, limit, params):
        user = self.getCurrentUser()
        query = {"creatorId": user["_id"]}
        if rootFolderId:
            try:
                query["rootFolderId"] = ObjectId(rootFolderId)
            except Exception:
                raise RestException(f"rootFolderId non valido: {rootFolderId}", 400)

        batches = DiademaBatch().find(
            query, limit=int(limit), sort=[("created", -1)]
        )
        return [
            {
                "batch_id": str(b["_id"]),
                "tool": b["toolId"],
                "root_folder_id": str(b["rootFolderId"]),
                "root_folder_name": b.get("rootFolderName", ""),
                "created": b.get("created"),
                "targets_count": len(b.get("targets") or []),
            }
            for b in batches
        ]

    # ── Settings endpoints ────────────────────────────────────────────────────

    @access.admin
    @autoDescribeRoute(
        Description("Restituisce la configurazione corrente del plugin DIADEMA")
    )
    def getSettings(self, params):
        from .settings import PluginSettings

        keys = [
            PluginSettings.OUTPUT_STORAGE,
            PluginSettings.MRIQC_OUTPUT_DIR,
            PluginSettings.SUBJECTS_DIR,
            PluginSettings.LSTAI_OUTPUT_DIR,
            PluginSettings.WIDGET_ENABLED,
            PluginSettings.WIDGET_FIELDS_MRIQC,
            PluginSettings.WIDGET_FIELDS_FREESURFER,
        ]
        return {key: Setting().get(key) for key in keys}

    @access.admin
    @autoDescribeRoute(
        Description(
            "Aggiorna uno o più valori di configurazione del plugin DIADEMA"
        ).jsonParam(
            "settings",
            "Oggetto JSON con coppie {chiave: valore}",
            requireObject=True,
            paramType="body",
        )
    )
    def updateSettings(self, settings, params):
        from .settings import PluginSettings

        allowed_keys = {
            PluginSettings.OUTPUT_STORAGE,
            PluginSettings.MRIQC_OUTPUT_DIR,
            PluginSettings.SUBJECTS_DIR,
            PluginSettings.LSTAI_OUTPUT_DIR,
            PluginSettings.WIDGET_ENABLED,
            PluginSettings.WIDGET_FIELDS_MRIQC,
            PluginSettings.WIDGET_FIELDS_FREESURFER,
        }
        unknown = set(settings.keys()) - allowed_keys
        if unknown:
            raise RestException(
                f"Chiavi non riconosciute: {sorted(unknown)}. "
                f"Chiavi valide: {sorted(allowed_keys)}",
                400,
            )
        updated = {}
        for key, value in settings.items():
            Setting().set(key, value)
            updated[key] = value
            logger.info("[diadema_pipeline] Settings aggiornati: %s = %r", key, value)
        return {"updated": updated}
