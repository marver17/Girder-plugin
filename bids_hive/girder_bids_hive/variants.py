"""
Varianti e provenienza dei derivati (F4 passo 1).

Un run con i soli default (e senza nome) scrive in `derivatives/<tool>/`, come la CLI (#96, se la cartella e' libera
o gia' sua: `_tool_folder_usable`); nei kwargs la variante
e' None e sul campo `diademaVariant` il nome e' `DEFAULT` ("-", non digitabile). Ogni altra variante e' un dataset
derivato a se', `derivatives/<tool>-<variante>/`: la sua identita' sono i parametri
che cambiano il comando (senza quelli `variant: false` del manifest) piu' la versione del tool, registrati nel
campo protetto `diademaVariant` della cartella. La provenienza sta nel campo protetto `diademaProvenance` di
ogni item derivato e in un file in `logs/` (escluso da .bidsignore). Solo id: mai nomi o email degli utenti.
"""

import datetime
import hashlib
import json
import re

from girder.constants import AccessType
from girder.exceptions import AccessException, RestException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

NAME_RE = re.compile(r"[A-Za-z0-9]{1,32}")
NAME_HELP = "Variant name: 1-32 letters and digits (no - or _: the folder is <tool>-<name>)"
DEFAULT = "-"  # nome di `derivatives/<tool>` in `diademaVariant` (come LEGACY in targets.py e nel client)
_VERSION_RE = re.compile(r"\d+(?:\.\d+)+\S*")  # come hive_worker.runner.short_version


def short_version(raw):
    """`MRIQC v25.1.0` -> `25.1.0`; None se non c'e' un numero di versione (es. "unknown")."""
    found = _VERSION_RE.search(str(raw or ""))
    return found.group(0)[:100] if found else None


def validate_name(name):
    if name and not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        raise RestException(NAME_HELP, 400)


def pipeline_name(tool, kwargs):
    """`<tool>-<variante>`; `<tool>` per i job accodati prima delle varianti."""
    variant = (kwargs or {}).get("variant")
    return f"{tool}-{variant}" if variant else tool


def job_kwargs(job):
    kwargs = job.get("kwargs") or {}
    return json.loads(kwargs) if isinstance(kwargs, str) else kwargs


def find_path(parent, parent_type, names):
    """La cartella `parent/<names...>` senza creare nulla; None se manca."""
    for name in names:
        parent = Folder().findOne({"parentId": parent["_id"], "parentCollection": parent_type, "name": name})
        if not parent:
            return None
        parent_type = "folder"
    return parent


def _identity(specs, generic):
    """I parametri che definiscono la variante: quelli del comando effettivo, senza i `variant: false`."""
    out = {}
    for name, value in generic.items():
        spec = specs[name]
        if spec.get("variant") is False:
            continue
        if spec["type"] == "flags":
            value = [f for f in value if f not in spec.get("variant_false", ())]
        # booleano falso con flag e lista vuota non compaiono nel comando
        if value == [] or (value is False and "flag" in spec):
            continue
        out[name] = value
    return out


def _hash(identity):
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:8]


def default_name(specs, generic_values):
    """Nome automatico dei parametri di default; None se il tool ha parametri obbligatori."""
    try:
        return _hash(_identity(specs, generic_values({})))
    except RestException:
        return None


def _tool_folder_usable(root, root_type, tool, fingerprint, identity):
    """Un run di default va in `derivatives/<tool>` solo se e' libera o e' gia' la cartella dei default con gli
    stessi parametri; altrimenti (manifest cambiato, derivato non di BIDS Hive come quello caricato dalla CLI,
    risultati gia' nella cartella con l'impronta) resta sull'impronta, come prima di #96."""
    folder = find_path(root, root_type, ("derivatives", tool))
    if folder:
        return (folder.get("diademaVariant") or {}).get("params") == identity
    return not find_path(root, root_type, ("derivatives", f"{tool}-{fingerprint}"))


def _case_clash(root, root_type, pipeline, user, default=False):
    """`Mine` e `mine` sono la stessa variante (e la stessa cartella su un disco senza maiuscole).
    shortcut: in `reserve` gira dopo createFolder, finestra quasi nulla; atomico solo con un indice con collation."""
    top = find_path(root, root_type, ("derivatives",))
    for f in Folder().find({"parentId": top["_id"], "parentCollection": "folder",
                            "name": {"$regex": f"^{re.escape(pipeline)}$", "$options": "i"}}) if top else ():
        if f["name"] != pipeline:
            # il nome esistente si dice solo a chi puo' scrivere quella variante
            if not Folder().hasAccess(f, user=user, level=AccessType.WRITE):
                raise AccessException(f"No write permission on derivatives/{pipeline}")
            advice = ("Rename it, or set a variant name." if default
                      else "Use that name or choose another one.")
            raise RestException(f"derivatives/{f['name']} already exists: variant names differing only in case "
                                f"collide. {advice}", 400)


