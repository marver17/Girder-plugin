"""
Revisione QC v1 (/bids_hive/qc): insiemi di casi, esiti dei valutatori, cieca a insieme aperto.

L'insieme ha le ACL di Girder (ADMIN il creatore, READ i valutatori), ma un caso si vede solo se l'utente ha
READ *ora* sulle cartelle di tutti i suoi file. Un caso non leggibile non compare e non rivela sub/ses.
"""

import csv
import hashlib
import io
import json
import logging
import re
import uuid
from importlib.metadata import version

from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, setContentDisposition, setResponseHeader
from girder.constants import AccessType, SortDir, TokenScope
from girder.exceptions import RestException, ValidationException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.user import User

from .cohort import _cell, _filters
from .models.qc import DiademaQcCase, DiademaQcOutcome, DiademaQcSet, new_set
from .qc_sources import SOURCES
from .rest import (
    _RAW_LINK, _add_missing_lines, _can_write_derivatives, _ensure_text_item, _pipeline_folder,
)

logger = logging.getLogger(__name__)

REASONS = [{"id": i, "label": label} for i, label in (
    ("motion", "Motion"), ("artifact", "Artifact"), ("misregistration", "Misregistration"),
    ("segmentation_error", "Segmentation error"), ("wrong_image", "Wrong image"), ("other", "Other"))]
OUTCOMES = ("pass", "fail", "review")
MAX_NOTE = 1000
MAX_STORED_MISSING = 1000  # il documento Mongo ha un limite; il totale resta in missingCount
_MAX_EXTRA_REASONS = 20
_REASON_ID = re.compile(r"[a-z0-9_]{1,32}")
# mai la nota: resta solo nella revisione (no export, derivati, coorte, log, federazione)
_COLUMNS = {
    "participant_id": "BIDS subject label (sub-<label>).",
    "session_id": "BIDS session label (ses-<label>); n/a without sessions.",
    "case": "Number of the case in the review set, from 1.",
    "rater": "Id of the rater (Girder user id, not a login or a name).",
    "outcome": "Latest outcome of this rater on the case: pass, fail or review.",
    "reasons": "Reason ids separated by ';'; n/a if none.",
    "stale": "true if the case files changed after the outcome was recorded.",
    "date": "Time of the outcome (ISO 8601, UTC).",
    "case_id": "Id of the reviewed case.",
}
_SIDECAR = {
    "Description": "QC outcomes of one BIDS Hive review set: the latest outcome of each rater on each case. "
                   "The creator of the set was not blinded (could see all outcomes while the set was open). "
                   "Raters are identified by id.",
    **{name: {"Description": text} for name, text in _COLUMNS.items()},
}


def _reasons(extra):
    extra = extra or []
    ids = [r["id"] for r in REASONS]
    out = list(REASONS)
    if not isinstance(extra, list) or len(extra) > _MAX_EXTRA_REASONS:
        raise ValidationException(f"reasons must be a list of at most {_MAX_EXTRA_REASONS} items.", "reasons")
    for reason in extra:
        rid, label = (reason.get("id"), reason.get("label")) if isinstance(reason, dict) else (None, None)
        if (not isinstance(rid, str) or not _REASON_ID.fullmatch(rid) or rid in ids
                or not isinstance(label, str) or not 0 < len(label.strip()) <= 100):
            raise ValidationException("Each reason needs a new id (a-z, 0-9, _) and a label.", "reasons")
        ids.append(rid)
        out.append({"id": rid, "label": label.strip()})
    return out


def _readable(cases, user):
    """(casi leggibili ora, {itemId: nome}): tutti i file di un caso in cartelle con READ."""
    wanted = [layer["itemId"] for c in cases for layer in c["layers"]]
    items = {i["_id"]: i for i in Item().find({"_id": {"$in": wanted}}, fields=["name", "folderId"])}
    folders = {f["_id"] for f in Folder().findWithPermissions(
        {"_id": {"$in": [i["folderId"] for i in items.values()]}}, user=user, level=AccessType.READ,
        fields=["_id"])}
    names = {k: i["name"] for k, i in items.items() if i["folderId"] in folders}
    return [c for c in cases if all(layer["itemId"] in names for layer in c["layers"])], names


def _files(cases):
    """{caseId: (fileIds, checksum)} dei file attuali: se cambiano, l'esito e' `stale`."""
    ids = [layer["itemId"] for c in cases for layer in c["layers"]]
    by_item = {}
    for f in File().find({"itemId": {"$in": ids}}, fields=["itemId", "sha512", "size"], sort=[("_id", 1)]):
        by_item.setdefault(f["itemId"], []).append(f)
    out = {}
    for case in cases:
        files = [f for layer in case["layers"] for f in by_item.get(layer["itemId"], [])]
        out[case["_id"]] = ([f["_id"] for f in files], [f.get("sha512") or str(f.get("size")) for f in files])
    return out


