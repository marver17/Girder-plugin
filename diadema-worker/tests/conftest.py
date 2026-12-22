"""Girder finto a livello HTTP (`responses`): il worker usa il vero GirderClient."""

import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
import responses

API = "http://girder.test/api/v1"
SESSION, JOB_TOKEN, DATA_TOKEN = "tok-session", "tok-job", "tok-data"
QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = 1, 2, 3, 4, 5


class FakeGirder:
    """Stato minimo: coda di risposte al claim e job con stato visto dai PUT/GET."""

    def __init__(self, rsps):
        self.claims = []  # richieste di claim ricevute: {"caps": [...], "token": ...}
        self.puts = []  # PUT /job/:id: {"id", "token", "params"}
        self.gets = []  # GET /job/:id: {"id", "token"}
        self.data_calls = []  # token usato su GET /item/...
        self.queue = []  # job da consegnare, in ordine
        self.claim_errors = []  # eccezioni/stati da usare prima di rispondere ai claim
        self.status = {}  # job id -> stato lato server
        self.lease_renewals = []  # job id: PUT che in girder_jobs rinnovano la lease
        self.put_400 = set()  # job id per cui il PUT di stato risponde 400
        self.put_401 = set()  # job id per cui il job token e' stato revocato
        self.api_key_posts = []
        self.rsps = rsps
        self.files = {}  # file id -> contenuto (bytes) servito da GET /file/:id/download
        self.download_status = {}  # file id -> codice HTTP di errore al download
        self.downloads = []  # {"id", "token"} per ogni download
        self.derivatives = []  # POST .../derivative: {"job", "token", "name", "datatype", "body", ...}
        self.derivative_status = {}  # job id -> codice HTTP di errore (es. 401/409)
        self.results_posts = []  # POST .../results: {"job", "token", "text", "payload"}
        self.results_status = {}  # job id -> codice HTTP di errore
        self.cancel_on_409 = set()  # job id: un 409 su derivative/results lo porta a CANCELED
        self.events = []  # sequenza ordinata: ("derivative", job), ("results", job), ("status", job, n)
        rsps.add_callback(responses.POST, API + "/api_key/token", self._token)
        rsps.add_callback(responses.POST, API + "/diadema_pipeline/job/claim", self._claim)
        rsps.add_callback(responses.PUT, re.compile(API + r"/job/[^/?]+"), self._put)
        rsps.add_callback(responses.GET, re.compile(API + r"/job/[^/?]+"), self._get)
        rsps.add_callback(responses.GET, re.compile(API + r"/item/[^/?]+"), self._item)
        rsps.add_callback(responses.GET, re.compile(API + r"/file/[^/?]+(\?.*)?$"), self._file_meta)
        rsps.add_callback(responses.GET, re.compile(API + r"/file/[^/?]+/download"), self._download)
        rsps.add_callback(responses.POST, re.compile(API + r"/diadema_pipeline/job/[^/?]+/derivative"),
                          self._derivative)
        rsps.add_callback(responses.POST, re.compile(API + r"/diadema_pipeline/job/[^/?]+/results"),
                          self._results)

    @staticmethod
    def _params(request):
        p = {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}
        body = request.body
        if isinstance(body, bytes):
            body = body.decode()
        if isinstance(body, str) and body:
            p.update({k: v[0] for k, v in parse_qs(body).items()})
        return p

    def _token(self, request):
        self.api_key_posts.append(self._params(request).get("key"))
        return 200, {}, json.dumps({"user": {"_id": "u"}, "authToken": {"token": SESSION}})

    def add_job(self, job_id, tool_id, caps=(), **kwargs):
        job = {
            "_id": job_id, "status": RUNNING, "type": "diadema", "diademaCaps": list(caps),
            "diademaAttempts": 1, "kwargs": {"tool_id": tool_id, "folder_id": "f" * 24, **kwargs},
        }
        self.queue.append({"job": job, "jobToken": f"{JOB_TOKEN}-{job_id}",
                           "dataToken": f"{DATA_TOKEN}-{job_id}", "leaseSeconds": 300})
        self.status[job_id] = RUNNING

    def _claim(self, request):
        self.claims.append({"caps": json.loads(self._params(request)["caps"]),
                            "token": request.headers.get("Girder-Token")})
        if self.claim_errors:
            err = self.claim_errors.pop(0)
            if isinstance(err, Exception):
                raise err
            return err, {}, json.dumps({"message": "errore"})
        body = self.queue.pop(0) if self.queue else {"job": None}
        return 200, {}, json.dumps(body)

    @staticmethod
    def _job_id(request):
        return urlparse(request.url).path.rsplit("/", 1)[1]

    def _put(self, request):
        jid, params = self._job_id(request), self._params(request)
        self.puts.append({"id": jid, "token": request.headers.get("Girder-Token"), "params": params})
        if jid in self.put_401:
            return 401, {}, json.dumps({"message": "Invalid token"})
        if jid in self.put_400 and "status" in params:
            return 400, {}, json.dumps({"message": "Invalid transition"})
        if "status" in params:
            self.events.append(("status", jid, int(params["status"])))
        if any(k in ("status", "log") or k.startswith("progress") for k in params):
            self.lease_renewals.append(jid)
        if "status" in params and self.status.get(jid) != CANCELED:
            self.status[jid] = int(params["status"])
        return 200, {}, json.dumps({"_id": jid, "status": self.status[jid]})

    def _get(self, request):
        jid = self._job_id(request)
        self.gets.append({"id": jid, "token": request.headers.get("Girder-Token")})
        if jid in self.put_401:
            return 401, {}, json.dumps({"message": "Invalid token"})
        return 200, {}, json.dumps({"_id": jid, "status": self.status[jid]})

    def _item(self, request):
        self.data_calls.append(request.headers.get("Girder-Token"))
        return 200, {}, json.dumps({"_id": "i"})

    @staticmethod
    def _raw_body(request):
        body = request.body
        if body is None:
            return b""
        if hasattr(body, "read"):
            body = body.read()
        elif not isinstance(body, (bytes, str)):
            body = b"".join(body)
        return body.encode() if isinstance(body, str) else body

    def _file_meta(self, request):
        """GirderClient.downloadFile legge prima i metadati del file."""
        fid = urlparse(request.url).path.rsplit("/", 1)[1]
        return 200, {}, json.dumps({"_id": fid, "name": "sintetico.nii.gz", "created": "2026-01-01T00:00:00",
                                    "size": len(self.files.get(fid, b""))})

    def _download(self, request):
        fid = urlparse(request.url).path.rsplit("/", 2)[1]
        self.downloads.append({"id": fid, "token": request.headers.get("Girder-Token")})
        if fid in self.download_status:
            return self.download_status[fid], {}, json.dumps({"message": "errore"})
        return 200, {"Content-Type": "application/octet-stream"}, self.files[fid]

    @staticmethod
    def _post_job_id(request):
        return urlparse(request.url).path.split("/")[-2]

    def _derivative(self, request):
        jid, q = self._post_job_id(request), self._params(request)
        body = self._raw_body(request)
        self.events.append(("derivative", jid))
        self.derivatives.append({
            "job": jid, "token": request.headers.get("Girder-Token"), "name": q.get("name"),
            "datatype": q.get("datatype"), "body": body,
            "content_length": request.headers.get("Content-Length"),
            "content_type": request.headers.get("Content-Type")})
        if jid in self.derivative_status:
            if self.derivative_status[jid] == 409 and jid in self.cancel_on_409:
                self.status[jid] = CANCELED
            return self.derivative_status[jid], {}, json.dumps({"message": "errore"})
        return 200, {}, json.dumps({"item_id": f"{len(self.derivatives):024x}"})

    def _results(self, request):
        jid = self._post_job_id(request)
        text = self._raw_body(request).decode()
        self.events.append(("results", jid))
        self.results_posts.append({"job": jid, "token": request.headers.get("Girder-Token"),
                                   "text": text, "payload": json.loads(text)})
        if jid in self.results_status:
            if self.results_status[jid] == 409 and jid in self.cancel_on_409:
                self.status[jid] = CANCELED
            return self.results_status[jid], {}, json.dumps({"message": "errore"})
        return 200, {}, json.dumps({"ok": True})

    def urls(self):
        """URL di tutte le richieste ricevute, in ordine."""
        return [c.request.url for c in self.rsps.calls]

    # helper per i test
    def cancel(self, jid, revoke_job_token=False):
        self.status[jid] = CANCELED
        if revoke_job_token:
            self.put_401.add(jid)

    def final_statuses(self, jid):
        """Stati finali (SUCCESS/ERROR) inviati con PUT per il job."""
        return [int(p["params"]["status"]) for p in self.puts
                if p["id"] == jid and int(p["params"].get("status", 0)) in (SUCCESS, ERROR)]

    def put_text(self):
        """Tutto cio' che e' stato scritto nei PUT, per cercare dati sensibili."""
        return json.dumps([p["params"] for p in self.puts])


@pytest.fixture
def girder():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield FakeGirder(rsps)


class Clock:
    """Orologio e sleep finti: lo sleep fa avanzare il tempo, nessuna attesa reale."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GIRDER_API_URL", API)
    monkeypatch.setenv("GIRDER_API_KEY", "chiave-sintetica")
    monkeypatch.setenv("WORKER_CAPS", "fake")
    return monkeypatch


@pytest.fixture
def run_worker(girder, clock, env):
    """Esegue `diadema_worker.main`; di default si ferma dopo i job in coda (`--max-tasks`)."""
    import diadema_worker

    def _run(*argv):
        return diadema_worker.main(list(argv), sleep=clock.sleep, clock=clock.time)

    return _run


@pytest.fixture
def registry():
    """Registro dei task isolato: ripristinato a fine test."""
    import diadema_worker

    saved = dict(diadema_worker.TASKS)
    diadema_worker.TASKS.clear()
    yield diadema_worker.TASKS
    diadema_worker.TASKS.clear()
    diadema_worker.TASKS.update(saved)
