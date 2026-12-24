"""Insiemi di revisione QC: insieme (con ACL), casi (solo id di item) ed esiti (solo aggiunta)."""

import datetime
import re

from girder.constants import AccessType
from girder.exceptions import ValidationException
from girder.models.model_base import AccessControlledModel, Model

KEY_RE = re.compile(r"[A-Za-z0-9]{1,32}")
STATUSES = ("open", "closed")
_DUPLICATE = "This key is already used by another review set."


class DiademaQcSet(AccessControlledModel):
    def initialize(self):
        self.name = "diadema_qc_set"
        self.ensureIndices(["creatorId", ("key", {"unique": True})])

    def validate(self, doc):
        doc["name"] = str(doc.get("name") or "").strip()
        if not 0 < len(doc["name"]) <= 100:
            raise ValidationException("The name must have 1 to 100 characters.", "name")
        if not KEY_RE.fullmatch(doc.get("key") or ""):
            raise ValidationException("The key must have 1 to 32 letters or digits.", "key")
        if doc.get("status") not in STATUSES:
            raise ValidationException("Invalid status.", "status")
        query = {"key": doc["key"]}
        if "_id" in doc:
            query["_id"] = {"$ne": doc["_id"]}
        if self.findOne(query, fields=["_id"]):
            raise ValidationException(_DUPLICATE, "key")
        return doc

    def remove(self, doc, **kwargs):
        DiademaQcCase().removeWithQuery({"setId": doc["_id"]})
        DiademaQcOutcome().removeWithQuery({"setId": doc["_id"]})
        return super().remove(doc, **kwargs)


class DiademaQcCase(Model):
    def initialize(self):
        self.name = "diadema_qc_case"
        self.ensureIndices([([("setId", 1), ("order", 1)], {})])

    def validate(self, doc):
        return doc


class DiademaQcOutcome(Model):
    """Registro in sola aggiunta: l'esito valido e' l'ultimo di ogni utente per caso."""

    def initialize(self):
        self.name = "diadema_qc_outcome"
        self.ensureIndices([([("caseId", 1), ("userId", 1), ("created", -1)], {}), "setId"])

    def validate(self, doc):
        return doc

    def add(self, case, user, outcome, reasons, note, file_ids, checksums):
        return self.save({
            "setId": case["setId"], "caseId": case["_id"], "userId": user["_id"], "outcome": outcome,
            "reasons": reasons, "note": note, "fileIds": file_ids, "checksums": checksums,
            "created": datetime.datetime.now(datetime.timezone.utc)})


def new_set(creator, name, key, source, reasons, missing, missing_count):
    doc = {"name": name, "key": key, "creatorId": creator["_id"], "status": "open", "source": source,
           "reasons": reasons, "missing": missing, "missingCount": missing_count, "date": datetime.datetime.now(datetime.timezone.utc)}
    model = DiademaQcSet()
    model.setUserAccess(doc, user=creator, level=AccessType.ADMIN, save=False)
    try:
        return model.save(doc)
    except ValidationException as e:
        # due POST concorrenti: validate non vede l'altro, decide l'indice unico (Model.save converte E11000)
        if "E11000" in str(e):
            raise ValidationException(_DUPLICATE, "key")
        raise