def _revision(current):
    """Impronta dei file del caso: l'esito vale solo per i file che il valutatore ha visto."""
    return hashlib.sha256(json.dumps(current, default=str).encode()).hexdigest()


def _view(outcome, current):
    return {"outcome": outcome["outcome"], "reasons": outcome["reasons"], "note": outcome["note"],
            "stale": (outcome["fileIds"], outcome["checksums"]) != current}


def _latest(query):
    """{(caseId, userId): ultimo esito}."""
    out = {}
    for doc in DiademaQcOutcome().find(query, sort=[("created", SortDir.DESCENDING), ("_id", SortDir.DESCENDING)]):
        out.setdefault((doc["caseId"], doc["userId"]), doc)
    return out


def _sees_all(qcset, user):
    # l'admin di sito ha ADMIN su ogni insieme: vede tutto anche a insieme aperto
    return qcset["status"] == "closed" or DiademaQcSet().hasAccess(qcset, user, AccessType.ADMIN)


def _outcome_table(qcset, user, delimiter, logins=False):
    """(testo, righe, casi esclusi): esiti correnti dei soli casi leggibili; a insieme aperto la cieca.
    `logins` (solo CSV): login accanto al valutatore, vuoto se l'utente non lo puo' leggere."""
    everything = list(DiademaQcCase().find({"setId": qcset["_id"]}, sort=[("order", 1)]))
    cases = _readable(everything, user)[0]
    query = {"setId": qcset["_id"]}
    if not _sees_all(qcset, user):
        query["userId"] = user["_id"]
    latest = _latest(query)
    files = _files(cases)
    by_case = {}
    for (case_id, uid), o in latest.items():
        by_case.setdefault(case_id, []).append((uid, o))
    names = {}
    if logins:
        names = {u["_id"]: u["login"] for u in User().findWithPermissions(
            {"_id": {"$in": [uid for _, uid in latest]}}, user=user, level=AccessType.READ)}
    header = list(_COLUMNS)
    if logins:
        header.insert(header.index("rater") + 1, "rater_login")
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    writer.writerow(header)
    rows = 0
    for case in cases:
        for uid, o in sorted(by_case.get(case["_id"], []), key=lambda pair: pair[0]):
            row = [case["sub"], case["ses"] or "n/a", case["order"] + 1, uid, o["outcome"],
                   ";".join(o["reasons"]) or "n/a",
                   "true" if _view(o, files[case["_id"]])["stale"] else "false", o["created"].isoformat(),
                   case["_id"]]
            if logins:
                row.insert(4, names.get(uid, ""))
            writer.writerow([_cell(str(v)) for v in row])
            rows += 1
    return buffer.getvalue(), rows, len(everything) - len(cases)


def _set_view(qcset):
    return {"id": qcset["_id"], "name": qcset["name"], "key": qcset["key"], "status": qcset["status"],
            "reasons": qcset["reasons"], "creatorId": qcset["creatorId"], "created": qcset["date"]}


def _set_param(description, level):
    return description.modelParam("id", "Review set.", model=DiademaQcSet, level=level, destName="qcset")


