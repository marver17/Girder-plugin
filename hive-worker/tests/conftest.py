"""Girder finto a livello HTTP (`responses`): il worker usa il vero GirderClient."""

import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
import responses

from hive_worker import limits


@pytest.fixture(autouse=True)
def unknown_limits(monkeypatch):
    """Test indipendenti dalla macchina: limiti del contenitore ignoti salvo dove un test li imposta."""
    monkeypatch.setattr(limits, "cpus", lambda root=None: None)
    monkeypatch.setattr(limits, "memory_gb", lambda root=None: None)
    monkeypatch.setattr(limits, "CGROUP", "/nonexistent")  # memoria, picco e oom_kill del cgroup

API = "http://girder.test/api/v1"
SESSION, JOB_TOKEN = "tok-session", "tok-job"
QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = 1, 2, 3, 4, 5


class FakeGirder:
    """Stato minimo: job da consegnare (in coda) e job con stato visto dai PUT/GET."""

    def __init__(self, rsps):
        self.puts = []  # PUT /job/:id: {"id", "token", "params"}
        self.put_queries = []  # query string dei PUT: deve restare vuota (log nel corpo)
        self.gets = []  # GET /job/:id: {"id", "token"}
        self.queue = []  # job da consegnare, in ordine
        self.status = {}  # job id -> stato lato server
        self.lease_renewals = []  # job id: PUT che in girder_jobs rinnovano la lease
        self.put_400 = set()  # job id per cui il PUT di stato risponde 400
        self.put_401 = set()  # job id per cui il job token e' stato revocato
        self.rsps = rsps
        self.files = {}  # file id -> contenuto (bytes) servito da GET /file/:id/download
        self.download_status = {}  # file id -> codice HTTP di errore al download
        self.downloads = []  # {"id", "token"} per ogni download
        self.releases = []  # {"job", "token"}
        self.derivatives = []  # POST .../derivative: {"job", "token", "name", "datatype", "body", ...}
        self.derivative_status = {}  # job id -> codice HTTP di errore (es. 401/409)
        self.results_posts = []  # POST .../results: {"job", "token", "text", "payload"}
        self.results_status = {}  # job id -> codice HTTP di errore
        self.cancel_on_409 = set()  # job id: un 409 su derivative/results lo porta a CANCELED
        self.events = []  # sequenza ordinata: ("derivative", job), ("results", job), ("status", job, n)
        rsps.add_callback(responses.PUT, re.compile(API + r"/job/[^/?]+"), self._put)
        rsps.add_callback(responses.GET, re.compile(API + r"/job/[^/?]+"), self._get)
        rsps.add_callback(responses.GET, re.compile(API + r"/bids_hive/job/[^/?]+/file/[^/?]+"), self._download)
        rsps.add_callback(responses.POST, re.compile(API + r"/bids_hive/job/[^/?]+/release"), self._release)
        rsps.add_callback(responses.POST, re.compile(API + r"/bids_hive/job/[^/?]+/derivative"),
                          self._derivative)
        rsps.add_callback(responses.POST, re.compile(API + r"/bids_hive/job/[^/?]+/results"),
                          self._results)

    @staticmethod
    def _params(request):
        p = {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}
        # solo i form: il corpo di un derivato e' binario
        body = request.body if "urlencoded" in request.headers.get("Content-Type", "") else None
        if isinstance(body, bytes):
            body = body.decode()
        if isinstance(body, str) and body:
            p.update({k: v[0] for k, v in parse_qs(body).items()})
        return p

    def add_job(self, job_id, tool_id, caps=(), **kwargs):
        job = {
            "_id": job_id, "status": RUNNING, "type": "diadema", "diademaCaps": list(caps),
            "diademaAttempts": 1, "kwargs": {"tool_id": tool_id, "folder_id": "f" * 24, **kwargs},
        }
        self.queue.append({"job": job, "jobToken": f"{JOB_TOKEN}-{job_id}",
                           "leaseSeconds": 300})
        self.status[job_id] = RUNNING

    @staticmethod
    def _job_id(request):
        return urlparse(request.url).path.rsplit("/", 1)[1]

    def _put(self, request):
        jid, params = self._job_id(request), self._params(request)
        self.put_queries.append(urlparse(request.url).query)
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

    def _download(self, request):
        fid = urlparse(request.url).path.rsplit("/", 1)[1]
        self.downloads.append({"id": fid, "token": request.headers.get("Girder-Token")})
        if fid in self.download_status:
            return self.download_status[fid], {}, json.dumps({"message": "errore"})
        return 200, {"Content-Type": "application/octet-stream"}, self.files[fid]

    def _release(self, request):
        jid = self._post_job_id(request)
        self.releases.append({"job": jid, "token": request.headers.get("Girder-Token")})
        self.status[jid] = QUEUED
        return 200, {}, "{}"

    @staticmethod
    def _post_job_id(request):
        return urlparse(request.url).path.split("/")[-2]

    def _derivative(self, request):
        jid, q = self._post_job_id(request), self._params(request)
        body = self._raw_body(request)
        self.events.append(("derivative", jid))
        self.derivatives.append({
            "job": jid, "token": request.headers.get("Girder-Token"), "name": q.get("name"),
            "datatype": q.get("datatype"), "path": q.get("path"), "body": body,
            "toolVersion": q.get("toolVersion"),
            "content_length": request.headers.get("Content-Length"),
            "content_type": request.headers.get("Content-Type"),
            "transfer_encoding": request.headers.get("Transfer-Encoding")})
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
    monkeypatch.setenv("WORKER_SECRET", "s" * 40)
    return monkeypatch


@pytest.fixture
def run_worker(girder, env):
    """Esegue in ordine i job in coda come li consegnerebbe Girder (`POST /jobs` -> `_handle`)."""
    import hive_worker

    def _run(*argv):
        while girder.queue:
            hive_worker._handle(API, girder.queue.pop(0))
        return 0

    return _run


@pytest.fixture
def registry():
    """Registro dei task isolato: ripristinato a fine test."""
    import hive_worker

    saved = dict(hive_worker.TASKS)
    hive_worker.TASKS.clear()
    yield hive_worker.TASKS
    hive_worker.TASKS.clear()
    hive_worker.TASKS.update(saved)
