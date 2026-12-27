"""Job su una sessione (`Run`), fan-out su piu' sessioni (`Batch`) e validazione (`Validation`)."""
import json
import logging
import re
import time

from .download import derivatives_root, download_pipeline
from .errors import (
    BatchFailed,
    GirderBidsError,
    GirderUnavailable,
    JobAlreadyActive,
    JobFailed,
    NotFound,
    PermissionDenied,
    ResultsNotAvailable,
    WaitTimeout,
    redact,
    translate,
)

log = logging.getLogger("girder_bids")

ACTIVE = ("running", "queued", "processing", "uploading", "cancelling")
# stati di girder_jobs, usati solo se la cartella non parla piu' del nostro job
_JOB_STATUS = {0: "queued", 1: "queued", 2: "running", 3: "completed", 4: "error", 5: "cancelled",
               824: "cancelling"}
# tipo dei job dei tool storici; gli altri sono "bids_hive.<tool>"
JOB_TYPES = {"diadema_mriqc": "mriqc", "diadema_freesurfer": "freesurfer", "diadema_lstai": "lstai"}
MAX_POLL = 30
ERROR_LOG_LINES = 20
# ritentativi sugli errori transitori: attese crescenti, poi sempre l'ultima; `retry_for` secondi per chiamata
# (il conteggio riparte da zero a ogni risposta buona). 0 = non ritentare.
RETRY_DELAYS = (5, 10, 20, 40, 60)
RETRY_FOR = 900


def job_tool(job_type):
    """Id del tool dal tipo del job; None se non e' un job di un tool BIDS."""
    if job_type.startswith("bids_hive."):
        return job_type.removeprefix("bids_hive.")
    return JOB_TYPES.get(job_type)


def bids_path(hive, folder_id=None, doc=None, get=None):
    """"ds001/sub-01/ses-01" di una cartella, per i repr; l'id se non si riesce a risalire."""
    try:
        get = get or hive.gc.getFolder
        doc = doc or get(folder_id)
        names = [doc["name"]]
        for _ in range(2):
            if not re.match(r"(sub|ses)-", names[0], re.IGNORECASE) or doc["parentCollection"] != "folder":
                break
            doc = get(doc["parentId"])
            names.insert(0, doc["name"])
        return "/".join(names)
    except Exception:  # un repr non deve mai sollevare
        return f"folder {folder_id or doc['_id']}"


def _timeout(what, statuses=()):
    """`statuses`: ultimi stati letti dei job ancora attesi."""
    queued = statuses and all(s == "queued" for s in statuses)
    fate = "is still queued on the server: no worker has taken it yet" if queued else "keeps running on the server"
    return WaitTimeout(f"Timed out waiting for {what}; it {fate}")


def _retry(call, retry_for, what, deadline=None, statuses=lambda: ()):
    """Chiama `call()`; sugli errori transitori (`GirderUnavailable`) ritenta con attesa crescente. Il budget
    `retry_for` si misura sull'orologio dal primo errore (conta anche il tempo delle chiamate). `deadline`
    (monotonic) e' la fine dell'attesa dell'utente: non si dorme oltre. Una risposta buona azzera tutto."""
    first, attempt = None, 0
    while True:
        try:
            return call()
        except GirderUnavailable as e:
            now = time.monotonic()
            first = now if first is None else first
            left = retry_for - (now - first)
            if left <= 0:
                raise
            if deadline is not None:
                rest = deadline - now
                if rest <= 0:
                    raise _timeout(what, statuses()) from None
                left = min(left, rest)
            delay = min(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)], left)
            attempt += 1
            # niente messaggio del server ne' etichette: solo codice e tempi
            log.warning("%s: Girder temporarily unavailable (%s), retry %d in %g s; the job keeps running on the "
                        "server", what, e.status or "connection error", attempt, delay)
            time.sleep(delay)


def _poll(check, deadline, poll, what, statuses):
    """Chiama `check()` a intervalli crescenti finche' ritorna True; `deadline` (monotonic) o None."""
    interval = poll
    while not check():
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0:
                raise _timeout(what, statuses())
            time.sleep(min(interval, left))
        else:
            time.sleep(interval)
        interval = min(interval * 1.5, max(poll, MAX_POLL))