def _creator(doc):
    # il login (mai nella provenienza) lo chiede la specifica per dire a chi rivolgersi; arriva solo a chi ha WRITE
    user = User().load(doc.get("creatorId"), force=True, exc=False) if doc.get("creatorId") else None
    return f"{(user or {}).get('login') or 'unknown'} (user id {doc.get('creatorId')})"


def _check_same(pipeline, name, doc, identity):
    """400 se la cartella e' di altri parametri. `name` None: `derivatives/<tool>`, quella dei default."""
    keys = sorted(k for k in {*doc["params"], *identity} if doc["params"].get(k) != identity.get(k))
    if not keys:
        return
    diff = "; ".join(f"{k}: {doc['params'].get(k, 'unset')} in the variant, {identity.get(k, 'unset')} requested"
                     for k in keys)
    what = f"Variant '{name}' ({pipeline})" if name else f"derivatives/{pipeline}"
    raise RestException(f"{what} already exists with different parameters ({diff}). It was created by "
                        f"{_creator(doc)}. Choose {'another' if name else 'a'} variant name.", 400)


def resolve(root, root_type, tool, p, specs, generic_values, user):
    """Variante del lancio -> (parametri completati, nome, identita', versione gia' fissata o None).

    Non scrive nulla. `generic_values(p)` valida e completa i parametri del manifest. Con il solo nome di una
    variante esistente, i parametri non indicati sono quelli della variante; se differiscono e' un 400.
    """
    given = str(p.get("variant") or "")
    validate_name(given)
    name = given
    if not given:
        identity = _identity(specs, generic_values(p))
        name = _hash(identity)
        if name == default_name(specs, generic_values) and _tool_folder_usable(root, root_type, tool, name,
                                                                                identity):
            name = None  # solo default: derivatives/<tool>
    pipeline = pipeline_name(tool, {"variant": name})
    _case_clash(root, root_type, pipeline, user, default=name is None)
    folder = find_path(root, root_type, ("derivatives", pipeline))
    doc = (folder or {}).get("diademaVariant")
    if folder and not Folder().hasAccess(folder, user=user, level=AccessType.WRITE):
        raise AccessException(f"No write permission on derivatives/{pipeline}")
    if folder and not doc and Item().findOne({"folderId": folder["_id"], "name": "dataset_description.json"}):
        raise RestException(f"derivatives/{pipeline} already exists and was not created by BIDS Hive: "
                            "choose another variant name", 400)
    if doc and given:
        p = dict(p)
        for key, spec in specs.items():
            if key in ("modality", "timeout") or spec.get("variant") is False or p.get(key) not in (None, ""):
                continue
            empty = {"boolean": False, "flags": []}.get(spec["type"])
            stored = doc["params"].get(key, empty)
            if stored is not None:
                p[key] = stored
    identity = _identity(specs, generic_values(p))
    if doc:
        _check_same(pipeline, name, doc, identity)
    return p, name, identity, (doc or {}).get("version")


def reserve(root, root_type, tool, kwargs, user):
    """Registra la variante sulla sua cartella (atomico: chi arriva secondo deve avere gli stessi parametri)."""
    name, pipeline = kwargs["variant"], pipeline_name(tool, kwargs)
    new = find_path(root, root_type, ("derivatives", pipeline)) is None
    new_derivatives = find_path(root, root_type, ("derivatives",)) is None
    parent, parent_type = root, root_type
    for part in ("derivatives", pipeline):
        parent = Folder().createFolder(parent, part, parentType=parent_type, creator=user, reuseExisting=True)
        parent_type = "folder"
        if part == "derivatives" and new_derivatives:  # anche questa e' di BIDS Hive (discard_if_empty)
            Folder().update({"_id": parent["_id"]}, {"$set": {"diademaOwnFolder": True}}, multi=False)
    # dopo la creazione: due prenotazioni concorrenti `Mine`/`mine` si vedono a vicenda (al peggio 400 a entrambe)
    _case_clash(root, root_type, pipeline, user, default=not name)
    doc = {"tool": tool, "name": name or DEFAULT, "params": kwargs["variant_params"], "creatorId": str(user["_id"]),
           "created": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           # cartella creata da BIDS Hive (non preesistente): se resta vuota si puo' togliere (discard_if_empty)
           "ownFolder": new}
    Folder().update({"_id": parent["_id"], "diademaVariant": {"$exists": False}},
                    {"$set": {"diademaVariant": doc}}, multi=False)
    # documento precedente senza `ownFolder`: riusato ora, non e' piu' un avanzo da spazzare (empty_leftovers)
    Folder().update({"_id": parent["_id"], "diademaVariant.ownFolder": None},
                    {"$set": {"diademaVariant.ownFolder": False}}, multi=False)
    _check_same(pipeline, name, Folder().load(parent["_id"], force=True)["diademaVariant"],
                kwargs["variant_params"])


