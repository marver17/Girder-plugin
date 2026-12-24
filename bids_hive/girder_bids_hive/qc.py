"""
Revisione QC v1 (/bids_hive/qc): insiemi di casi, esiti dei valutatori, cieca a insieme aperto.

L'insieme ha le ACL di Girder (ADMIN il creatore, READ i valutatori), ma un caso si vede solo se l'utente ha
READ *ora* sulle cartelle di tutti i suoi file. Un caso non leggibile non compare e non rivela sub/ses.
"""

import hashlib
import json
import logging
import re
import uuid

from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.constants import AccessType, SortDir, TokenScope
from girder.exceptions import RestException, ValidationException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.user import User

from .cohort import _filters
from .models.qc import DiademaQcCase, DiademaQcOutcome, DiademaQcSet, new_set
from .qc_sources import SOURCES

logger = logging.getLogger(__name__)

REASONS = [{"id": i, "label": label} for i, label in (
    ("motion", "Motion"), ("artifact", "Artifact"), ("misregistration", "Misregistration"),
    ("segmentation_error", "Segmentation error"), ("wrong_image", "Wrong image"), ("other", "Other"))]
OUTCOMES = ("pass", "fail", "review")
MAX_NOTE = 1000
MAX_STORED_MISSING = 1000  # il documento Mongo ha un limite; il totale resta in missingCount
_MAX_EXTRA_REASONS = 20
_REASON_ID = re.compile(r"[a-z0-9_]{1,32}")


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
        _filters(Description("Creates a QC review set from the readable images."))
        .param("source", "Source of the cases.", required=True, enum=list(SOURCES))
        .jsonParam("rule", 'BIDS rule: {"base": {"suffix"}, "overlays": [{"suffix", "entities", "pipeline", '
                   '"role", "contour", "opacity", "optional"}]}. The "suffix" filter is ignored.',
                   requireObject=True)
        .param("name", "Name of the set, required unless dryRun (do not use patient data).", required=False)
        .param("key", "Unique short key (letters and digits). Generated if empty.", required=False)
        .jsonParam("reasons", "Extra reasons [{id, label}].", required=False, requireArray=True)
        .param("dryRun", "Return cases and missing layers without saving.", required=False, dataType="boolean",
               default=False)
        .errorResponse("Invalid rule, filter or name, or no cases", 400)
    )
    def create(self, source, rule, name, key, reasons, dryRun, **filters):
        user = self.getCurrentUser()
        reasons = _reasons(reasons)
        if not dryRun and not 0 < len((name or "").strip()) <= 100:  # prima della scansione
            raise RestException("The name must have 1 to 100 characters.", 400)
        cases, missing = SOURCES[source](user, filters, rule)
        if dryRun:
            return {"cases": [{**c, "order": n} for n, c in enumerate(cases)], "missing": missing}
        if not cases:
            raise RestException("No cases match the rule.", 400)
        # nel database solo id: niente sub/ses fra i mancanti e niente nomi fra gli strati
        stored_missing = [{k: m[k] for k in ("baseItemId", "overlay", "reason")}
                          for m in missing[:MAX_STORED_MISSING]]
        used = {k: v for k, v in filters.items()
                if k not in ("rootFolder", "sub", "ses") and isinstance(v, str) and v}
        if filters.get("rootFolder"):
            used["rootId"] = str(filters["rootFolder"]["_id"])
        qcset = new_set(user, name, key or uuid.uuid4().hex[:12],
                        {"type": source, "rule": rule, "filters": used}, reasons, stored_missing, len(missing))
        try:
            for order, case in enumerate(cases):
                layers = [{k: v for k, v in la.items() if k != "name"} for la in case["layers"]]
                DiademaQcCase().save({**case, "layers": layers, "setId": qcset["_id"], "order": order,
                                      "reportItemId": None})
        except Exception:
            DiademaQcSet().remove(qcset)  # niente insiemi a meta'
            raise
        logger.info("[qc] set %s created with %d cases", qcset["_id"], len(cases))
        return {**_set_view(qcset), "cases": len(cases), "missing": missing}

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
