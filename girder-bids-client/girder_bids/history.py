"""Storico dei job su una cartella BIDS (`GET bids_hive/folder/:id/jobs`)."""
import functools

from .errors import translate
from .jobs import bids_path


def history(folder, tool=None, limit=50):
    hive = folder.hive
    query = {"limit": limit}
    if tool:
        query["toolId"] = hive._tool_id(tool)
    paths, out = {}, []
    get = functools.lru_cache(maxsize=None)(hive.gc.getFolder)  # sessioni e soggetti si ripetono fra le voci
    with hive.gc.session():
        with translate():
            entries = hive.gc.get(f"bids_hive/folder/{folder.id}/jobs", parameters=query)
        for entry in entries:
            folder_id = entry.get("session_folder_id") or entry.get("target_folder_id")
            if folder_id not in paths:
                paths[folder_id] = bids_path(hive, folder_id, get=get)  # "ds/sub-XX/ses-YY"
            params = dict(entry.get("params") or {})
            params = {**(params.pop("params", None) or {}), **params}
            out.append({
                "job_id": entry["job_id"], "tool": entry.get("tool"),
                "status": "queued" if entry.get("status") == "inactive" else entry.get("status"),
                "created": entry.get("created"), "updated": entry.get("updated"),
                "user": (entry.get("user") or {}).get("login"), "session": paths[folder_id], "folder_id": folder_id,
                "params": params or None, "version": entry.get("tool_version"),
                "superseded_by": entry.get("superseded_by"), "batch_id": entry.get("batch_id"),
            })
    return out
