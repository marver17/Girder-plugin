"""
Ricerca coorte, export CSV/TSV e coorti salvate (F3 ridotta).

Una riga per immagine NIfTI, calcolata al volo dai dati di Girder. L'accesso e' quello di Girder: si
scende dalle radici dei dataset solo nelle cartelle su cui l'utente ha READ (filtro ACL nella query).
Nessun passthrough: esce solo cio' che e' in COLUMNS, e ogni valore di testo passa da un formato chiuso.
Le metriche LST-AI sono risultati di ricerca, non diagnosi.

shortcut: scansione e filtro in memoria a ogni richiesta, oltre MAX_IMAGES si rifiuta; con migliaia di
sessioni passare al catalogo materializzato (DiademaCatalog, docs/piano-alfa.md F3.a).
"""

import csv
import io
import math
import re

from bson import ObjectId
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, filtermodel, setContentDisposition, setResponseHeader
from girder.constants import AccessType, SortDir, TokenScope
from girder.exceptions import RestException
from girder.models.collection import Collection
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.user import User

from .bids import DATATYPES, is_unit
from .bids import SKIP_DIRS as _SKIP_DIRS
from .manifest import SESSION_MODES
from .models.cohort import DiademaCohort
from .rest import (
    _SESSION_FOLDER_NAME_RE,
    _SUBJECT_FOLDER_NAME_RE,
    _TOOL_CONFIG,
    _is_dataset_root,
)
from .variants import NAME_RE

MAX_IMAGES = 20000
_MAX_TSV_BYTES = 1024 * 1024
_MAX_DEPTH = 8
_SUFFIXES = frozenset((
    "T1w", "T2w", "FLAIR", "T2star", "PDw", "T1map", "T2map", "UNIT1", "angio", "bold", "sbref", "dwi",
    "asl", "m0scan", "epi", "magnitude", "magnitude1", "magnitude2", "phasediff", "phase1", "phase2",
    "fieldmap", "pet",
))
_TOOLS = tuple(_TOOL_CONFIG)
_STATUSES = ("none", "queued", "running", "processing", "uploading", "cancelling", "completed", "error",
             "cancelled")
# entita' BIDS esposte come colonne; _BIDS_NAME e' il formato chiuso di un nome di file che puo' uscire in `path`
_ENTITIES = ("run", "acq", "task", "echo")
_BIDS_NAME = re.compile(
    r"sub-[A-Za-z0-9]{1,64}(_(ses|task|acq|ce|trc|stx|rec|dir|run|mod|echo|flip|inv|mt|part|proc|recording|"
    r"space|split|chunk|desc)-[A-Za-z0-9]{1,32})*_(?P<suffix>[A-Za-z0-9]{1,32})\.nii(\.gz)?")
# participants.tsv: solo colonne non identificative, e solo valori di forma chiusa
_PARTICIPANT_TEXT = ("sex", "group", "handedness")
_CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+-]{0,31}")
# valori BIDS di sex e handedness, senza maiuscole: un nome scritto per errore nella colonna non passa
_CLOSED = {"sex": {"m", "male", "f", "female", "o", "other"},
           "handedness": {"r", "right", "l", "left", "a", "ambidextrous"}}
_AGE_CAP = 90  # 90 = "90 o piu'": le eta' oltre 89 sono identificative

_MRIQC = ("snr_total", "cnr", "cjv", "efc", "fber", "tsnr", "fd_mean")
# colonna -> chiave nei risultati LST-AI (volumi in mL)
_LSTAI = {"lstai_research_lesion_count": "lesion_count", "lstai_research_lesion_volume_ml": "total_volume_ml"}
_NUMERIC = ("age", *(f"mriqc_{k}" for k in _MRIQC), *_LSTAI)

COLUMNS = (
    "dataset", "rootId", "sub", "ses", "datatype", "suffix", "itemId", "sessionFolderId",
    "participant_id", "path", *_ENTITIES,
    *(f"status_{t}" for t in _TOOLS), "age", *_PARTICIPANT_TEXT, *_NUMERIC[1:],
    *(f"variant_{t}" for t in _TOOLS),  # in coda: l'ordine delle colonne gia' esportate non cambia
)


def _number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def _children(parent_ids, user):
    return Folder().findWithPermissions(
        {"parentId": {"$in": parent_ids}, "parentCollection": "folder"},
        user=user, level=AccessType.READ, fields=["name", "parentId", "diadema"])


