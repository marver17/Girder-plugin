"""Coorte salvata: i filtri usati e lo snapshot degli id degli item. Nessun dato copiato."""

import datetime

from girder.constants import AccessType
from girder.exceptions import ValidationException
from girder.models.model_base import AccessControlledModel

MAX_SAVED = 200  # per utente: ogni coorte puo' tenere fino a 20.000 id


class DiademaCohort(AccessControlledModel):
    def initialize(self):
        self.name = "diadema_cohort"
        self.ensureIndices(["creatorId"])
        # itemIds non esce: si legge con GET /cohort?cohortId=, che ricontrolla gli accessi
        self.exposeFields(level=AccessType.READ,
                          fields={"_id", "name", "created", "creatorId", "filters", "count"})

    def validate(self, doc):
        doc["name"] = str(doc.get("name") or "").strip()
        if not 0 < len(doc["name"]) <= 100:
            raise ValidationException("The name must have 1 to 100 characters.", "name")
        if not doc.get("itemIds"):
            raise ValidationException("The cohort is empty.", "itemIds")
        return doc

    def createCohort(self, creator, name, filters, item_ids):
        if self.collection.count_documents({"creatorId": creator["_id"]}) >= MAX_SAVED:
            raise ValidationException(f"At most {MAX_SAVED} saved cohorts per user: delete some first.")
        doc = {"name": name, "created": datetime.datetime.now(datetime.timezone.utc), "creatorId": creator["_id"],
               "filters": filters, "itemIds": item_ids, "count": len(item_ids)}
        self.setUserAccess(doc, user=creator, level=AccessType.ADMIN, save=False)
        return self.save(doc)