def _error_text(state):
    error = state.get("error") if state["status"] == "error" else None
    return redact((error.get("message") if isinstance(error, dict) else error) or "")


class Run:
    """Un job di un tool su una sessione. Lo stato e' `folder.diadema.<tool>` finche' e' del nostro job."""

    def __init__(self, hive, tool, folder_id, job_id, command=""):
        self.hive = hive
        self.tool = tool
        self.folder_id = folder_id
        self.job_id = job_id
        self._command = command
        self._path = None
        self.destination = None  # `derivatives/...` scelta dal server al lancio

    def __repr__(self):
        self._path = self._path or bids_path(self.hive, self.folder_id)
        suffix = f": {self._command}" if self._command else ""
        where = f" -> {self.destination}" if self.destination else ""
        return f"<{type(self).__name__} {self.tool} {self._path}{where} job={self.job_id}{suffix}>"

    def _job(self):
        """Documento del job, con il log: il server lo da' solo a chi l'ha lanciato e agli admin."""
        try:
            with translate():
                return self.hive.gc.get(f"job/{self.job_id}")
        except PermissionDenied as e:
            raise PermissionDenied(f"Job {self.job_id}: the job log is visible only to who launched the job "
                                   "and to administrators", status=e.status) from None

    def log(self, tail=None):
        """Log del job (testo); `tail=n` solo le ultime n righe."""
        text = "".join(self._job().get("log") or [])
        if tail is None:
            return text
        return "\n".join(text.splitlines()[-tail:]) if tail > 0 else ""

    def _log_tail(self, lines):
        """Ultime righe per i messaggi d'errore, con le etichette sub-/ses- oscurate."""
        try:
            return "\n".join(redact(line[:500]) for line in self.log(tail=lines).splitlines())
        except PermissionDenied:
            return "(job log visible only to who launched the job and to administrators)"
        except GirderBidsError:
            return ""

    def _follow(self):
        """Funzione che stampa avanzamento e righe nuove del log a ogni chiamata."""
        mark, progress, denied = [0, None], [None], []

        def follow():
            if denied:
                return
            try:
                job = self._job()
            except PermissionDenied as e:
                denied.append(True)
                print(e)
                return
            now = job.get("progress") or {}
            if now and now != progress[0]:
                progress[0] = now
                total, current = now.get("total"), now.get("current")
                percent = f" {100 * current / total:.0f}%" if total and current is not None else ""
                print(f"[progress{percent}] {now.get('message') or ''}", flush=True)
            chunks = job.get("log") or []
            seen, last = mark
            # il server taglia i log enormi dalla testa: si riparte dall'ultimo pezzo gia' stampato
            if seen and not (seen <= len(chunks) and chunks[seen - 1] == last):
                seen = next((i + 1 for i in range(len(chunks) - 1, -1, -1) if chunks[i] == last), 0)
            print("".join(chunks[seen:]), end="", flush=True)
            mark[:] = len(chunks), chunks[-1] if chunks else None

        return follow

    def command(self):
        """Riga di comando equivalente ai parametri del lancio (indicativa, senza percorsi)."""
        return self._command

    def _get_folder(self, path):
        """GET su una route della cartella del job; cartella cancellata -> `NotFound` leggibile."""
        try:
            with translate():
                return self.hive.gc.get(path)
        except GirderBidsError as e:
            if e.status != 400 or "Invalid folder id" not in str(e):
                raise
            raise NotFound(f"Folder {self.folder_id} of job {self.job_id} no longer exists (deleted)",
                           status=e.status) from None

    def _folder_state(self):
        out = self._get_folder(f"bids_hive/session/{self.folder_id}/results")
        return (out.get("diadema") or {}).get(self.tool) or {}

    def _state(self):
        gone = ""
        try:
            state = self._folder_state()
        except NotFound as e:
            if e.status != 400:  # non e' la cartella cancellata
                raise
            state, gone = {}, str(e)
        if state.get("job_id") == self.job_id and state.get("status"):
            return state
        # sessione rilanciata (o azzerata): fa fede il documento del job; i risultati non sono piu' nostri
        with translate():
            job = self.hive.gc.get(f"job/{self.job_id}")
        # stati sconosciuti (es. 820-823 di girder_worker): il job non e' finito
        return {"status": _JOB_STATUS.get(job["status"], "running"), "superseded": True, "gone": gone}

    def status(self, retry_for=RETRY_FOR):
        """queued | running | processing | uploading | cancelling | completed | error | cancelled.
        Sugli errori transitori di Girder ritenta per `retry_for` secondi (0: mai)."""
        return _retry(self._state, retry_for, f"job {self.job_id}")["status"]

    def queue_reason(self):
        """Perche' il job e' in coda (`progress.message` del server); "" se ignoto o non leggibile."""
        try:
            return redact((self._job().get("progress") or {}).get("message") or "")
        except GirderBidsError:
            return ""

    def wait(self, timeout=None, poll=2.0, verbose=False, retry_for=RETRY_FOR):
        """Aspetta la fine; `JobFailed` se error/cancelled, `WaitTimeout` allo scadere (il job continua).
        `verbose=True` stampa avanzamento e righe nuove del log mentre aspetta. Gli errori transitori di Girder
        (5xx, connessione) si ritentano per `retry_for` secondi consecutivi (0: mai), poi `GirderUnavailable`."""
        state = {}
        follow = self._follow() if verbose else None
        what, deadline = f"job {self.job_id}", None if timeout is None else time.monotonic() + timeout

        def seen():
            return [state["status"]] if state else []

        def done():
            state.update(_retry(self._state, retry_for, what, deadline, seen))
            if follow:
                _retry(follow, retry_for, what, deadline, seen)
            return state["status"] not in ACTIVE

        try:
            _poll(done, deadline, poll, what, seen)
        except WaitTimeout as e:
            reason = self.queue_reason() if state.get("status") == "queued" else ""
            if not reason:
                raise
            raise WaitTimeout(f"{e}. {reason}") from None
        if state["status"] != "completed":
            raise JobFailed(self.job_id, state["status"], _error_text(state) or state.get("gone", ""),
                            self._log_tail(ERROR_LOG_LINES))
        return self

    def cancel(self):
        """Annulla il job. La route annulla il job *corrente* della sessione (non accetta job_id): si
        controlla prima che sia il nostro, ma un rilancio fra il controllo e la richiesta verrebbe annullato."""
        if self._folder_state().get("job_id") != self.job_id:
            raise GirderBidsError(f"Job {self.job_id} is no longer the current job of folder {self.folder_id}")
        with translate():
            self.hive.gc.post(f"bids_hive/session/{self.folder_id}/cancel/{self.tool}")

    def results(self):
        """Il dizionario `results` del job completato (per MRIQC: metriche in `modalities`)."""
        state = self._state()
        if state.get("gone"):
            raise ResultsNotAvailable(state["gone"])
        if state.get("superseded"):
            raise ResultsNotAvailable(f"Folder {self.folder_id} was relaunched or reset after job {self.job_id}")
        if state["status"] != "completed":
            raise ResultsNotAvailable(f"Job {self.job_id} is '{state['status']}', not completed")
        return state.get("results") or {}

    def download(self, dest, _written=None):
        """Derivati della sessione (o del soggetto senza sessioni) in `dest`, con il layout di derivatives/<tool>/.
        Ritorna i percorsi. Per FreeSurfer `dest/sub-<pl>[_ses-<sl>]/` e' la cartella del soggetto, usabile come in
        una SUBJECTS_DIR.

        La radice e' il dataset BIDS piu' vicino alla sessione, l'unica che il server accetta. I job di versioni
        precedenti lanciati con un'altra radice non sono riconoscibili."""
        results = self.results()  # solo di un job completato e ancora attuale
        # mode roles (FreeSurfer): il risultato e' la cartella del soggetto, sub-<pl>[_ses-<sl>]/
        tool = self.hive.tools().get(self.tool)
        tree = tool and (tool.manifest.get("inputs") or {}).get("mode") == "roles"
        if tree and results.get("tree_uploaded") is False:
            log.warning("job %s: output too large, only statistics and log were uploaded", self.job_id)
        gc = self.hive.gc
        with translate():
            session = gc.getFolder(self.folder_id)
            root_id, root_type, sub = derivatives_root(gc, session)
            variant = self._state().get("variant")
            pipeline = f"{self.tool}-{variant}" if variant else self.tool
            # unita' soggetto: niente sessione, la cartella e' gia' `sub`
            ses = None if session["name"] == sub else session["name"]
            return download_pipeline(gc, root_id, root_type, pipeline, dest, sub, ses, _written,
                                     tree_job=self.job_id if tree else None)