def _dataset_roots(user):
    """Radici dei dataset leggibili: cartelle con dataset_description.json, esclusi derivati e staging."""
    ids = [i["folderId"] for i in Item().find({"name": "dataset_description.json"}, fields=["folderId"])]
    roots = list(Folder().findWithPermissions({"_id": {"$in": ids}}, user=user, level=AccessType.READ))
    parents = {p["_id"]: p["name"] for p in Folder().find(
        {"_id": {"$in": [r["parentId"] for r in roots]}}, fields=["name"])}
    return [r for r in roots
            if r["name"] not in _SKIP_DIRS and parents.get(r["parentId"]) not in _SKIP_DIRS
            and ("bidsImport" not in r or "promoted" in r["bidsImport"])]


def _parent_name(root, user):
    """Nome di collection, cartella o utente che contiene il dataset (distingue due omonimi); None senza READ."""
    kind = root["parentCollection"]
    model = {"folder": Folder, "collection": Collection, "user": User}[kind]()
    parent = model.load(root["parentId"], force=True, exc=False)
    if not parent or not model.hasAccess(parent, user=user, level=AccessType.READ):
        return None
    return parent["login" if kind == "user" else "name"]


def _start_context(folder, user):
    """Contesto di una radice scelta dall'utente (dataset, sub o ses): sub/ses/dataset dagli antenati leggibili."""
    ctx = {"root": None, "sub": None, "subject": None, "session": None, "datatype": None}
    cur = folder
    for _ in range(_MAX_DEPTH):
        name = cur["name"]
        if _SESSION_FOLDER_NAME_RE.match(name):
            ctx["session"] = ctx["session"] or cur
        elif _SUBJECT_FOLDER_NAME_RE.match(name):
            ctx["sub"] = ctx["sub"] or name
            ctx["subject"] = ctx["subject"] or cur
        elif name in DATATYPES:
            ctx["datatype"] = ctx["datatype"] or name
        if _is_dataset_root(cur):
            ctx["root"] = cur
            break
        if cur.get("parentCollection") != "folder":
            break
        parent = Folder().load(cur["parentId"], force=True, exc=False)
        if not parent or not Folder().hasAccess(parent, user=user, level=AccessType.READ):
            break
        cur = parent
    return ctx


def _walk(user, root):
    """{folderId: contesto} delle cartelle leggibili sotto le radici (una query per livello)."""
    if root:
        contexts = {root["_id"]: _start_context(root, user)}
    else:
        contexts = {r["_id"]: {"root": r, "sub": None, "subject": None, "session": None, "datatype": None}
                    for r in _dataset_roots(user)}
    frontier = list(contexts)
    for _ in range(_MAX_DEPTH):
        if not frontier:
            break
        found = []
        for folder in _children(frontier, user):
            name = folder["name"]
            if folder["_id"] in contexts or name in _SKIP_DIRS or name.startswith("."):
                continue
            ctx = dict(contexts[folder["parentId"]])
            if _SUBJECT_FOLDER_NAME_RE.match(name):
                ctx["sub"], ctx["subject"] = name, folder
            elif _SESSION_FOLDER_NAME_RE.match(name):
                ctx["session"] = folder
            elif name in DATATYPES:
                ctx["datatype"] = name
            contexts[folder["_id"]] = ctx
            found.append(folder["_id"])
        frontier = found
    return contexts


def _participants(root, user):
    """{sub: {age, sex, group, handedness}}; {} senza READ sulla radice o senza file leggibile."""
    if not Folder().hasAccess(root, user=user, level=AccessType.READ):
        return {}
    item = Item().findOne({"folderId": root["_id"], "name": "participants.tsv"})
    file = item and File().findOne({"itemId": item["_id"]}, sort=[("created", SortDir.DESCENDING)])
    if not file or file.get("linkUrl") or (file.get("size") or _MAX_TSV_BYTES + 1) > _MAX_TSV_BYTES:
        return {}
    try:
        with File().open(file) as fh:
            text = fh.read().decode("utf-8-sig")
    except (UnicodeDecodeError, OSError):
        return {}
    try:  # csv.Error: campo oltre 128 KiB o byte NUL; un file rotto non deve bloccare le ricerche di tutti
        rows = list(csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))
    except csv.Error:
        return {}
    out = {}
    for row in rows:
        values = {k: v if _CODE_RE.fullmatch(v := (row.get(k) or "").strip())
                  and (k not in _CLOSED or v.lower() in _CLOSED[k]) else None
                  for k in _PARTICIPANT_TEXT}
        try:
            age = _number(float(row.get("age") or ""))
        except ValueError:
            age = None
        if age is not None:
            age = _AGE_CAP if age >= _AGE_CAP else (int(age) if age == int(age) else round(age, 1))
        out[(row.get("participant_id") or "").strip()] = {"age": age, **values}
    return out