class QcResource(Resource):
    """Rotte /bids_hive/qc, registrate sulla risorsa del plugin."""

    def _case(self, qcset, case_id):
        """Il caso dell'insieme, solo se l'utente legge tutti i suoi file; altrimenti 404 senza dettagli."""
        case = DiademaQcCase().load(case_id)
        if case and case["setId"] == qcset["_id"]:
            cases, names = _readable([case], self.getCurrentUser())
            if cases:
                return case, names
        raise RestException("Case not found.", 404)

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        _filters(Description("Creates a QC review set from the readable images of a BIDS rule or of a batch."))
        .param("source", "Source of the cases.", required=True, enum=list(SOURCES))
        .jsonParam("rule", 'BIDS rule: {"base": {"suffix"}, "overlays": [{"suffix", "entities", "pipeline", '
                   '"role", "contour", "opacity", "optional"}]}. The "suffix" filter is ignored. Source "regola" only.',
                   requireObject=True, required=False)
        .param("batchId", 'Batch, source "batch" only: layers and reasons come from the qc block of the approved '
                          'manifest; the filters are ignored.', required=False)
        .param("name", "Name of the set, required unless dryRun (do not use patient data).", required=False)
        .param("key", "Unique short key (letters and digits). Generated if empty.", required=False)
        .jsonParam("reasons", "Extra reasons [{id, label}].", required=False, requireArray=True)
        .param("dryRun", "Return cases and missing layers without saving.", required=False, dataType="boolean",
               default=False)
        .errorResponse("Invalid rule, filter or name, no qc block, or no cases", 400)
        .errorResponse("Not your batch", 403)
    )
    def create(self, source, rule, batchId, name, key, reasons, dryRun, **filters):
        user = self.getCurrentUser()
        reasons = _reasons(reasons)
        if not dryRun and not 0 < len((name or "").strip()) <= 100:  # prima della scansione
            raise RestException("The name must have 1 to 100 characters.", 400)
        extra = {}
        if source == "batch":
            cases, missing, hidden, ids = SOURCES[source](user, batchId)
            extra["hidden"] = hidden
            # motivi del manifest dopo quelli gia' presenti; un id ripetuto vale una volta
            known = {r["id"] for r in reasons}
            reasons += [{"id": i, "label": i.replace("_", " ").strip().capitalize() or i}
                        for i in ids if i not in known]
            origin = {"type": source, "batchId": str(batchId)}
        else:
            cases, missing = SOURCES[source](user, filters, rule)
            used = {k: v for k, v in filters.items()
                    if k not in ("rootFolder", "sub", "ses") and isinstance(v, str) and v}
            if filters.get("rootFolder"):
                used["rootId"] = str(filters["rootFolder"]["_id"])
            origin = {"type": source, "rule": rule, "filters": used}
        if dryRun:
            return {"cases": [{**c, "order": n} for n, c in enumerate(cases)], "missing": missing, **extra}
        if not cases:
            raise RestException("No cases to review.", 400)
        # nel database solo id: niente sub/ses fra i mancanti e niente nomi fra gli strati
        stored_missing = [{k: m[k] for k in ("sessionFolderId", "baseItemId", "overlay", "reason") if k in m}
                          for m in missing[:MAX_STORED_MISSING]]
        qcset = new_set(user, name, key or uuid.uuid4().hex[:12], origin, reasons, stored_missing, len(missing))
        try:
            for order, case in enumerate(cases):
                layers = [{k: v for k, v in la.items() if k != "name"} for la in case["layers"]]
                DiademaQcCase().save({**case, "layers": layers, "setId": qcset["_id"], "order": order,
                                      "reportItemId": None})
        except Exception:
            DiademaQcSet().remove(qcset)  # niente insiemi a meta'
            raise
        logger.info("[qc] set %s created with %d cases", qcset["_id"], len(cases))
        return {**_set_view(qcset), "cases": len(cases), "missing": missing, **extra}

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Lists the readable QC review sets.")
        .pagingParams(defaultSort="date", defaultSortDir=SortDir.DESCENDING)
    )
    def find(self, limit, offset, sort):
        return [_set_view(s) for s in DiademaQcSet().findWithPermissions(
            {}, user=self.getCurrentUser(), level=AccessType.READ, limit=limit, offset=offset, sort=sort)]

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(_set_param(Description("Returns a QC review set."), AccessType.READ))
    def get(self, qcset):
        user = self.getCurrentUser()
        cases = list(DiademaQcCase().find({"setId": qcset["_id"]}))
        return {**_set_view(qcset), "canSeeAll": _sees_all(qcset, user),
                "hidden": len(cases) - len(_readable(cases, user)[0])}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        _set_param(Description("Replaces the raters of a review set (READ on the set)."), AccessType.ADMIN)
        .jsonParam("userIds", "Ids of the raters.", requireArray=True)
    )
    def raters(self, qcset, userIds):
        users = [User().load(uid, force=True, exc=False) if isinstance(uid, str) else None for uid in userIds]
        if not all(users):
            raise RestException("userIds must be a list of existing user ids.", 400)
        acl = qcset["access"]
        acl["users"] = [a for a in acl["users"] if a["level"] == AccessType.ADMIN]
        admins = {a["id"] for a in acl["users"]}
        acl["users"] += [{"id": i, "level": AccessType.READ, "flags": []}
                         for i in dict.fromkeys(u["_id"] for u in users) if i not in admins]
        # solo `access`: salvare l'intero documento potrebbe riaprire un insieme chiuso nel frattempo
        DiademaQcSet().update({"_id": qcset["_id"]}, {"$set": {"access": acl}}, multi=False)
        return {"raters": [a["id"] for a in acl["users"] if a["level"] == AccessType.READ]}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(_set_param(Description("Closes a review set (it cannot be reopened)."), AccessType.ADMIN))
    def close(self, qcset):
        DiademaQcSet().update({"_id": qcset["_id"]}, {"$set": {"status": "closed"}}, multi=False)
        return _set_view({**qcset, "status": "closed"})

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(_set_param(Description("Deletes a review set with its cases and outcomes."),
                                  AccessType.ADMIN))
    def delete(self, qcset):
        DiademaQcSet().remove(qcset)
        logger.info("[qc] set %s deleted", qcset["_id"])
        return {"deleted": True}

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(_set_param(Description("Queue of the readable cases, with your own outcome."),
                                  AccessType.READ))
    def cases(self, qcset):
        user = self.getCurrentUser()
        cases, _ = _readable(list(DiademaQcCase().find({"setId": qcset["_id"]}, sort=[("order", 1)])), user)
        mine = _latest({"setId": qcset["_id"], "userId": user["_id"]})
        files = _files(cases)
        return [{"id": c["_id"], "order": c["order"], "sub": c["sub"], "ses": c["ses"],
                 "myOutcome": _view(o, files[c["_id"]]) if (o := mine.get((c["_id"], user["_id"]))) else None}
                for c in cases]

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        _set_param(Description("Returns a case. 'outcomes' (all raters) only for the set admin or once closed."),
                   AccessType.READ)
        .param("caseId", "Case.", paramType="path")
        .errorResponse("Case not found", 404)
    )
    def case(self, qcset, caseId):
        user = self.getCurrentUser()
        case, names = self._case(qcset, caseId)
        current = _files([case])[case["_id"]]
        sees_all = _sees_all(qcset, user)
        query = {"caseId": case["_id"]} if sees_all else {"caseId": case["_id"], "userId": user["_id"]}
        latest = {uid: o for (_, uid), o in _latest(query).items()}
        out = {
            "id": case["_id"], "setId": case["setId"], "order": case["order"], "sub": case["sub"],
            "ses": case["ses"], "unit": case["unit"],
            "layers": [{**la, "name": names[la["itemId"]]} for la in case["layers"]],
            "reportItemId": case["reportItemId"], "revision": _revision(current),
            "reasons": qcset["reasons"], "setStatus": qcset["status"],
            "myOutcome": _view(latest[user["_id"]], current) if user["_id"] in latest else None,
        }
        if sees_all:
            out["outcomes"] = [{"userId": uid, **_view(o, current)} for uid, o in latest.items()]
        return out

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        _set_param(Description("Records your outcome on a case (append only)."), AccessType.READ)
        .param("caseId", "Case.", paramType="path")
        .jsonParam("body", '{"outcome": "pass"|"fail"|"review", "reasons": [id], "note": string, "revision": from the case}',
                   paramType="body", requireObject=True)
        .errorResponse("Invalid outcome or closed set", 400)
        .errorResponse("Case not found", 404)
        .errorResponse("The case files changed", 409)
    )
    def outcome(self, qcset, caseId, body):
        case, _ = self._case(qcset, caseId)
        if qcset["status"] != "open":
            raise RestException("This review set is closed.", 400)
        outcome, reasons, note = body.get("outcome"), body.get("reasons", []), body.get("note", "")
        allowed = [r["id"] for r in qcset["reasons"]]
        if outcome not in OUTCOMES:
            raise RestException(f"outcome must be one of: {', '.join(OUTCOMES)}", 400)
        if not isinstance(reasons, list) or not all(r in allowed for r in reasons):
            raise RestException(f"reasons must be a list of: {', '.join(allowed)}", 400)
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise RestException(f"note must be a string of at most {MAX_NOTE} characters.", 400)
        current = _files([case])[case["_id"]]
        if body.get("revision") != _revision(current):
            raise RestException("The case files changed since you opened it: reload the case.", 409)
        doc = DiademaQcOutcome().add(case, self.getCurrentUser(), outcome, list(dict.fromkeys(reasons)), note,
                                     *current)
        return _view(doc, current)

    @access.user(scope=TokenScope.DATA_READ, cookie=True)
    @autoDescribeRoute(
        _set_param(Description("Downloads the outcomes as CSV (without notes). While the set is open only your "
                               "own, unless you are its admin."), AccessType.READ)
    )
    def export(self, qcset):
        text = _outcome_table(qcset, self.getCurrentUser(), ",", logins=True)[0]
        setResponseHeader("Content-Type", "text/csv")
        setContentDisposition(f"qc-{qcset['key']}.csv")
        return lambda: iter([text.encode()])

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        _set_param(Description("Writes the outcomes of a closed set to <dataset>/derivatives/qc/. The folder inherits "
                               "the permissions of derivatives/: whoever can read it sees subjects, sessions and "
                               "outcomes."),
                   AccessType.ADMIN)
        .errorResponse("Open set, or cases from no or several datasets", 400)
        .errorResponse("No write permission on derivatives, or some cases cannot be read", 403)
        .errorResponse("The key was already used in derivatives/qc by another set", 409)
    )
    def derivatives(self, qcset):
        user = self.getCurrentUser()
        if qcset["status"] != "closed":
            raise RestException("Close the review set first.", 400)
        roots = DiademaQcCase().collection.distinct("rootId", {"setId": qcset["_id"]})
        root = Folder().load(roots[0], force=True, exc=False) if len(roots) == 1 else None
        if not root:
            raise RestException("The cases of this set must belong to one existing dataset.", 400)
        if not _can_write_derivatives(Folder(), root, "folder", "qc", user):
            raise RestException("No write permission on the derivatives of this dataset.", 403)
        text, rows, skipped = _outcome_table(qcset, user, "\t")
        if skipped:  # un file parziale cancellerebbe righe gia' esportate
            what, gone = ("case", "it no longer exists") if skipped == 1 else ("cases", "they no longer exist")
            raise RestException(
                f"You cannot read {skipped} {what} of this set, or {gone}: nothing was written.", 403)
        folder = _pipeline_folder(root, "folder", "qc", user)
        stem = f"qc-{qcset['key']}_outcomes"
        # la key di un insieme cancellato si puo' riusare: le tabelle restano di chi le ha scritte
        item = Item().findOne({"folderId": folder["_id"], "name": f"{stem}.json"})
        old = next(Item().childFiles(item, limit=1), None) if item else None
        if old:
            with File().open(old) as f:
                try:
                    owner = json.loads(f.read())["setId"]
                except (ValueError, KeyError, TypeError):
                    owner = None
            if owner != str(qcset["_id"]):
                raise RestException(f"{stem}.json in derivatives/qc belongs to another review set.", 409)
        elif Item().findOne({"folderId": folder["_id"], "name": f"{stem}.tsv"}):
            # tabella senza sidecar (messa a mano o sidecar cancellato): di chi sia non si sa, non la si sovrascrive
            raise RestException(f"{stem}.tsv in derivatives/qc has no sidecar: move or delete it first.", 409)
        description = {"Name": "BIDS Hive QC", "BIDSVersion": "1.9.0", "DatasetType": "derivative",
                       "GeneratedBy": [{"Name": "BIDS Hive QC", "Version": version("girder-bids-hive")}],
                       "DatasetLinks": {"raw": _RAW_LINK}}  # come gli altri derivati del plugin
        _ensure_text_item(folder, "dataset_description.json", json.dumps(description, indent=2) + "\n", user)
        # le tabelle QC non hanno un nome BIDS: il validatore le deve ignorare
        ignore = "qc-*_outcomes.*\n"
        _ensure_text_item(folder, ".bidsignore", ignore, user, lambda old: _add_missing_lines(old, ignore))
        # il sidecar (con setId) per primo: una scrittura interrotta resta attribuita a questo insieme
        files = {f"{stem}.json": json.dumps({**_SIDECAR, "setId": str(qcset["_id"])}, indent=2) + "\n",
                 f"{stem}.tsv": text}
        for name, content in files.items():
            _ensure_text_item(folder, name, content, user, lambda _old, new=content: new)
        logger.info("[qc] set %s written to derivatives folder %s", qcset["_id"], folder["_id"])
        return {"folderId": folder["_id"], "files": list(files), "rows": rows}


def bind_routes(resource):
    DiademaQcSet(), DiademaQcCase(), DiademaQcOutcome()  # indici al load
    qc = QcResource()
    resource.route("POST", ("qc",), qc.create)
    resource.route("GET", ("qc",), qc.find)
    resource.route("GET", ("qc", ":id"), qc.get)
    resource.route("PUT", ("qc", ":id", "raters"), qc.raters)
    resource.route("PUT", ("qc", ":id", "close"), qc.close)
    resource.route("DELETE", ("qc", ":id"), qc.delete)
    resource.route("GET", ("qc", ":id", "cases"), qc.cases)
    resource.route("GET", ("qc", ":id", "case", ":caseId"), qc.case)
    resource.route("POST", ("qc", ":id", "case", ":caseId", "outcome"), qc.outcome)
    resource.route("GET", ("qc", ":id", "export"), qc.export)
    resource.route("POST", ("qc", ":id", "derivatives"), qc.derivatives)
