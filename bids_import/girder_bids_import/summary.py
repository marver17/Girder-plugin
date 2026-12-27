"""
Riassunto dei dataset per l'elenco (`GET /bids_import/datasets`): soggetti, sessioni, immagini per datatype,
dimensione dei dati grezzi (file della radice e sottoalberi
sub-*, come la matrice di BIDS Hive) e ultima validazione. Calcolato al momento (l'indice non li ha) con una query di
cartelle per livello, per tutti i dataset insieme, e una sola aggregazione sugli item.

Permessi: come la matrice di BIDS Hive, si scende solo nelle cartelle leggibili (clausola ACL nella query):
una sottocartella senza READ non entra in nessun conteggio. Gli item hanno i permessi della loro cartella.
"""
import re

from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item

from .check import DATATYPES

# stessi criteri di girder_bids_hive (matrix.py, bids.py): bids_import funziona anche senza BIDS Hive
_SUBJECT = re.compile(r"sub-[A-Za-z0-9]+", re.IGNORECASE)
_SESSION = re.compile(r"ses-[A-Za-z0-9]+", re.IGNORECASE)
_SKIP_DIRS = ("derivatives", "sourcedata", "code")
_MAX_DEPTH = 10  # sub-*, le sue cartelle e gli 8 livelli della matrice


def _validation(folder):
    """Stato scritto da BIDS Hive sulla cartella (chi ha READ lo legge gia' con GET .../validation)."""
    state = (folder.get("diadema") or {}).get("bids-validator") or {}
    status = state.get("status")
    if not status:
        return None
    # risultati ed errore vecchi restano sul documento dopo un rilancio: valgono solo nel loro stato
    results = (state.get("results") or {}) if status == "completed" else {}
    error = (state.get("error") or {}) if status == "error" else {}
    return {"status": status, "errors": results.get("errors"), "warnings": results.get("warnings"),
            "date": results.get("timestamp") or error.get("timestamp")}


def summaries(datasets, user):
    """{folderId: summary} delle radici `datasets`, gia' filtrate per READ dal chiamante."""
    # shortcut: si scende l'albero a ogni richiesta (50x20 unita' in 0.05 s); con centinaia di dataset grandi
    # calcolarlo all'indicizzazione o in cache. I client che non lo usano passano summary=false
    out, frontier = {}, {}  # frontier: {folderId: (id del dataset, datatype | None)}
    for d in datasets:
        bids = d["bids"]
        if bids.get("isDerivative"):
            out[d["_id"]] = {"subjects": (bids.get("participants") or {}).get("count"), "sessions": None,
                             "datatypes": None, "sizeBytes": None, "validation": _validation(d)}
        else:
            out[d["_id"]] = {"subjects": 0, "sessions": 0, "datatypes": {}, "sizeBytes": 0,
                             "validation": _validation(d)}
            frontier[d["_id"]] = (d["_id"], None)
    roots, places = set(frontier), dict(frontier)
    subjects = set()

    for depth in range(_MAX_DEPTH):
        if not frontier:
            break
        parents, frontier = frontier, {}
        for f in Folder().findWithPermissions(
                {"parentId": {"$in": list(parents)}, "parentCollection": "folder"},
                user=user, level=AccessType.READ, fields=["name", "parentId"]):
            name = f["name"]
            # un dataset dentro un altro conta per se', non due volte
            if name in _SKIP_DIRS or name.startswith(".") or f["_id"] in roots:
                continue
            dataset, datatype = parents[f["parentId"]]
            if depth == 0:
                # come la matrice: sotto la radice solo sub-* (phenotype/, stimuli/ ... restano fuori)
                if not _SUBJECT.fullmatch(name):
                    continue
                subjects.add(f["_id"])
                out[dataset]["subjects"] += 1
            else:
                if f["parentId"] in subjects and _SESSION.fullmatch(name):
                    out[dataset]["sessions"] += 1
                datatype = datatype or (name if name in DATATYPES else None)
            frontier[f["_id"]] = places[f["_id"]] = (dataset, datatype)

    if places:
        rows = Item().collection.aggregate([
            {"$match": {"folderId": {"$in": list(places)}}},
            {"$group": {"_id": "$folderId", "size": {"$sum": "$size"}, "images": {"$sum": {"$cond": [
                {"$or": [{"$regexMatch": {"input": "$name", "regex": r"\.nii(\.gz)?$", "options": "i"}},
                         {"$ne": [{"$type": "$nifti"}, "missing"]}]}, 1, 0]}}}},
        ])
        for row in rows:
            dataset, datatype = places[row["_id"]]
            out[dataset]["sizeBytes"] += row["size"]
            if datatype and row["images"]:
                counts = out[dataset]["datatypes"]
                counts[datatype] = counts.get(datatype, 0) + row["images"]
    return out
