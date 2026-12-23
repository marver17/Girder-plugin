"""Storico dei job su una cartella BIDS, solo con cio' che l'API restituisce all'utente."""
import itertools
import json

from .errors import translate
from .jobs import _JOB_STATUS, JOB_TYPES, bids_path, job_tool

# shortcut: i parametri dei batch si cercano solo negli ultimi 100 batch; paginare se non bastano
_MAX_BATCHES = 100


def history(folder, tool=None):
    hive, gc = folder.hive, folder.hive.gc
    tool = tool and hive._tool_id(tool)
    with gc.session():
        sessions = folder._sessions()
        states, paths = {}, {folder.id: None}
        for ses in sessions:
            states[ses.id] = ses._state()
            paths[ses.id] = bids_path(hive, doc=ses.doc)  # "ds/sub-XX/ses-YY"
        # fallback per i job che non registrano la sessione: il job corrente scritto sulla sessione
        current = {s["job_id"]: (ses_id, s) for ses_id, state in states.items()
                   for s in state.values() if s.get("job_id")}

        types = [t for t, name in JOB_TYPES.items() if tool in (None, name)]
        types += [f"bids_hive.{t}" for t in ([tool] if tool else hive.tools())]
        query = {"types": json.dumps(types), "sort": "created", "sortdir": -1}
        # shortcut: GET job/all non filtra per cartella, solo per tipo. Dal piu' recente, ci si ferma ai job
        # piu' vecchi delle cartelle (non possono esserne); filtrare lato server quando il job esporra' il bersaglio
        since = min((d.get("created") or "" for d in (folder.doc, *(s.doc for s in sessions))), default="")

        # confronto sui primi 19 caratteri (al secondo): isoformat omette i microsecondi quando sono zero
        def recent(path):
            return itertools.takewhile(lambda j: (j.get("created") or "")[:19] >= since[:19],
                                       gc.listResource(path, params=dict(query)))

        with translate():
            me = gc.get("user/me")
            jobs = list(recent("job/all"))
            mine = {j["_id"] for j in recent("job")}

        out = []
        for job in jobs:
            meta = job.get("meta") or {}
            ref = str(meta.get("session") or meta.get("target") or "").removeprefix("#folder/")
            folder_id = ref or current.get(job["_id"], (None,))[0]
            if folder_id not in paths:
                continue
            name = job_tool(job["type"])
            state = current.get(job["_id"], (None, {}))[1]
            results = state.get("results") or {}
            kwargs = job.get("kwargs") if isinstance(job.get("kwargs"), dict) else None  # solo per gli admin
            params = None
            if kwargs:
                params = dict(kwargs.get("params") or {})
                if "timeout" in kwargs:
                    params["timeout"] = kwargs["timeout"]
            out.append({
                "job_id": job["_id"], "tool": name, "status": _JOB_STATUS.get(job["status"], "running"),
                "created": job.get("created"), "user": me["login"] if job["_id"] in mine else None,
                "session": paths[folder_id], "folder_id": folder_id, "params": params,
                "version": results.get(f"{name}_version") or results.get("validator_version"),
            })
        _batch_params(gc, out)
    return out


def _batch_params(gc, rows):
    """I parametri dei job lanciati in batch stanno nel documento del batch (solo i propri)."""
    wanted = {r["job_id"]: r for r in rows}
    if not wanted:
        return
    tools = {r["tool"] for r in rows}
    with translate():
        batches = gc.get("bids_hive/batch", parameters={"limit": _MAX_BATCHES})
        for batch in batches:
            if batch["tool"] not in tools:
                continue
            status = gc.get(f"bids_hive/batch/{batch['batch_id']}/status")
            for target in status["targets"]:
                row = wanted.get(target.get("jobId"))
                if row:
                    row["params"] = {k: v for k, v in (status.get("params") or {}).items() if v not in (None, "")}
