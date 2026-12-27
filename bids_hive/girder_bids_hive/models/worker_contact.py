"""Ultimo contatto di un worker pull (F1.i): quando ha chiamato e cosa offre."""

import datetime
import hashlib
import json

from girder.models.model_base import Model


class WorkerContact(Model):
    """Un documento per worker, con `_id` = nome nel setting `diadema.workers`."""

    def initialize(self):
        self.name = "diadema_worker_contact"

    def validate(self, doc):
        return doc

    def record(self, worker, version, tools, manifests, memory_gib=None):
        # manifest come stringa JSON: le loro chiavi non devono sottostare alle regole di Mongo.
        # `key`: un secret rigenerato (o un nome riusato) non eredita il contatto precedente.
        self.collection.replace_one({"_id": worker["name"]}, {
            "key": worker_key(worker),
            "at": datetime.datetime.now(datetime.timezone.utc),
            "version": version,
            "tools": tools,
            "memory_gib": memory_gib,
            "manifests": json.dumps(manifests),
        }, upsert=True)

    def last(self, worker):
        """Il contatto del worker col secret attuale, o None."""
        doc = self.collection.find_one({"_id": worker["name"], "key": worker_key(worker)})
        if doc:
            doc["manifests"] = json.loads(doc["manifests"])
        return doc


def worker_key(worker):
    """Impronta del secret: cambia quando il secret e' rigenerato."""
    return hashlib.sha256(worker["secret"].encode()).hexdigest()
