"""Connessione, oggetti BIDS (dataset/soggetto/sessione) e catalogo dei tool."""
import os
import re

import girder_client

from .errors import (
    GirderBidsError,
    JobAlreadyActive,
    NotFound,
    ParameterError,
    PermissionDenied,
    ToolNotAvailable,
    redact,
    translate,
)
from .jobs import Validation, launch_batch, launch_run

_OBJECT_ID = re.compile(r"[0-9a-fA-F]{24}")


def connect(api_url=None, api_key=None, token=None):
    """`Hive` collegato a Girder. Credenziali: `token`, `api_key` o GIRDER_API_URL / GIRDER_API_KEY."""
    api_url = api_url or os.environ.get("GIRDER_API_URL")
    if not api_url:
        raise GirderBidsError("No Girder URL: pass api_url or set GIRDER_API_URL")
    gc = girder_client.GirderClient(apiUrl=api_url)
    if token:
        gc.setToken(token)
    else:
        api_key = api_key or os.environ.get("GIRDER_API_KEY")
        if not api_key:
            raise GirderBidsError("No credentials: pass api_key or token, or set GIRDER_API_KEY")
        try:
            with translate():
                gc.authenticate(apiKey=api_key)
        except GirderBidsError as e:
            raise PermissionDenied("Authentication with the API key failed", status=e.status) from None
    return Hive(gc)


class _Folder:
    """Cartella Girder con il suo documento (`doc`)."""

    def __init__(self, hive, doc):
        self.hive = hive
        self.doc = doc

    @property
    def id(self):
        return self.doc["_id"]

    def __repr__(self):
        return f"<{type(self).__name__} {self.id}>"

    def _child(self, cls, prefix, label, children=None):
        """Sottocartella `<prefix>-<label>`; l'etichetta vale con o senza prefisso."""
        wanted = re.sub(rf"^{prefix}[-_]", "", str(label), flags=re.IGNORECASE)
        for child in self._children(cls, prefix) if children is None else children:
            if child.label == wanted:
                return child
        raise NotFound(f"No such {prefix}- folder under folder {self.id}")

    def _children(self, cls, prefix):
        with translate():
            docs = list(self.hive.gc.listFolder(self.id, parentFolderType="folder"))
        pattern = re.compile(rf"{prefix}[-_][A-Za-z0-9]+", re.IGNORECASE)
        return [cls(self.hive, d) for d in docs if pattern.fullmatch(d["name"])]

    @property
    def label(self):
        """Etichetta BIDS senza prefisso (dal nome della cartella)."""
        return re.sub(r"^(sub|ses)[-_]", "", self.doc["name"], flags=re.IGNORECASE)


class Dataset(_Folder):
    def subject(self, label):
        return self._child(Subject, "sub", label)

    def subjects(self):
        return self._children(Subject, "sub")


class Subject(_Folder):
    def sessions(self):
        return self._children(Session, "ses")

    def session(self, label):
        sessions = self.sessions()
        if not sessions:
            raise NotFound(f"Folder {self.id} has no ses- folders: the server runs tools only on BIDS sessions")
        return self._child(Session, "ses", label, sessions)


class Session(_Folder):
    pass


