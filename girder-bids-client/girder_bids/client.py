"""Connessione, oggetti BIDS (dataset/soggetto/sessione) e catalogo dei tool."""
import atexit
import difflib
import math
import os
import re

import girder_client

from .download import download_pipeline, pick_pipeline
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
from .history import history
from .jobs import (
    Batch,
    DatasetRun,
    Run,
    Validation,
    already_active,
    bids_path,
    job_tool,
    launch_batch,
    launch_dataset,
    launch_run,
)
from .upload import upload

_OBJECT_ID = re.compile(r"[0-9a-fA-F]{24}")
# come DATATYPES di bids_hive/bids.py
_DATATYPES = ("anat", "func", "dwi", "fmap", "perf", "pet")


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
                # come authenticate(apiKey=), ma la chiave va nel corpo e non nella query: non finisce nei log HTTP
                gc.setToken(gc.post("api_key/token", data={"key": api_key})["authToken"]["token"])
        except GirderBidsError as e:
            raise PermissionDenied("Authentication with the API key failed", status=e.status) from None
    return Hive(gc)


class _Folder:
    """Cartella Girder con il suo documento (`doc`)."""

    def __init__(self, hive, doc):
        self.hive = hive
        self.doc = doc
        self._path = None

    @property
    def id(self):
        return self.doc["_id"]

    def __repr__(self):
        self._path = self._path or bids_path(self.hive, doc=self.doc)
        return f"<{type(self).__name__} {self._path} id={self.id}>"

    def history(self, tool=None, limit=50):
        """Job di tutti gli utenti su questa cartella e le sue sottocartelle leggibili, dal piu' recente (al
        massimo `limit`, fino a 500): dizionari con job_id, tool, status, created, user, session, params,
        version, superseded_by, batch_id."""
        return history(self, tool, limit)

    def _child(self, cls, prefix, label, children=None):
        """Sottocartella `<prefix>-<label>`; l'etichetta vale con o senza il prefisso col trattino."""
        wanted = re.sub(rf"^{prefix}-", "", str(label), flags=re.IGNORECASE)
        for child in self._children(cls, prefix) if children is None else children:
            if child.label == wanted:
                return child
        raise NotFound(f"No such {prefix}- folder under folder {self.id}")

    def _children(self, cls, prefix):
        with translate():
            docs = list(self.hive.gc.listFolder(self.id, parentFolderType="folder"))
        pattern = re.compile(rf"{prefix}-[A-Za-z0-9]+", re.IGNORECASE)
        return [cls(self.hive, d) for d in docs if pattern.fullmatch(d["name"])]

    @property
    def label(self):
        """Etichetta BIDS senza prefisso (dal nome della cartella)."""
        return re.sub(r"^(sub|ses)-", "", self.doc["name"], flags=re.IGNORECASE)


class Dataset(_Folder):
    @property
    def name(self):
        """Nome della cartella del dataset."""
        return self.doc["name"]

    def subject(self, label):
        return self._child(Subject, "sub", label)

    def subjects(self):
        return self._children(Subject, "sub")

    def units(self):
        """Unita' su cui lanciare i tool: le sessioni, e i soggetti senza sessioni (`Subject.units()`)."""
        return [u for sub in self.subjects() for u in sub.units()]

    def download_derivatives(self, tool, dest, variant=None):
        """Tutta `derivatives/<tool>-<variant>/` (senza `variant`: l'unica presente) del dataset in `dest`, con lo stesso layout. Ritorna i percorsi.
        Per mriqc-group, che scrive dentro quelli di MRIQC, e' `derivatives/mriqc/`."""
        tool = self.hive._tool_id(tool)
        found = self.hive.tools().get(tool)
        tool = (found and (found.manifest.get("inputs") or {}).get("derivative")) or tool
        pipeline = pick_pipeline(self.hive.gc, self.id, "folder", tool, variant)
        with translate():
            return download_pipeline(self.hive.gc, self.id, "folder", pipeline, dest)