class Validation(Run):
    """Validazione BIDS di un dataset. Gli errori del validatore non sono un fallimento: stanno in results()."""

    def __init__(self, hive, folder_id, job_id):
        super().__init__(hive, "bids-validator", folder_id, job_id)

    def _folder_state(self):
        return self._get_folder(f"bids_import/dataset/{self.folder_id}/validation")

    def cancel(self):
        if self._folder_state().get("job_id") != self.job_id:
            raise GirderBidsError(f"Job {self.job_id} is no longer the current job of folder {self.folder_id}")
        with translate():
            self.hive.gc.post(f"bids_import/dataset/{self.folder_id}/validate/cancel")

    def download(self, dest):
        self.results()
        with translate():
            return download_pipeline(self.hive.gc, self.folder_id, "folder", self.tool, dest)


class DatasetRun(Run):
    """Un job di un tool sull'intero dataset (es. mriqc-group); lo stato e' sulla cartella del dataset."""

    def cancel(self):
        if self._folder_state().get("job_id") != self.job_id:
            raise GirderBidsError(f"Job {self.job_id} is no longer the current job of folder {self.folder_id}")
        with translate():
            self.hive.gc.post(f"bids_hive/dataset/{self.folder_id}/cancel/{self.tool}")

    def download(self, dest):
        """Derivati del tool in `dest`. Se il tool scrive nella pipeline di un altro (`inputs.derivative`,
        es. l'analisi di gruppo di MRIQC): solo i file `group_*` alla radice e il log di questo job."""
        self.results()
        tool = self.hive.tools().get(self.tool)
        derivative = tool and (tool.manifest.get("inputs") or {}).get("derivative")
        keep = None
        if derivative:
            keep = (lambda n: n in ("dataset_description.json", "README") or n.startswith("group_"),
                    lambda n: self.job_id in n)
        variant = self._state().get("variant")
        pipeline = derivative or self.tool
        pipeline = f"{pipeline}-{variant}" if variant else pipeline
        with translate():
            return download_pipeline(self.hive.gc, self.folder_id, "folder", pipeline, dest, keep=keep)


