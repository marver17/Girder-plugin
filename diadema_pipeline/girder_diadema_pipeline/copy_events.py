"""Le copie di item/cartelle non ereditano lo stato dei job della sorgente.

Va registrato sia nel server (load del plugin) sia nel worker della coda `local`:
in Girder 5 POST /folder/:id/copy gira come copyFolderTask nel worker, dove il
load() dei plugin non viene chiamato.
"""

from girder import events


def _clear_copied_diadema(event):
    from girder.models.folder import Folder
    from girder.models.item import Item

    model = Item() if "folderId" in event.info else Folder()
    model.update({"_id": event.info["_id"]}, {"$unset": {"diadema": ""}}, multi=False)


def bind():
    events.bind("model.item.copy.after", "diadema_pipeline", _clear_copied_diadema)
    events.bind("model.folder.copy.after", "diadema_pipeline", _clear_copied_diadema)
