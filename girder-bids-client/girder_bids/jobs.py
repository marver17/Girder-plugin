"""Job su una sessione (`Run`), fan-out su piu' sessioni (`Batch`) e validazione (`Validation`)."""
import logging
import time

from .download import derivatives_root, download_pipeline
from .errors import (
    BatchFailed,
    GirderBidsError,
    JobAlreadyActive,
    JobFailed,
    NotFound,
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
MAX_POLL = 30


def _poll(check, timeout, poll, what):
    """Chiama `check()` a intervalli crescenti finche' ritorna True."""
    deadline = None if timeout is None else time.monotonic() + timeout
    interval = poll
    while not check():
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0:
                raise WaitTimeout(f"Timed out waiting for {what}; it keeps running on the server")
            time.sleep(min(interval, left))
        else:
            time.sleep(interval)
        interval = min(interval * 1.5, max(poll, MAX_POLL))


class Run:
    """Un job di un tool su una sessione. Lo stato e' `folder.diadema.<tool>` finche' e' del nostro job."""

    def __init__(self, hive, tool, folder_id, job_id, warnings=()):
        self.hive = hive
        self.tool = tool
        self.folder_id = folder_id
        self.job_id = job_id
        self.warnings = list(warnings)

    def __repr__(self):
        return f"<{type(self).__name__} {self.tool} job={self.job_id}>"

    def _folder_state(self):
        with translate():
            out = self.hive.gc.get(f"bids_hive/session/{self.folder_id}/results")
        return (out.get("diadema") or {}).get(self.tool) or {}

    def _state(self):
        state = self._folder_state()
        if state.get("job_id") == self.job_id and state.get("status"):
            return state
        # sessione rilanciata (o azzerata): fa fede il documento del job; i risultati non sono piu' nostri
        with translate():
            job = self.hive.gc.get(f"job/{self.job_id}")
        # stati sconosciuti (es. 820-823 di girder_worker): il job non e' finito
        return {"status": _JOB_STATUS.get(job["status"], "running"), "superseded": True}

    def status(self):
        """queued | running | processing | uploading | cancelling | completed | error | cancelled."""
        return self._state()["status"]

    def wait(self, timeout=None, poll=2.0):
        """Aspetta la fine; `JobFailed` se error/cancelled, `WaitTimeout` allo scadere (il job continua)."""
        state = {}

        def done():
            state.update(self._state())
            return state["status"] not in ACTIVE

        _poll(done, timeout, poll, f"job {self.job_id}")
        if state["status"] != "completed":
            error = state.get("error") if state["status"] == "error" else None
            message = error.get("message") if isinstance(error, dict) else error
            raise JobFailed(self.job_id, state["status"], redact(message or "see the job log on Girder"))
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
        if state.get("superseded"):
            raise ResultsNotAvailable(f"Folder {self.folder_id} was relaunched or reset after job {self.job_id}")
        if state["status"] != "completed":
            raise ResultsNotAvailable(f"Job {self.job_id} is '{state['status']}', not completed")
        return state.get("results") or {}

    def download(self, dest, _written=None):
        """Derivati della sessione in `dest`, con il layout di derivatives/<tool>/. Ritorna i percorsi.

        La radice e' quella che il server sceglie senza `derivativesRootId`: un job lanciato (non da questo
        client) con una radice esplicita non e' riconoscibile, perche' il server non la espone."""
        self.results()  # solo di un job completato e ancora attuale
        gc = self.hive.gc
        with translate():
            session = gc.getFolder(self.folder_id)
            root_id, root_type, sub = derivatives_root(gc, session)
            return download_pipeline(gc, root_id, root_type, self.tool, dest, sub, session["name"], _written)


class Validation(Run):
    """Validazione BIDS di un dataset. Gli errori del validatore non sono un fallimento: stanno in results()."""

    def __init__(self, hive, folder_id, job_id):
        super().__init__(hive, "bids-validator", folder_id, job_id)

    def _folder_state(self):
        with translate():
            return self.hive.gc.get(f"bids_import/dataset/{self.folder_id}/validation")

    def cancel(self):
        if self._folder_state().get("job_id") != self.job_id:
            raise GirderBidsError(f"Job {self.job_id} is no longer the current job of folder {self.folder_id}")
        with translate():
            self.hive.gc.post(f"bids_import/dataset/{self.folder_id}/validate/cancel")

    def download(self, dest):
        self.results()
        with translate():
            return download_pipeline(self.hive.gc, self.folder_id, "folder", self.tool, dest)


class Batch:
    """N job di sessione lanciati insieme. `runs` sono quelli accodati, `skipped` i bersagli non lanciati."""

    def __init__(self, hive, tool, response):
        self.hive = hive
        self.tool = tool
        self.id = response["batch_id"]
        self.warnings = response.get("warnings") or []
        targets = response["targets"]
        self.runs = [Run(hive, tool, t["folderId"], t["jobId"]) for t in targets if t.get("jobId")]
        self.skipped = [{"folderId": t["folderId"], "dispatch": t["dispatch"], "message": redact(t["message"])}
                        for t in targets if not t.get("jobId")]

    def __repr__(self):
        return f"<Batch {self.tool} {self.id}: {len(self.runs)} queued, {len(self.skipped)} skipped>"

    def status(self):
        """Risposta di `GET bids_hive/batch/:id/status` (summary, done, targets). Lo stato e' quello della
        sessione: dopo un rilancio e' del job nuovo (per i propri job: `runs[i].status()`)."""
        with translate():
            return self.hive.gc.get(f"bids_hive/batch/{self.id}/status")

    def wait(self, timeout=None, poll=2.0):
        """Aspetta i job accodati da questo batch; `BatchFailed` se uno fallisce o non e' partito."""
        # non batch/status: legge lo stato della sessione senza dire di quale job sia. `_state` lo controlla.
        # I bersagli saltati (gia' completati o con un job altrui) non si aspettano.
        pending, ended = list(self.runs), []

        def done():
            for run in list(pending):
                status = run.status()
                if status not in ACTIVE:
                    pending.remove(run)
                    ended.append((run, status))
            return not pending

        _poll(done, timeout, poll, f"batch {self.id}")
        failed = [{"folderId": r.folder_id, "jobId": r.job_id, "status": status, "message": ""}
                  for r, status in ended if status != "completed"]
        failed += [{"folderId": t["folderId"], "jobId": None, "status": "failed", "message": t["message"]}
                   for t in self.skipped if t["dispatch"] == "failed"]
        if failed:
            raise BatchFailed(self.id, failed)
        return self

    def cancel(self):
        """Annulla i job attivi sulle sessioni del batch. La route annulla il job *corrente* di ogni sessione,
        anche se rilanciato nel frattempo da altri (non accetta job_id)."""
        with translate():
            return self.hive.gc.post(f"bids_hive/batch/{self.id}/cancel")

    def results(self):
        """{folderId: results} dei job completati."""
        out = {}
        for run in self.runs:
            try:
                out[run.folder_id] = run.results()
            except ResultsNotAvailable:
                pass
        return out

    def download(self, dest):
        """Derivati di tutte le sessioni completate, nella stessa radice `dest`."""
        paths, written = [], {}
        for run in self.runs:
            try:
                paths += run.download(dest, written)
            except ResultsNotAvailable:
                log.warning("job %s has no results, not downloaded", run.job_id)
        return list(dict.fromkeys(paths))  # dataset_description.json torna per ogni sessione


def launch_run(hive, tool, session, params, force):
    with translate(conflict=JobAlreadyActive):
        out = hive.gc.post(f"bids_hive/session/{session.id}/run/{tool}", parameters={**params, "force": force})
    if out.get("warnings"):
        log.warning("job %s: the server returned warnings, see run.warnings", out["job_id"])
    return Run(hive, tool, session.id, out["job_id"], out.get("warnings") or ())


def launch_batch(hive, tool, root, params, force, skip_completed):
    with translate():
        listing = hive.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": tool})
    targets = listing["targets"]
    if not targets:
        raise NotFound(f"No runnable sessions under folder {root.id}: the server needs ses- folders "
                       "with NIfTI files and WRITE access on them")
    body = {
        "rootFolderId": root.id,
        "targets": [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"],
                     "sessionLabel": t["session_label"], "path": t["path"]} for t in targets],
        "params": params,
        "force": force,
        "skipCompleted": skip_completed,
    }
    with translate(conflict=JobAlreadyActive):
        batch = Batch(hive, tool, hive.gc.post(f"bids_hive/batch/run/{tool}", json=body))
    if batch.warnings:
        log.warning("batch %s: the server returned warnings, see batch.warnings", batch.id)
    return batch