class Tool:
    """Un tool del catalogo (manifest approvato): `run(sessione | soggetto | dataset, **parametri)`."""

    def __init__(self, hive, tool_id, manifest):
        self.hive = hive
        self.id = tool_id
        self.manifest = manifest
        self.params = manifest.get("params") or {}

    def __repr__(self):
        parts = []
        for name, spec in self.params.items():
            if spec["type"] == "enum":
                parts.append(f"{name}={'|'.join(spec['values'])}")
            else:
                limits = f" [{spec.get('min')}..{spec.get('max')}]" if "min" in spec else ""
                parts.append(f"{name}: {spec['type']}{limits}")
        return f"<Tool {self.id}: {self.manifest.get('description', '')} ({', '.join(parts)})>"

    def check_params(self, params):
        """Controllo lato client con i limiti del manifest, solo per errori chiari: decide il server."""
        out = {}
        for name, value in params.items():
            if value is None:
                continue
            spec = self.params.get(name)
            if spec is None:
                raise ParameterError(f"{self.id} has no parameter '{name}'. Parameters: {list(self.params)}")
            if spec["type"] == "enum" and value not in spec["values"]:
                raise ParameterError(f"{name} must be one of {spec['values']}")
            if spec["type"] == "integer":
                if type(value) is not int:
                    raise ParameterError(f"{name} must be an integer")
                if not spec["min"] <= value <= spec["max"]:
                    raise ParameterError(f"{name} must be between {spec['min']} and {spec['max']}")
            out[name] = value
        return out

    def run(self, target, *, force=False, skip_completed=True, **params):
        """`Session` -> `Run`; `Subject`/`Dataset` -> `Batch` sulle loro sessioni.

        `force` rilancia anche con un job attivo; `skip_completed` vale solo per il batch.
        """
        if (self.manifest.get("inputs") or {}).get("mode") == "dataset":
            raise ToolNotAvailable(f"{self.id} works on a whole dataset: use h.validate(dataset)")
        params = self.check_params(params)
        if isinstance(target, Session):
            return launch_run(self.hive, self.id, target, params, force)
        if isinstance(target, (Subject, Dataset)):
            return launch_batch(self.hive, self.id, target, params, force, skip_completed)
        raise TypeError("target must be a Session, Subject or Dataset")


class Hive:
    """Punto di ingresso. `gc` e' il GirderClient sottostante, per tutto cio' che qui non c'e'."""

    def __init__(self, gc):
        self.gc = gc
        self._catalog = None

    def tools(self, refresh=False):
        """{tool_id: Tool} dai manifest approvati (`GET bids_hive/tools`)."""
        if self._catalog is None or refresh:
            with translate():
                manifests = self.gc.get("bids_hive/tools")
            self._catalog = {t: Tool(self, t, m) for t, m in manifests.items()}
        return self._catalog

    def __getattr__(self, name):
        if name.startswith("_") or name == "gc":
            raise AttributeError(name)
        try:
            tools = self.tools()
        except GirderBidsError as e:  # deve restare un AttributeError: hasattr, completamento nei notebook
            raise ToolNotAvailable(f"Cannot load the tool catalog: {e}", status=e.status) from None
        for tool_id, tool in tools.items():
            if tool_id.replace("-", "_") == name:
                return tool
        raise ToolNotAvailable(
            f"No approved tool named '{name}'. Available: {[t.replace('-', '_') for t in tools]}")

    def __dir__(self):
        return [*super().__dir__(), *(t.replace("-", "_") for t in self._catalog or {})]

    def _folder(self, cls, ref):
        """Cartella da percorso Girder (`/collection/...`, `/user/...`) o id."""
        ref = str(ref)
        if ref.startswith("/"):
            try:
                with translate():
                    doc = self.gc.resourceLookup(ref)
            except PermissionDenied:
                raise
            except GirderBidsError as e:  # il messaggio del server ripete il percorso
                raise NotFound("No resource at the given path", status=e.status) from None
            if doc.get("_modelType") != "folder":
                raise NotFound("The path does not point to a folder")
        elif _OBJECT_ID.fullmatch(ref):
            with translate():
                doc = self.gc.getFolder(ref)
        else:
            raise NotFound(f"Expected a Girder path or folder id, got '{redact(ref)}'")
        return cls(self, doc)

    def dataset(self, ref):
        return self._folder(Dataset, ref)

    def subject(self, ref):
        return self._folder(Subject, ref)

    def session(self, ref):
        return self._folder(Session, ref)

    def datasets(self, **filters):
        """Dataset BIDS indicizzati e leggibili (`GET bids_import/datasets`): name, datasetType,
        bidsVersion, generatedBy, minParticipants, hasColumn."""
        with translate():
            docs = list(self.gc.listResource("bids_import/datasets", params=filters))
        return [Dataset(self, d) for d in docs]

    def validate(self, dataset, force=False):
        """Lancia bids-validator sull'intero dataset; ritorna una `Validation`."""
        with translate(conflict=JobAlreadyActive):
            out = self.gc.post(f"bids_import/dataset/{dataset.id}/validate", parameters={"force": force})
        return Validation(self, dataset.id, out["job_id"])