class Batch:
    """N job di sessione lanciati insieme. `runs` sono quelli accodati, `skipped` i bersagli non lanciati."""

    def __init__(self, hive, tool, response, command="", root=None):
        self.hive = hive
        self.tool = tool
        self.id = response["batch_id"]
        self.variant = response.get("variant")
        targets = response["targets"]
        self._command = command
        self._root = root
        self._sessions = {t["folderId"]: t.get("path") for t in targets}
        self.runs = [Run(hive, tool, t["folderId"], t["jobId"], command=command)
                     for t in targets if t.get("jobId")]
        for run, target in zip(self.runs, (t for t in targets if t.get("jobId"))):
            run.destination = target.get("folder")
        self.skipped = [{"session": t.get("path"), "folderId": t["folderId"], "dispatch": t["dispatch"],
                         "message": redact(t.get("message") or ""), "activeJobId": t.get("activeJobId"), "code": t.get("code")}
                        for t in targets if not t.get("jobId")]

    def __repr__(self):
        suffix = f" [{self._command}]" if self._command else ""
        where = f" {bids_path(self.hive, doc=self._root)}" if self._root else ""
        return (f"<Batch {self.tool}{where}: {len(self.runs)} queued, {len(self.skipped)} skipped{suffix} "
                f"id={self.id}>")

    def command(self):
        """Come `Run.command()`: la stessa per tutti i job del batch."""
        return self._command

    def status(self, retry_for=RETRY_FOR):
        """Risposta di `GET bids_hive/batch/:id/status` (summary, done, targets). Lo stato e' quello della
        sessione: dopo un rilancio e' del job nuovo (per i propri job: `runs[i].status()`)."""
        def get():
            with translate():
                return self.hive.gc.get(f"bids_hive/batch/{self.id}/status")
        return _retry(get, retry_for, f"batch {self.id}")

    def wait(self, timeout=None, poll=2.0, verbose=False, retry_for=RETRY_FOR):
        """Aspetta i job accodati da questo batch (`verbose=True`: una riga per job finito); `BatchFailed` se uno
        fallisce o non e' partito. Errori transitori: come `Run.wait`, `retry_for`."""
        # non batch/status: legge lo stato della sessione senza dire di quale job sia. `_state` lo controlla.
        # I bersagli saltati (gia' completati o con un job altrui) non si aspettano.
        pending, ended = list(self.runs), []
        deadline = None if timeout is None else time.monotonic() + timeout

        last_status = {}

        def seen():
            return [last_status.get(r.job_id) for r in pending]

        def done():
            for run in list(pending):
                # budget per richiesta: un errore transitorio su un job non consuma quello degli altri
                state = _retry(run._state, retry_for, f"job {run.job_id}", deadline, seen)
                last_status[run.job_id] = state["status"]
                if state["status"] not in ACTIVE:
                    pending.remove(run)
                    ended.append((run, state))
                    if verbose:
                        print(f"{self._sessions.get(run.folder_id) or run.folder_id}: {state['status']} "
                              f"({len(ended)}/{len(self.runs)})", flush=True)
            return not pending

        _poll(done, deadline, poll, f"batch {self.id}", seen)
        failed = []
        for run, state in ended:
            status = state["status"]
            if status == "completed":
                continue
            message = _error_text(state) or state.get("gone", "")  # lo stato gia' letto: nessuna rilettura che possa fallire
            last = run._log_tail(1) if status == "error" else ""
            failed.append({"session": self._sessions.get(run.folder_id), "folderId": run.folder_id,
                           "jobId": run.job_id, "status": status,
                           "message": " | ".join(t for t in (message, last) if t)})
        failed += [{"session": t["session"], "folderId": t["folderId"], "jobId": None, "status": "failed",
                    "message": t["message"]} for t in self.skipped if t["dispatch"] == "failed"]
        if failed:
            raise BatchFailed(self.id, failed)
        return self

    def cancel(self):
        """Annulla i job del batch ancora attivi. Le sessioni rilanciate nel frattempo (anche da altri) restano
        intatte: nella risposta sono in `details.skipped` come "not part of this batch"."""
        with translate():
            return self.hive.gc.post(f"bids_hive/batch/{self.id}/cancel")

    def _completed_earlier(self):
        """Run dei bersagli saltati che hanno gia' un risultato completato (di un job precedente)."""
        runs = []
        for target in self.skipped:
            if target["dispatch"] != "skipped":
                continue
            try:
                run = Run(self.hive, self.tool, target["folderId"], None)
                state = run._folder_state()
            except (PermissionDenied, NotFound):
                continue
            # di un'altra variante: non sono i risultati di questo lancio
            if state.get("status") == "completed" and state.get("job_id") \
                    and (state.get("variant") == self.variant or target.get("code") == "legacy_results"):
                run.job_id = state["job_id"]
                runs.append(run)
        if runs:
            log.warning("batch %s: %d skipped session(s) already have results from earlier jobs (parameters may "
                        "differ): included", self.id, len(runs))
        return runs

    def results(self):
        """{folderId: results} di tutte le sessioni completate, comprese quelle saltate perche' gia' fatte."""
        out = {}
        for run in [*self.runs, *self._completed_earlier()]:
            try:
                out[run.folder_id] = run.results()
            except ResultsNotAvailable:
                pass
        return out

    def download(self, dest):
        """Derivati di tutte le sessioni completate (anche le saltate gia' fatte da job precedenti: chi lancia
        sul dataset vuole i risultati di tutto il dataset) nella stessa radice `dest`."""
        paths, written = [], {}
        for run in [*self.runs, *self._completed_earlier()]:
            try:
                paths += run.download(dest, written)
            except ResultsNotAvailable:
                log.warning("job %s has no results, not downloaded", run.job_id)
        return list(dict.fromkeys(paths))  # dataset_description.json torna per ogni sessione