def _rows(user, root, tools):
    contexts = _walk(user, root)
    query = {"folderId": {"$in": [f for f, c in contexts.items() if c["sub"]]},
             "name": {"$regex": r"\.nii(\.gz)?$", "$options": "i"}}
    items = list(Item().find(query, fields=["name", "folderId", "diadema"], limit=MAX_IMAGES + 1))
    if len(items) > MAX_IMAGES:
        raise RestException(f"More than {MAX_IMAGES} images: narrow the search with rootId.", 400)
    tables, units, rows = {}, {}, []
    for item in items:
        ctx = contexts[item["folderId"]]
        dataset, session = ctx["root"], ctx["session"]
        if dataset and dataset["_id"] not in tables:
            tables[dataset["_id"]] = _participants(dataset, user)
        own = item.get("diadema") or {}
        # unita' di acquisizione: la sessione, o il soggetto senza sessioni (un soggetto misto non lo e')
        unit, subject = session, ctx["subject"]
        if not unit and subject:
            # shortcut: is_unit risale gli antenati per ogni soggetto (migliaia di query a 500 soggetti); cache per richiesta se la coorte e' lenta
            if subject["_id"] not in units:
                units[subject["_id"]] = is_unit(subject)
            unit = subject if units[subject["_id"]] else None
        # lo stato e' quello dell'unita' (fonte di verita'); fuori da un'unita', quello dell'immagine
        state = (unit.get("diadema") or {}) if unit else own
        suffix = item["name"].split(".")[0].rsplit("_", 1)[-1]
        name = _BIDS_NAME.fullmatch(item["name"])
        entities = dict(p.split("-", 1) for p in item["name"].split(".")[0].split("_")[:-1]) if name else {}
        parts = (ctx["sub"], session["name"] if session else None, ctx["datatype"])
        row = {
            "participant_id": ctx["sub"],
            # solo se dataset, cartelle e nome del file sono BIDS e coerenti fra loro
            "path": "/".join([p for p in parts if p] + [item["name"]])
            if name and dataset and ctx["datatype"] and name["suffix"] in _SUFFIXES
            and entities.get("sub") == ctx["sub"][4:]
            and entities.get("ses") == (session["name"][4:] if session else None) else None,
            **{e: entities.get(e) for e in _ENTITIES},
            "dataset": dataset["name"] if dataset else None,
            "rootId": str(dataset["_id"]) if dataset else None,
            "sub": ctx["sub"],
            "ses": session["name"] if session else None,
            "datatype": ctx["datatype"],
            "suffix": suffix if suffix in _SUFFIXES else None,
            "itemId": str(item["_id"]),
            "sessionFolderId": str(unit["_id"]) if unit else None,
            **{f"status_{t}": (state.get(t) or {}).get("status") or "none" for t in tools},
            # variante dei risultati mostrati; il campo e' del server, ma esce solo se di forma chiusa
            **{f"variant_{t}": v if NAME_RE.fullmatch(v := str((state.get(t) or {}).get("variant") or ""))
               else None for t in tools},
            **dict.fromkeys(("age", *_PARTICIPANT_TEXT)),
            **tables.get(dataset["_id"] if dataset else None, {}).get(ctx["sub"], {}),
        }
        metrics = ((own.get("mriqc") or {}).get("results") or {}).get("metrics") or {}
        row.update({f"mriqc_{k}": _number(metrics.get(k)) for k in _MRIQC})
        lstai = (state.get("lstai") or {}).get("results") or (own.get("lstai") or {}).get("results") or {}
        row.update({column: _number(lstai.get(key)) for column, key in _LSTAI.items()})
        rows.append(row)
    return rows