class Subject(_Folder):
    def sessions(self):
        return self._children(Session, "ses")

    def units(self):
        """Le sessioni; senza ses- ma con cartelle di datatype (anat/, func/...) il soggetto stesso, come `Session`."""
        sessions = self.sessions()
        if sessions:
            return sessions
        with translate():
            folders = list(self.hive.gc.listFolder(self.id, parentFolderType="folder"))
        return [Session(self.hive, self.doc)] if any(f["name"] in _DATATYPES for f in folders) else []

    def session(self, label):
        sessions = self.sessions()
        if not sessions:
            raise NotFound(f"Folder {self.id} has no ses- folders: for a subject without sessions use "
                           "subject.units()")
        return self._child(Session, "ses", label, sessions)


class Session(_Folder):
    """Unita' di acquisizione: una cartella ses-, oppure la sub- di un soggetto senza sessioni."""

    @property
    def label(self):
        """Etichetta di sessione, o None se l'unita' e' un soggetto."""
        return super().label if self.doc["name"].lower().startswith("ses-") else None

    def _state(self):
        with translate():
            return self.hive.gc.get(f"bids_hive/session/{self.id}/results").get("diadema") or {}

    def runs(self):
        """L'ultimo job di ogni tool su questa sessione, come `Run` (anche lanciati altrove)."""
        return [Run(self.hive, tool, self.id, state["job_id"])
                for tool, state in self._state().items() if state.get("job_id")]

    def run_of(self, tool):
        """La `Run` dell'ultimo job di `tool` (es. "mriqc", "recon_all") su questa sessione."""
        wanted = self.hive._tool_id(tool)
        for run in self.runs():
            if run.tool == wanted:
                return run
        raise NotFound(f"No {wanted} job on session folder {self.id}")


def _attr(name):
    """Id di suite o nome di comando come attributo Python (antsBrainExtraction.sh -> antsBrainExtraction_sh)."""
    return re.sub(r"[-.]", "_", name)


class Suite:
    """I comandi di una suite (campo `suite` dei manifest): `h.<suite>.<Comando>.run(sessione, ...)`.
    Un nome che comincia con una cifra o con @ si prende con `getattr(h.<suite>, "3dSkullStrip")`."""

    def __init__(self, info):
        self.id = info["id"]
        self.title = info.get("title") or info["id"]
        self.commands = {}  # nome Python del comando -> Tool

    def __getattr__(self, name):
        commands = self.__dict__.get("commands", {})
        if name in commands:
            return commands[name]
        raise ToolNotAvailable(f"No command '{name}' in {self.__dict__.get('id')}. Available: {sorted(commands)}")

    def __dir__(self):
        return [*super().__dir__(), *self.commands]

    def __repr__(self):
        lines = [f"<Suite {self.id}: {self.title}>"]
        lines += [f"  {name:<28} {tool.manifest.get('description') or ''}" for name, tool in self.commands.items()]
        return "\n".join(lines)