def already_active(error, run):
    """Aggiunge a un `JobAlreadyActive` il job attivo: `extra.job_id` del server, altrimenti lo stato del
    bersaglio."""
    job_id = error.extra.get("job_id")
    if not isinstance(job_id, str):
        try:
            state = run._folder_state()
        except GirderBidsError:
            return error
        if state.get("status") not in ACTIVE or not state.get("job_id"):
            return error
        job_id = state["job_id"]
    out = JobAlreadyActive(f"{str(error).rstrip('.')}. Active job {job_id}: reattach with h.job('{job_id}')", status=error.status)
    out.job_id, out.extra = job_id, error.extra
    return out


def launch_run(hive, tool, session, params, force, command="", variant=None, replace=False):
    # query string: le liste (tipo `flags`) viaggiano come JSON; nel batch restano liste nel corpo
    query = {k: json.dumps(v) if isinstance(v, list) else v for k, v in params.items()}
    query.update({k: v for k, v in (("variant", variant), ("replace", replace)) if v})
    try:
        with translate(conflict=JobAlreadyActive):
            out = hive.gc.post(f"bids_hive/session/{session.id}/run/{tool}", parameters={**query, "force": force})
    except JobAlreadyActive as e:
        raise already_active(e, Run(hive, tool, session.id, None)) from None
    run = Run(hive, tool, session.id, out["job_id"], command)
    run.destination = out.get("folder")
    return run


