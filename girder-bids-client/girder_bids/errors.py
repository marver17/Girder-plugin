"""Eccezioni del client. Nei messaggi solo id e codici: le etichette sub-/ses- del server sono oscurate."""
import contextlib
import json
import re

import requests
from girder_client import HttpError


class GirderBidsError(Exception):
    """Base di tutti gli errori del client; `status` e' il codice HTTP, se c'e'."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class PermissionDenied(GirderBidsError):
    pass


class NotFound(GirderBidsError):
    pass


class Conflict(GirderBidsError):
    pass


class JobAlreadyActive(Conflict):
    """`job_id` e' il job attivo, se lo stato del bersaglio lo dice: `h.job(e.job_id)` lo riaggancia."""

    job_id = None


class ToolNotAvailable(GirderBidsError, AttributeError):
    """Tool senza manifest approvato o non lanciabile (AttributeError: `hasattr(h, tool)` funziona)."""


class ParameterError(GirderBidsError, ValueError):
    pass


class ResultsNotAvailable(GirderBidsError):
    pass


class WaitTimeout(GirderBidsError, TimeoutError):
    """Attesa scaduta: il job continua sul worker."""


class JobFailed(GirderBidsError):
    """`log_tail`: ultime righe del log, fuori dal messaggio (che finisce in traceback e ticket)."""

    def __init__(self, job_id, job_status, message="", log_tail=""):
        detail = f": {message}" if message else ""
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


_LABEL = re.compile(r"(?<![A-Za-z0-9])(sub|ses)[-_][A-Za-z0-9]+", re.IGNORECASE)


def redact(text):
    return _LABEL.sub(r"\1-***", str(text))


def _server_message(exc):
    try:
        return redact(json.loads(exc.responseText)["message"])
    except (ValueError, KeyError, TypeError):
        return "no message from the server"


@contextlib.contextmanager
def translate(conflict=Conflict):
    """HttpError/errori di rete di girder_client -> eccezioni leggibili (senza URL, che puo' contenere nomi)."""
    try:
        yield
    except HttpError as e:
        message = _server_message(e)
        if message.startswith("Unsupported tool"):
            cls = ToolNotAvailable
        else:
            cls = {401: PermissionDenied, 403: PermissionDenied, 404: NotFound, 409: conflict}.get(
                e.status, GirderBidsError)
        raise cls(f"Girder returned {e.status}: {message}", status=e.status) from None
    except requests.RequestException as e:
        raise GirderBidsError(f"Communication with Girder failed ({type(e).__name__})") from None
