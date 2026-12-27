"""Eccezioni del client. Nei messaggi solo id e codici: le etichette sub-/ses- del server sono oscurate."""
import contextlib
import json
import re

import requests
from girder_client import HttpError


class GirderBidsError(Exception):
    """Base di tutti gli errori del client; `status` e' il codice HTTP, se c'e'; `extra` i dati strutturati
    che il server aggiunge all'errore."""

    def __init__(self, message, status=None, extra=None):
        super().__init__(message)
        self.status = status
        self.extra = extra or {}


class PermissionDenied(GirderBidsError):
    pass


class NotFound(GirderBidsError):
    pass


class Conflict(GirderBidsError):
    pass


class JobAlreadyActive(Conflict):
    """`job_id` e' il job attivo, se il server o lo stato del bersaglio lo dicono: `h.job(e.job_id)` lo riaggancia."""

    job_id = None


class ResultsExist(Conflict):
    """La variante ha gia' risultati per la sessione: `replace=True` li sovrascrive, `variant=` ne crea altri.
    `extra["existing"]`: job, data e file (`modified`: cambiati a mano). Risultati di prima delle varianti
    (`derivatives/<tool>/`): `existing` e' None e c'e' `extra["legacy"]`."""


class ToolNotAvailable(GirderBidsError, AttributeError):
    """Tool senza manifest approvato o non lanciabile (AttributeError: `hasattr(h, tool)` funziona)."""


class ParameterError(GirderBidsError, ValueError):
    pass


class AmbiguousInputs(ParameterError):
    """Piu' immagini per lo stesso ingresso: rilancia con `selection=` ("all", "highest-run", "acq:<label>",
    "modality:<suffisso>", anche in lista "modality:T1w,highest-run") o scegliendo i file (`t1w=`, ...). `extra["ambiguous"]`: [{role, files (nomi), max}]."""


class ResultsNotAvailable(GirderBidsError):
    pass


class GirderUnavailable(GirderBidsError):
    """Errore transitorio (5xx o connessione/timeout): le attese e `status()` lo ritentano da sole."""


class WaitTimeout(GirderBidsError, TimeoutError):
    """Attesa scaduta: il job resta in coda o continua sul worker."""


class JobFailed(GirderBidsError):
    """`log_tail`: ultime righe del log, fuori dal messaggio (che finisce in traceback e ticket)."""

    def __init__(self, job_id, job_status, message="", log_tail=""):
        detail = f": {message.rstrip('.')}" if message else ""
        super().__init__(f"Job {job_id} ended with status '{job_status}'{detail}. "
                         "See e.log_tail or run.log()")
        self.log_tail = log_tail
        self.job_id = job_id
        self.job_status = job_status


class BatchFailed(GirderBidsError):
    """`failed`: lista di {session ("sub-XX/ses-YY"), folderId, jobId, status, message}. Le etichette stanno
    solo in `failed`: il testo dell'eccezione (che finisce nei log) ha i soli id."""

    def __init__(self, batch_id, failed):
        ids = ", ".join(f"{t['jobId'] or 'folder ' + t['folderId']} ({t['status']})" for t in failed)
        super().__init__(f"Batch {batch_id}: {len(failed)} target(s) failed: {ids}. Sessions and reasons are in the .failed attribute")
        self.batch_id = batch_id
        self.failed = failed


TRANSIENT_STATUS = (500, 502, 503, 504)  # riavvii di MongoDB o del pod: il server torna da solo


_LABEL = re.compile(r"(?<![A-Za-z0-9])(sub|ses)[-_][A-Za-z0-9]+", re.IGNORECASE)


def redact(text):
    return _LABEL.sub(r"\1-***", str(text))


def _server_error(exc):
    """(messaggio oscurato, extra) dal corpo della risposta."""
    try:
        body = json.loads(exc.responseText)
        extra = body.get("extra")
        return redact(body["message"]), extra if isinstance(extra, dict) else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return "no message from the server", None


@contextlib.contextmanager
def translate(conflict=Conflict):
    """HttpError/errori di rete di girder_client -> eccezioni leggibili (senza URL, che puo' contenere nomi)."""
    try:
        yield
    except HttpError as e:
        message, extra = _server_error(e)
        if message.startswith("Unsupported tool"):
            cls = ToolNotAvailable
        else:
            cls = {401: PermissionDenied, 403: PermissionDenied, 404: NotFound, 409: conflict}.get(
                e.status, GirderBidsError)
        if e.status == 409 and (extra or {}).get("code") == "results_exist":
            cls = ResultsExist
        if e.status == 400 and (extra or {}).get("code") == "ambiguous":
            cls = AmbiguousInputs
        if e.status in TRANSIENT_STATUS:
            cls = GirderUnavailable
        error = cls(f"Girder returned {e.status}: {message}", status=e.status)
        error.extra = extra or {}
        raise error from None
    except requests.exceptions.SSLError as e:  # certificato sbagliato: un nuovo tentativo non lo sistema
        raise GirderBidsError(f"Communication with Girder failed ({type(e).__name__})") from None
    except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as e:
        raise GirderUnavailable(f"Communication with Girder failed ({type(e).__name__})") from None
    except requests.RequestException as e:
        raise GirderBidsError(f"Communication with Girder failed ({type(e).__name__})") from None