def _split(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _session_tools():
    """Tool che scrivono uno stato sulle sessioni: quelli storici e quelli dei manifest di sessione approvati."""
    from .settings import PluginSettings

    approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
    return list(dict.fromkeys((*_TOOLS, *(t for t, m in approved.items() if m["inputs"]["mode"] in SESSION_MODES))))


def _parse_status(value):
    out, tools = [], _session_tools()
    for part in _split(value):
        tool, _, status = part.lower().partition(":")
        if tool not in tools or status not in _STATUSES:
            raise RestException(f"status must be tool:status[,tool:status]. Tools: {', '.join(tools)}. "
                                f"Statuses: {', '.join(_STATUSES)}", 400)
        out.append((tool, status))
    return out


def _parse_ranges(value):
    out = []
    for part in _split(value):
        fields = part.split(":")
        try:
            name, low, high = fields
            bounds = [float(v) if v else None for v in (low, high)]
        except ValueError:
            raise RestException("range must be column:min:max[,...]", 400)
        if name not in _NUMERIC or not all(b is None or math.isfinite(b) for b in bounds):
            raise RestException(f"range columns: {', '.join(_NUMERIC)}", 400)
        out.append((name, *bounds))
    return out


def _match_subjects(wanted, existing):
    """`sub-1` vale `sub-001` se non esiste cosi' com'e' e un solo soggetto ha quel numero."""
    out = set()
    for value in wanted:
        label = value[4:]
        if len(label) > 64:  # int() su migliaia di cifre solleva ValueError (limite di Python)
            out.add(value)
            continue
        same = [s for s in existing if label.isdecimal() and s[4:].isdecimal() and int(s[4:]) == int(label)]
        out.add(same[0] if value not in existing and len(same) == 1 else value)
    return out


def search(user, f, sort="sub", direction=SortDir.ASCENDING):
    """(colonne, righe) filtrate e ordinate. `f`: i parametri di filtro della richiesta."""
    if sort not in COLUMNS:
        raise RestException(f"sort must be one of: {', '.join(COLUMNS)}", 400)
    statuses, ranges = _parse_status(f.get("status")), _parse_ranges(f.get("range"))
    tools = list(dict.fromkeys((*_TOOLS, *(t for t, _ in statuses))))
    # filtri testuali senza distinzione di maiuscole
    wanted = {c: set(_split((f.get(c) or "").lower())) for c in ("datatype", "suffix", *_ENTITIES,
                                                                 *_PARTICIPANT_TEXT)}
    for column in ("sub", "ses"):  # "01" e "sub-01" sono la stessa cosa
        wanted[column] = {v if v.startswith(column) else f"{column}-{v}"
                          for v in _split((f.get(column) or "").lower())}

    ids = None
    if f.get("cohortId"):
        cohort = DiademaCohort().load(f["cohortId"], user=user, level=AccessType.READ, exc=True)
        ids = set(map(str, cohort["itemIds"]))

    def _keep(row):
        return ((ids is None or row["itemId"] in ids)
                and all(not values or (row[c] or "").lower() in values for c, values in wanted.items())
                and all(row[f"status_{t}"] == s for t, s in statuses)
                and all(row[c] is not None and (low is None or row[c] >= low) and (high is None or row[c] <= high)
                        for c, low, high in ranges))

    scanned = _rows(user, f.get("rootFolder"), tools)
    wanted["sub"] = _match_subjects(wanted["sub"], {r["sub"].lower() for r in scanned})
    rows = [r for r in scanned if _keep(r)]
    rows.sort(key=lambda r: (r["sub"], r["ses"] or "", r["suffix"] or "", r["itemId"]))
    present = [r for r in rows if r.get(sort) is not None]
    present.sort(key=lambda r: r[sort], reverse=direction == SortDir.DESCENDING)
    rows = present + [r for r in rows if r.get(sort) is None]  # i valori mancanti sempre in fondo
    columns = [*COLUMNS, *(f"status_{t}" for t in tools if t not in _TOOLS)]
    return columns, rows


def _cell(value):
    """Il nome del dataset e' testo libero: niente formule nei fogli di calcolo, niente a capo o tab."""
    if value is None:
        return ""
    if isinstance(value, str):
        value = re.sub(r"[\x00-\x1f]", " ", value)
        if value.startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _filters(description):
    return (description
            .modelParam("rootId", "Dataset, subject or session folder. Empty: every readable dataset.",
                        model=Folder, level=AccessType.READ, destName="rootFolder", paramType="query",
                        required=False)
            .param("cohortId", "Restrict to the images of a saved cohort.", required=False)
            .param("sub", "Subjects, comma separated (01 or sub-01).", required=False)
            .param("ses", "Sessions, comma separated.", required=False)
            .param("datatype", "anat, func, dwi, fmap, perf, pet (comma separated).", required=False)
            .param("suffix", "BIDS suffix / modality, e.g. T1w,FLAIR.", required=False)
            .param("run", "BIDS run entity, comma separated.", required=False)
            .param("acq", "BIDS acq entity, comma separated.", required=False)
            .param("task", "BIDS task entity, comma separated.", required=False)
            .param("echo", "BIDS echo entity, comma separated.", required=False)
            .param("status", "tool:status[,...], all must match. 'none' = never run.", required=False)
            .param("sex", "participants.tsv sex, comma separated.", required=False)
            .param("group", "participants.tsv group, comma separated.", required=False)
            .param("handedness", "participants.tsv handedness, comma separated.", required=False)
            .param("range", "column:min:max[,...] on age (90 = 90 or older), mriqc_* and lstai_research_* "
                   "(research results, not a diagnosis). Empty bound = open.", required=False))


class CohortResource(Resource):
    """Rotte /bids_hive/cohort, registrate sulla risorsa del plugin."""

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        _filters(Description("Searches the images of the readable BIDS datasets (cohort search). "
                             "LST-AI columns are research results, not a diagnosis."))
        .pagingParams(defaultSort="sub")
        .errorResponse("Invalid filter or too many images", 400)
    )
    def find(self, limit, offset, sort, **f):
        columns, rows = search(self.getCurrentUser(), f, *sort[0])
        return {
            "total": len(rows),
            "sessions": len({r["sessionFolderId"] for r in rows} - {None}),
            "offset": offset,
            "limit": limit,
            "columns": columns,
            "rows": rows[offset:offset + limit if limit else None],
        }

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Lists the readable BIDS datasets of the cohort search (dataset menu).")
        .pagingParams(defaultSort="name")
    )
    def datasets(self, limit, offset, sort):
        user = self.getCurrentUser()
        roots = sorted(_dataset_roots(user), key=lambda r: (r["name"].lower(), r["_id"]),
                       reverse=sort[0][1] == SortDir.DESCENDING)
        return {
            "total": len(roots),
            "offset": offset,
            "limit": limit,
            "datasets": [{"id": str(r["_id"]), "name": r["name"], "parent": _parent_name(r, user)}
                         for r in roots[offset:offset + limit if limit else None]],
        }

    @access.user(scope=TokenScope.DATA_READ, cookie=True)
    @autoDescribeRoute(
        _filters(Description("Downloads the cohort search as CSV or TSV (all rows). "
                             "LST-AI columns are research results, not a diagnosis."))
        .param("format", "File format", required=False, default="csv", enum=["csv", "tsv"])
        .errorResponse("Invalid filter or too many images", 400)
    )
    def export(self, format, **f):
        columns, rows = search(self.getCurrentUser(), f)
        setResponseHeader("Content-Type", "text/csv" if format == "csv" else "text/tab-separated-values")
        setContentDisposition(f"cohort.{format}")

        def stream():
            buffer = io.StringIO()
            writer = csv.writer(buffer, delimiter="," if format == "csv" else "\t", lineterminator="\n")
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_cell(row[c]) for c in columns])
                yield buffer.getvalue().encode()
                buffer.seek(0)
                buffer.truncate()
            yield buffer.getvalue().encode()  # solo intestazione se non ci sono righe

        return stream

    @access.user(scope=TokenScope.DATA_WRITE)
    @filtermodel(model=DiademaCohort)
    @autoDescribeRoute(
        _filters(Description("Saves the images currently matching the filters as a cohort."))
        .param("name", "Cohort name (do not use patient data).")
        .errorResponse("Invalid filter, name or empty cohort", 400)
    )
    def save(self, name, **f):
        user = self.getCurrentUser()
        _, rows = search(user, f)
        used = {k: v for k, v in f.items() if k != "rootFolder" and isinstance(v, str) and v}
        if f.get("rootFolder"):
            used["rootId"] = str(f["rootFolder"]["_id"])
        return DiademaCohort().createCohort(user, name, used, [ObjectId(r["itemId"]) for r in rows])

    @access.user(scope=TokenScope.DATA_READ)
    @filtermodel(model=DiademaCohort)
    @autoDescribeRoute(
        Description("Lists the saved cohorts created by the user (also for an admin).")
        .pagingParams(defaultSort="created", defaultSortDir=SortDir.DESCENDING)
    )
    def listSaved(self, limit, offset, sort):
        user = self.getCurrentUser()
        return list(DiademaCohort().findWithPermissions(
            {"creatorId": user["_id"]}, user=user, level=AccessType.READ, limit=limit, offset=offset, sort=sort))

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Deletes a saved cohort (the images are not touched).")
        .modelParam("id", model=DiademaCohort, level=AccessType.ADMIN, destName="cohort")
    )
    def delete(self, cohort):
        DiademaCohort().remove(cohort)
        return {"deleted": True}


def bind_routes(resource):
    DiademaCohort()  # indici ed exposeFields al load
    cohort = CohortResource()
    resource.route("GET", ("cohort",), cohort.find)
    resource.route("GET", ("cohort", "datasets"), cohort.datasets)
    resource.route("GET", ("cohort", "export"), cohort.export)
    resource.route("POST", ("cohort", "saved"), cohort.save)
    resource.route("GET", ("cohort", "saved"), cohort.listSaved)
    resource.route("DELETE", ("cohort", "saved", ":id"), cohort.delete)