def discard_if_empty(root, root_type, pipeline):
    """Toglie `derivatives/<pipeline>` se l'ha creata BIDS Hive e non ha nessun item nel sottoalbero; poi
    `derivatives/`, se creata da BIDS Hive e rimasta del tutto vuota."""
    top = find_path(root, root_type, ("derivatives", pipeline))
    if not top or not (top.get("diademaVariant") or {}).get("ownFolder"):
        return
    ids = [top["_id"]]
    for folder_id in ids:  # la lista cresce mentre la si scorre: visita tutto il sottoalbero
        ids += [f["_id"] for f in Folder().find({"parentId": folder_id, "parentCollection": "folder"},
                                                fields=["_id"])]
    if Item().findOne({"folderId": {"$in": ids}}):
        return
    Folder().remove(top)
    derivatives = Folder().load(top["parentId"], force=True, exc=False)
    if derivatives and derivatives.get("diademaOwnFolder") \
            and not Folder().findOne({"parentId": derivatives["_id"], "parentCollection": "folder"}) \
            and not Item().findOne({"folderId": derivatives["_id"]}):
        Folder().remove(derivatives)


def empty_leftovers(root, root_type):
    """(cartella, diademaVariant) delle `derivatives/<tool>-<impronta>` del tutto vuote prenotate dalle versioni
    senza `ownFolder` (le nuove le toglie `discard_if_empty`). Con una sottocartella o un item non si toccano."""
    top = find_path(root, root_type, ("derivatives",))
    if not top:
        return
    for folder in list(Folder().find({"parentId": top["_id"], "parentCollection": "folder",
                                      "diademaVariant": {"$exists": True}, "diademaVariant.ownFolder": None})):
        doc = folder["diademaVariant"]
        if re.fullmatch(r"[0-9a-f]{8}", str(doc.get("name"))) and folder["name"] == f"{doc.get('tool')}-{doc['name']}" \
                and not Folder().findOne({"parentId": folder["_id"], "parentCollection": "folder"}) \
                and not Item().findOne({"folderId": folder["_id"]}):
            yield folder, doc


def check_version(folder, raw):
    """Fissa la versione del tool sulla variante al primo caricamento; un'altra versione e' un 409."""
    version = short_version(raw)
    if not version or not folder or not folder.get("diademaVariant"):
        return
    Folder().update({"_id": folder["_id"], "diademaVariant.version": None},
                    {"$set": {"diademaVariant.version": version}}, multi=False)
    fixed = Folder().load(folder["_id"], force=True)["diademaVariant"]["version"]
    if fixed != version:
        raise RestException(f"Tool version changed: this variant was produced with {fixed}, the worker runs "
                            f"{version}. Choose a new variant name.", 409)


