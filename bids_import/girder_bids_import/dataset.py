"""
Indice dei dataset BIDS su Mongo (D1): la descrizione filtrata di dataset_description.json sta nel campo
`bids` della cartella radice del dataset (raw o derivatives/<pipeline>/), scritto solo dal server.
Interrogabile con le route /bids_import/dataset(s) o con girder_client (campo esposto a READ).
"""
import datetime
import json
import logging

from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item

from .description import sanitize

logger = logging.getLogger("girder.plugins.bids_import")

DESCRIPTION = "dataset_description.json"
MAX_DESCRIPTION_BYTES = 1024 * 1024


def read_description(folder, exclude_item=None, exclude_file=None):
    """
    dict del file; None se assente; False se illeggibile (link, troppo grande, JSON non valido).
    exclude_*: l'item o il file che sta per essere cancellato, rinominato o spostato (eventi prima del fatto).
    """
    item = Item().findOne({"folderId": folder["_id"], "name": DESCRIPTION, "_id": {"$ne": exclude_item}})
    if item is None:
        return None
    # item con piu' file: vale il piu' recente
    file = next(iter(File().find({"itemId": item["_id"], "_id": {"$ne": exclude_file}},
                                 sort=[("created", -1)], limit=1)), None)
    # anche i link (linkUrl, nessun assetstore): non sono un file del dataset
    if file is None or file.get("linkUrl") or file.get("size") is None or file["size"] > MAX_DESCRIPTION_BYTES:
        return False
    try:
        with File().open(file) as fh:
            return json.loads(fh.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError, OSError):
        return False


def index_dataset(folder, **exclude):
    """
    Rilegge la descrizione e aggiorna `bids` (lo toglie se il file non c'e' piu'). Ritorna il nuovo valore.
    Scrittura mirata ($set/$unset); limite noto: chi salva l'intera cartella caricata prima (es. PUT /folder)
    in quell'istante riscrive il `bids` vecchio, e POST .../index lo rimette a posto.
    """
    raw = read_description(folder, **exclude)
    if raw is None:
        Folder().update({"_id": folder["_id"]}, {"$unset": {"bids": ""}})
        return None
    doc = {**sanitize(raw if raw is not False else {}), "readable": raw is not False,
           "indexed": datetime.datetime.now(datetime.timezone.utc)}
    Folder().update({"_id": folder["_id"]}, {"$set": {"bids": doc}})
    return doc


def _reindex(folder_id, **exclude):
    folder = Folder().load(folder_id, force=True) if folder_id else None
    if folder is None:
        return
    try:
        index_dataset(folder, **exclude)
    except Exception as e:  # l'operazione sul file non deve fallire per l'indice: si rifa' con POST .../index
        logger.error("BIDS index failed (folder %s): %s", folder["_id"], type(e).__name__)


def on_upload(event):
    """data.process: un dataset_description.json caricato (anche dai worker) aggiorna l'indice della cartella."""
    file = event.info.get("file") or {}
    item = Item().load(file["itemId"], force=True) if file.get("itemId") else None
    if item and item["name"] == DESCRIPTION:  # vale il nome dell'item, come in read_description
        _reindex(item["folderId"])


def on_item_save(event):
    """Prima del salvataggio: la descrizione rinominata o spostata non vale piu' per la cartella di partenza."""
    doc = event.info
    old = Item().findOne({"_id": doc["_id"]}, fields=["name", "folderId"]) if doc.get("_id") else None
    if old and old["name"] == DESCRIPTION and (doc.get("name"), doc.get("folderId")) != (DESCRIPTION, old["folderId"]):
        _reindex(old["folderId"], exclude_item=doc["_id"])


def on_item_saved(event):
    """Dopo il salvataggio: descrizione rinominata in, o spostata in, una cartella."""
    if event.info.get("name") == DESCRIPTION:
        _reindex(event.info.get("folderId"))


def on_item_remove(event):
    if event.info.get("name") == DESCRIPTION:
        _reindex(event.info.get("folderId"), exclude_item=event.info["_id"])


def on_file_remove(event):
    file = event.info
    item = Item().load(file["itemId"], force=True) if file.get("itemId") else None
    if item and item["name"] == DESCRIPTION:
        _reindex(item["folderId"], exclude_file=file["_id"])


def bind():
    from girder import events

    events.bind("data.process", "bids_import", on_upload)
    events.bind("model.item.save", "bids_import", on_item_save)
    events.bind("model.item.save.after", "bids_import", on_item_saved)
    events.bind("model.item.remove", "bids_import", on_item_remove)
    events.bind("model.file.remove", "bids_import", on_file_remove)