def launch_dataset(hive, tool, dataset, timeout, force, command="", variant=None):
    query = {"force": force} if timeout is None else {"timeout": timeout, "force": force}
    if variant:
        query["variant"] = variant
    try:
        with translate(conflict=JobAlreadyActive):
            out = hive.gc.post(f"bids_hive/dataset/{dataset.id}/run/{tool}", parameters=query)
    except JobAlreadyActive as e:
        raise already_active(e, DatasetRun(hive, tool, dataset.id, None)) from None
    return DatasetRun(hive, tool, dataset.id, out["job_id"], command=command)


def launch_batch(hive, tool, root, params, force, skip_completed, command="", variant=None, replace=False):
    with translate():
        listing = hive.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": tool})
    targets = listing["targets"]
    if not targets:
        units = root.units()
        if not units:
            raise NotFound(f"Nothing to run under folder {root.id}: the server needs ses- folders, or sub- folders "
                           "without sessions that contain data folders (anat/, func/, ...)")
        if all(u.doc.get("_accessLevel") == 0 for u in units):
            raise PermissionDenied(f"You have read-only access to the {len(units)} session(s) or subject(s) under "
                                   f"folder {root.id}: WRITE access is needed to launch a tool")
        raise NotFound(f"Nothing to run under folder {root.id}: the sessions (or subjects without sessions) need "
                       "NIfTI files and WRITE access")
    body = {
        "rootFolderId": root.id,
        "targets": [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"],
                     "sessionLabel": t["session_label"], "path": t["path"]} for t in targets],
        "params": {**params, "variant": variant} if variant else params,
        **({"replace": True} if replace else {}),
        "force": force,
        "skipCompleted": skip_completed,
    }
    with translate(conflict=JobAlreadyActive):
        batch = Batch(hive, tool, hive.gc.post(f"bids_hive/batch/run/{tool}", json=body), command, root.doc)
    return batch