def existing_results(root, root_type, pipeline, names):
    """Risultati gia' presenti nella cartella della sessione (`names`) di una variante, o None.
    `modified`: file non scritti da un job o cambiati dopo (edit manuali)."""
    top = find_path(root, root_type, ("derivatives", pipeline, *names))
    if not top:
        return None
    # una query per livello di cartelle, poi una per gli item e una per i file
    ids, frontier = [top["_id"]], [top["_id"]]
    while frontier:
        frontier = [f["_id"] for f in Folder().find(
            {"parentId": {"$in": frontier}, "parentCollection": "folder"}, fields=["_id"])]
        ids += frontier
    items = list(Item().find({"folderId": {"$in": ids}}, fields=["diademaProvenance"]))
    attached = {}
    for f in File().find({"itemId": {"$in": [i["_id"] for i in items]}}, fields=["itemId"]):
        attached.setdefault(f["itemId"], []).append(str(f["_id"]))
    jobs, files, modified = {}, 0, 0
    for item in items:
        prov = item.get("diademaProvenance") or {}
        found = attached.get(item["_id"], [])
        if not found and not prov:  # upload fallito: item vuoto, niente da perdere
            continue
        files += 1
        if prov.get("jobId"):
            jobs[prov["jobId"]] = max(prov.get("uploaded") or "", jobs.get(prov["jobId"], ""))
        if found != [prov.get("fileId")]:
            modified += 1
    if not files:
        return None
    return {"files": files, "modified": modified,
            "jobs": [{"jobId": j, "date": d} for j, d in sorted(jobs.items(), key=lambda x: x[1], reverse=True)]}


def replace_message(pipeline, info):
    last = info["jobs"][0] if info["jobs"] else None
    by = f" (last job {last['jobId']}, {last['date'][:10]})" if last else ""
    edited = (f" {info['modified']} file(s) were added or changed outside a job (e.g. manual edits) and may be "
              "lost.") if info["modified"] else ""
    return f"Results already exist in derivatives/{pipeline}{by}: send replace=true to overwrite them.{edited}"


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _record(job):
    """La parte di provenienza comune a tutti i derivati di un job."""
    kwargs = job_kwargs(job)
    started = [t["time"] for t in job.get("timestamps") or [] if t.get("status") == JobStatus.RUNNING]
    file_ids = []  # input, sidecar e metadati ereditati: cio' che il worker ha letto
    for it in kwargs.get("inputs") or []:
        file_ids += [it.get("file_id"), *(s.get("file_id") for s in it.get("sidecars") or [])]
    file_ids += [a.get("file_id") for a in kwargs.get("aux") or []]
    sources = []
    for fid in dict.fromkeys(f for f in file_ids if f):
        f = File().load(fid, force=True, exc=False) or {}
        sources.append({"fileId": str(fid), "sha512": f.get("sha512")})  # None: file importato senza checksum
    return {
        "jobId": str(job["_id"]),
        # niente userId: chi ha lanciato resta in Girder (jobId), il file esce con i derivati
        "worker": job.get("diademaWorker"),
        "tool": job.get("tool"),
        "manifest": job.get("diademaManifest"),
        "variant": kwargs.get("variant"),
        "requested": kwargs.get("requested") or {},
        "effective": {k: kwargs[k] for k in ("params", "timeout") if kwargs.get(k) is not None},
        "sources": sources,
        "started": started[-1].isoformat() if started else None,
    }


def stamp(item, job, raw_version=None):
    """Provenienza sull'item appena caricato dal job (`item` e' quello di prima: porta `replaces`)."""
    old = item.get("diademaProvenance") or {}
    fid = next((str(f["_id"]) for f in Item().childFiles(item)), None)
    job_id = str(job["_id"])
    replaces = old.get("jobId") if old.get("jobId") != job_id else old.get("replaces")
    prov = {**_record(job), "toolVersion": short_version(raw_version), "uploaded": _now(), "fileId": fid,
            **({"replaces": replaces} if replaces else {})}
    Item().update({"_id": item["_id"]}, {"$set": {"diademaProvenance": prov}}, multi=False)
    Job().update({"_id": job["_id"]}, {"$addToSet": {"diademaOutputs": item["_id"]}}, multi=False)


def finish(job, raw_version):
    """A risultati registrati: fine e versione sugli item del job. Ritorna il documento del file di provenienza."""
    version, finished = short_version(raw_version), _now()
    job = Job().load(job["_id"], force=True)
    ids = job.get("diademaOutputs") or []
    Item().update({"_id": {"$in": ids}, "diademaProvenance.jobId": str(job["_id"])},
                  {"$set": {"diademaProvenance.finished": finished, "diademaProvenance.toolVersion": version}})
    outputs = []
    for item in Item().find({"_id": {"$in": ids}}, sort=[("name", 1)]):
        prov = item.get("diademaProvenance") or {}
        for f in Item().childFiles(item):
            outputs.append({"itemId": str(item["_id"]), "name": f["name"], "sha512": f.get("sha512"),
                            "uploaded": prov.get("uploaded"),
                            **({"replaces": prov["replaces"]} if prov.get("replaces") else {})})
    return {**_record(job), "toolVersion": version, "finished": finished, "outputs": outputs}