class Tool:
    """Un tool del catalogo (manifest approvato): `run(sessione | soggetto | dataset, **parametri)`.

    Se il manifest ha `cli`, lo stesso lancio si chiama col nome del comando: `h.freesurfer.recon_all(...)`.
    I parametri si passano col nome Python del manifest; `usage()` mostra accanto il flag CLI.
    """

    def __init__(self, hive, tool_id, manifest):
        self.hive = hive
        self.id = tool_id
        self.manifest = manifest
        self._specs = manifest.get("params") or {}
        # inputs.mode roles (es. recon-all): {ruolo: {modalities, min, max, flag, after?}}
        self._roles = (manifest.get("inputs") or {}).get("roles") or {}
        self.cli = manifest.get("cli")
        self._method = re.sub(r"[-.]", "_", self.cli) if self.cli else None

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name != self.__dict__.get("_method"):
            # suite con lo stesso nome di questo tool (es. freesurfer): h.<tool>.<altro comando>
            suite = self.hive.suites().get(_attr(self.__dict__.get("id", "")))
            if suite:
                return getattr(suite, name)
            raise AttributeError(name)

        def command(target, /, *, force=False, skip_completed=True, variant=None, replace=False, **params):
            return self.run(target, force=force, skip_completed=skip_completed, variant=variant,
                            replace=replace, **params)

        command.__name__ = command.__qualname__ = name
        command.__doc__ = self._usage()  # help(h.<tool>.<comando>) fa da --help
        return command

    def _siblings(self):
        """Comandi della suite con lo stesso nome di questo tool (es. freesurfer), raggiungibili da h.<tool>."""
        suite = self.hive.suites().get(_attr(self.id))
        return suite.commands if suite else {}

    def __dir__(self):
        return list({*super().__dir__(), *([self._method] if self._method else []), *self._siblings()})

    def __repr__(self):
        parts = []
        for name, spec in self._specs.items():
            if spec["type"] == "enum":
                parts.append(f"{name}={'|'.join(spec['values'])}")
            else:
                limits = f" [{spec.get('min')}..{spec.get('max')}]" if "min" in spec else ""
                parts.append(f"{name}: {spec['type']}{limits}")
        more = [name for name, tool in self._siblings().items() if tool is not self]
        commands = f"; suite commands: {', '.join(more)}" if more else ""
        return f"<Tool {self.id}: {self.manifest.get('description', '')} ({', '.join(parts)}){commands}>"

    def params(self):
        """{nome Python: specifica del manifest} (type, default, min/max, values/allowed, flag, hint)."""
        return {name: dict(spec) for name, spec in self._specs.items()}

    def usage(self):
        """Stampa i parametri come un `--help`."""
        print(self._usage())

    def _dataset_level(self):
        return (self.manifest.get("level") == "dataset"
                or (self.manifest.get("inputs") or {}).get("mode") == "dataset")

    def _usage(self, cli=False):
        """Testo di `usage()`; `cli=True` per `girder-bids tools TOOL` (opzioni della riga di comando)."""
        suite = self.manifest.get("suite")
        if suite:
            owner, command = f"h.{_attr(suite['id'])}", _attr(self.cli or self.id)
            call = f"{owner}.{command}.run" if command.isidentifier() else f'getattr({owner}, "{command}").run'
        else:
            call = f"h.{self.id.replace('-', '_')}.run"
        if cli:
            options = "[--force] [--variant NAME]" if self._dataset_level() else \
                "[--force] [--no-skip-completed] [--variant NAME] [--replace]"
            usage = f"usage: girder-bids run {self.id} TARGET {options} [--wait] [parameters]"
            columns = "parameters (option, tool flag, type, default, accepted values):"
        elif self._dataset_level():
            usage = f"usage: {call}(dataset, force=False, variant=None, **params)"
            columns = "parameters (Python name, CLI flag, type, default, accepted values):"
        else:
            usage = (f"usage: {call}(session | subject | dataset, force=False, skip_completed=True, variant=None, "
                     "replace=False, **params)")
            columns = "parameters (Python name, CLI flag, type, default, accepted values):"
        lines = [f"{self.cli or self.id}: {self.manifest.get('description') or ''}", usage, "", columns]
        for name, spec in self._specs.items():
            if "values" in spec or "allowed" in spec:
                accepted = ", ".join(map(str, spec.get("values") or spec.get("allowed")))
                accepted = f"list of: {accepted}" if spec["type"] == "flags" else accepted
                accepted = f"one or a list of: {accepted}" if spec.get("multiple") else accepted
            elif "min" in spec or "max" in spec:
                accepted = f"{spec.get('min', '')}..{spec.get('max', '')}"
            else:
                accepted = "True, False" if spec["type"] == "boolean" else ""
            default = spec.get("default", "optional" if spec.get("optional") else "-")
            if cli:
                name = f"--{name}" + (f"/--no-{name}" if spec["type"] == "boolean" else "")
            lines.append(f"  {name:<14} {spec.get('flag') or '-':<12} {spec['type']:<8} {default!s:<10} {accepted}")
            text = " ".join(t for t in (spec.get("label"), spec.get("hint")) if t)
            if text:
                lines.append(f"      {text}")
        if self._roles:
            option = "--selection" if cli else "selection"
            lines += ["", f"{option}: all, highest-run, acq:<label>, modality:<suffix> (comma-separated), "
                          "when several images fit one input"]
            lines += ["", "input files (optional; default: the server picks them by modality):"]
            for role, spec in self._roles.items():
                many = f"one id or a list of up to {spec['max']}" if spec.get("max", 1) > 1 else "one id"
                role = f"--{role}" if cli else role
                many += "" if spec.get("min") else ", or none"
                lines.append(f"  {role:<14} {spec['flag']:<12} {'/'.join(spec['modalities'])} file or item: {many}")
        return "\n".join(lines)

    def _unknown(self, name):
        """Errore per un parametro sconosciuto, con il nome Python piu' probabile."""
        wanted = name.lstrip("-").lower()
        if not wanted:  # "--" o "--=x"
            return ParameterError(f"{self.id}: empty parameter name. Parameters: {list(self._specs)}")
        hint = ""
        for known, spec in self._specs.items():
            if (spec.get("flag") or "").lstrip("-").lower() == wanted:
                hint = f" The CLI flag {spec['flag']} is the parameter '{known}'."
            for flag in spec.get("allowed") or ():
                if flag.lstrip("-").lower() == wanted:
                    hint = f" Pass it as {known}=['{flag}']."
            for flag in spec["values"] if spec.get("as_flag") else ():
                if flag.lstrip("-").lower() == wanted:
                    hint = f" Pass it as {known}='{flag}'."
        if not hint:
            close = difflib.get_close_matches(wanted.replace("-", "_"), [*self._specs, *self._roles], n=1)
            hint = f" Did you mean '{close[0]}'?" if close else ""
        return ParameterError(f"{self.id} has no parameter '{name}'.{hint} Parameters: {list(self._specs)}")

    def check_params(self, params):
        """Controllo lato client con i limiti del manifest, solo per errori chiari: decide il server."""
        out = {}
        for name, value in params.items():
            if value is None:
                continue
            spec = self._specs.get(name)
            if spec is None:
                raise self._unknown(name)
            kind = spec["type"]
            if kind == "enum":
                many = spec.get("multiple") and isinstance(value, (list, tuple))
                if any(v not in spec["values"] for v in (value if many else [value])):
                    raise ParameterError(f"{name} must be one of {spec['values']}")
                value = list(value) if many else value
            if kind == "boolean" and type(value) is not bool:
                raise ParameterError(f"{name} must be True or False")
            if kind in ("integer", "float"):
                if type(value) not in ((int,) if kind == "integer" else (int, float)):
                    raise ParameterError(f"{name} must be {'an integer' if kind == 'integer' else 'a number'}")
                low, high = spec.get("min", -math.inf), spec.get("max", math.inf)
                if not (math.isfinite(value) and low <= value <= high):
                    raise ParameterError(f"{name} must be between {low} and {high}")
            if kind == "flags":
                if not isinstance(value, (list, tuple)):
                    raise ParameterError(f"{name} must be a list, e.g. {name}={spec['allowed'][:1]}")
                for flag in value:
                    if flag not in spec["allowed"]:
                        close = difflib.get_close_matches(str(flag), spec["allowed"], n=1)
                        hint = f" Did you mean '{close[0]}'?" if close else ""
                        raise ParameterError(f"{name}: '{flag}' is not allowed.{hint} Allowed: {spec['allowed']}")
                value = list(value)
            out[name] = value
        return out

    def command(self, params, files=None):
        """Riga di comando equivalente, solo indicativa: segnaposto al posto di soggetto e file, niente percorsi.
        `files`: {ruolo: [id]} scelti dall'utente."""
        files = files or {}
        specs = {n: s for n, s in self._specs.items() if n != "timeout"}  # limite del job, non un'opzione
        # se il manifest ha argomenti a flag, in argv vanno solo quelli (keep_subject_dir non e' di recon-all)
        flagged = {n: s for n, s in specs.items() if "flag" in s or s.get("as_flag") or s["type"] == "flags"}
        args = []
        for name, spec in (flagged or specs).items():
            value = params.get(name, spec.get("default"))
            if value is None:
                continue
            if not flagged:  # non si sa come il worker li passi: solo quelli chiesti dall'utente
                args += [f"{name}={value}"] if name in params else []
            elif spec["type"] == "flags":
                args += [f for f in value if f not in args]
            elif spec.get("as_flag"):
                args.append(value)
            elif spec["type"] == "boolean":
                args += [spec["flag"]] if value else []
            else:
                args += [spec["flag"], str(value)]
        words = [self.cli or self.id]
        if self._roles:
            words += ["-s", "<subject>"]
            resume = self.manifest["inputs"].get("resume") or {}
            resuming = bool(set(args) & set(resume.get("flags") or ()))
            # come il server: scelta a mano la T2 (o la FLAIR), l'altra non si usa per la superficie piale
            pial_chosen = any(spec.get("after") and files.get(role, ["none"]) != ["none"]
                              for role, spec in self._roles.items())
            for role, spec in self._roles.items():
                if files.get(role) == ["none"]:
                    continue
                if pial_chosen and spec.get("after") and not files.get(role):
                    continue
                if resuming and role in (resume.get("skip_roles") or ()):
                    continue
                count = len(files.get(role, ()))
                part = [spec["flag"], f"<{spec['modalities'][0]}>"] * max(count, 1)
                part += [spec["after"]] if spec.get("after") else []
                # ruolo facoltativo non scelto: c'e' solo se la sessione ha il file
                words += part if count or spec.get("min") else [f"[{' '.join(part)}]"]
        return " ".join(words + args)

    def _role_files(self, params):
        """Toglie da `params` i file per ruolo (`t1w=`, `t2w=`...) e li risolve in id file."""
        files = {}
        for role, spec in self._roles.items():
            value = params.pop(role, None)
            if value is None:
                continue
            if value == "none" and not spec.get("min"):  # ruolo facoltativo lasciato vuoto di proposito
                files[role] = [value]
                continue
            refs = list(value) if isinstance(value, (list, tuple)) else [value]
            if not 1 <= len(refs) <= spec.get("max", 1):
                raise ParameterError(f"{role} takes from 1 to {spec.get('max', 1)} file(s)")
            files[role] = [self._file_id(role, ref) for ref in refs]
        return files

    def _file_id(self, role, ref):
        """Id file da un id (di file o di item) o da un documento Girder."""
        ref = ref.get("_id") if isinstance(ref, dict) else ref
        if not isinstance(ref, str) or not _OBJECT_ID.fullmatch(ref):
            raise ParameterError(f"{role}: pass a Girder file or item id")
        try:
            with translate():
                item = self.hive.gc.getItem(ref)
        except GirderBidsError as e:
            if e.status != 400:  # 400 "invalid item id": e' l'id di un file
                raise
            return ref
        with translate():
            nifti = [f["_id"] for f in self.hive.gc.listFile(item["_id"])
                     if f["name"].lower().endswith((".nii", ".nii.gz"))]
        if len(nifti) != 1:
            raise ParameterError(f"{role}: item {ref} does not have exactly one NIfTI file, pass the file id")
        return nifti[0]

    def run(self, target, /, *, force=False, skip_completed=True, variant=None, replace=False, **params):
        """`Session` -> `Run`; `Subject`/`Dataset` -> `Batch` sulle loro sessioni. I tool di livello dataset
        (es. mriqc-group) vogliono un `Dataset` e ritornano una `DatasetRun` (bids-validator: `Validation`).

        `force` rilancia anche con un job attivo; `skip_completed` vale solo per il batch. `variant`: nome della
        variante (`derivatives/<tool>-<variant>/`; col solo nome di una esistente si riusano i suoi parametri);
        `replace` sovrascrive i risultati che la variante ha gia' (altrimenti `ResultsExist`).
        """
        if self._dataset_level():
            if not isinstance(target, Dataset):
                raise ParameterError(f"{self.id} works on a whole dataset: pass h.dataset(...)")
            params = self.check_params(params)
            if self.id == "bids-validator":
                if params:
                    raise ParameterError("bids-validator accepts no parameters: the server uses the defaults")
                return self.hive.validate(target, force)
            # la route del dataset accetta solo timeout (unico parametro ammesso in un manifest dataset)
            return launch_dataset(self.hive, self.id, target, params.get("timeout"), force, self.command(params),
                                  variant)
        # regola per piu' immagini dello stesso ruolo (la controlla il server)
        selection = params.pop("selection", None) if self._roles else None
        files = self._role_files(params)
        if files and not isinstance(target, Session):
            raise ParameterError(f"Input files ({', '.join(files)}) can be chosen only when launching one session")
        params = self.check_params(params)
        command = self.command(params, files)
        if selection:
            params["selection"] = selection
        if isinstance(target, Session):
            # override della route di sessione (t1wFileId...), piu' file di un ruolo separati da virgole
            chosen = {f"{role}FileId": ",".join(ids) for role, ids in files.items()}
            return launch_run(self.hive, self.id, target, {**params, **chosen}, force, command, variant, replace)
        if isinstance(target, (Subject, Dataset)):
            return launch_batch(self.hive, self.id, target, params, force, skip_completed, command, variant,
                                replace)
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

    def suites(self):
        """{nome Python: Suite} dei tool che dichiarano `suite`; i comandi col nome `cli` (o l'id del tool)."""
        out = {}
        for tool in self.tools().values():
            info = tool.manifest.get("suite")
            if info:
                commands = out.setdefault(_attr(info["id"]), Suite(info)).commands
                name = _attr(tool.cli or tool.id)
                commands[_attr(tool.id) if name in commands else name] = tool  # due comandi omonimi
        return out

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
        suites = self.suites()
        if name in suites:
            return suites[name]
        raise ToolNotAvailable(f"No approved tool or suite named '{name}'. "
                               f"Available: {[*(t.replace('-', '_') for t in tools), *suites]}")

    def __dir__(self):
        catalog = self._catalog or {}
        return [*super().__dir__(), *(t.replace("-", "_") for t in catalog), *(self.suites() if catalog else ())]

    def _tool_id(self, name):
        """Id del tool da id, nome con `_` o nome del comando (recon_all -> freesurfer)."""
        for tool_id, tool in self.tools().items():
            if name in (tool_id, tool_id.replace("-", "_"), tool.cli, tool._method):
                return tool_id
        return name

    def batch(self, batch_id):
        """Riaggancia un batch (solo chi l'ha lanciato e gli admin) da `GET bids_hive/batch/:id/status`.

        Limite: la route non ridice la variante risolta dal server ne' il `code` dei bersagli saltati. Senza una
        `variant=` chiesta al lancio, `results()` e `download()` del batch riagganciato possono non includere le
        sessioni saltate perche' gia' completate da job precedenti; i job del batch ci sono tutti."""
        if not isinstance(batch_id, str) or not _OBJECT_ID.fullmatch(batch_id):
            raise NotFound("Expected a Girder batch id")
        with translate():
            state = self.gc.get(f"bids_hive/batch/{batch_id}/status")
        response = {**state, "variant": (state.get("params") or {}).get("variant")}
        return Batch(self, state["tool"], response)

    def job(self, job_id):
        """Riaggancia un job: `Run` (o `DatasetRun`, `Validation`) con tool e cartella ricavati dal job stesso.
        Con l'id di un batch ritorna il `Batch`."""
        if not isinstance(job_id, str) or not _OBJECT_ID.fullmatch(job_id):
            raise NotFound("Expected a Girder job id")
        try:
            with translate():
                job = self.gc.get(f"job/{job_id}")
        except GirderBidsError as e:
            if e.status != 400:  # 400 "invalid job id": puo' essere l'id di un batch
                raise
            try:
                return self.batch(job_id)
            except GirderBidsError as not_batch:
                if not_batch.status != 400:  # 5xx, rete, permessi: non e' "non esiste"
                    raise
                raise NotFound(f"No job or batch with id {job_id}", status=e.status) from None
        kind = job.get("type") or ""
        tool = job_tool(kind)
        if not tool:
            raise NotFound(f"Job {job_id} is not a BIDS tool job")
        meta = job.get("meta") or {}
        ref = str(meta.get("session") or meta.get("target") or "")
        folder_id = ref.removeprefix("#folder/") or job.get("sessionFolderId")
        if not folder_id:
            raise NotFound(f"Job {job_id} does not record its session folder: use session.run_of('{tool}')")
        if meta.get("target"):
            if tool == "bids-validator":
                return Validation(self, folder_id, job_id)
            return DatasetRun(self, tool, folder_id, job_id)
        return Run(self, tool, folder_id, job_id)

    def upload(self, local_dir, destination, name=None, validate=True, verbose=True, prune=False):
        """Carica un dataset BIDS locale e lo pubblica in `destination` (collection o cartella: percorso, id
        o oggetto). Ritorna il `Dataset`, con `.warnings` (struttura) e `.validation` (o None).

        Passa per uno staging privato: se si interrompe, rilanciando lo stesso comando si riprende. Se lo staging
        ha file che in `local_dir` non ci sono piu', ci si ferma con `Conflict`: `prune=True` li cancella."""
        return upload(self, local_dir, destination, name, validate, verbose, prune)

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
        bidsVersion, generatedBy, minParticipants, hasColumn. Senza `datasetType` non elenca i derivati
        (`datasetType="derivative"` per averli)."""
        with translate():
            docs = list(self.gc.listResource("bids_import/datasets", params={"summary": "false", **filters}))
        if "datasetType" not in filters:
            # qui e non col filtro del server: DatasetType assente vale raw
            docs = [d for d in docs
                    if ((d.get("bids") or {}).get("description") or {}).get("DatasetType") != "derivative"]
        return [Dataset(self, d) for d in docs]

    def mount(self, folder, mountpoint, cache_dir=None, cache_size="2G", keep_cache=False, debug=False):
        """Monta una cartella Girder in sola lettura (FUSE, extra `[mount]`) e ritorna un `Mount`:

            with h.mount("/collection/X/ds001", "./ds001") as m: ...

        `folder`: percorso, id o oggetto (`Dataset`, `Subject`, `Session`). `mountpoint`: cartella vuota.
        Si smonta con `close()`, all'uscita di Python e anche se il processo viene ucciso (kernel Jupyter).
        Con `cache_dir` i blocchi letti si salvano su disco (al massimo `cache_size`) e si cancellano allo
        smontaggio, salvo `keep_cache`."""
        from .mount import start  # qui: `python -m girder_bids.mount` importa questo pacchetto

        folder_id = folder.id if isinstance(folder, _Folder) else self._folder(Dataset, folder).id
        mount = start(self.gc, folder_id, mountpoint, cache_dir, cache_size, keep_cache, debug,
                      follow_parent=True)
        atexit.register(mount.close)
        return mount

    def validate(self, dataset, force=False):
        """Lancia bids-validator sull'intero dataset; ritorna una `Validation`."""
        try:
            with translate(conflict=JobAlreadyActive):
                out = self.gc.post(f"bids_import/dataset/{dataset.id}/validate", parameters={"force": force})
        except JobAlreadyActive as e:
            raise already_active(e, Validation(self, dataset.id, None)) from None
        return Validation(self, dataset.id, out["job_id"])

