"""
Route di bids_import (I1). Lo staging e' una cartella nello spazio dell'utente, privata: nessuno la vede
finche' non viene promossa. La promozione la sposta nella destinazione con i permessi della destinazione,
come se fosse stata creata li'. Nei log di processo solo ID: i nomi dei file sono dati clinici.
"""
import datetime
import logging
import re

from girder import events
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource, filtermodel, setResponseHeader
from girder.constants import AccessType, TokenScope
from girder.exceptions import RestException
from girder.models.collection import Collection
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item

from .check import OTHER_TOP_DIRS, check_paths, gzip_intact
from .dataset import _reindex, index_dataset, read_description
from .summary import summaries

logger = logging.getLogger("girder.plugins.bids_import")

STAGING_ROOT = "BIDS staging"
# Validazione (I4): job bids-validator di BIDS Hive sull'intero dataset (staging o dataset indicizzato)
VALIDATOR = "bids-validator"
TARGET_KIND = "bids_import.dataset"
# shortcut: limite fisso, contato su tutto il sottoalbero compresi i derivati che il worker non scarica (anche il
# suo controllo del disco); da rendere un'impostazione ed escludere derivatives/ se si arriva a dataset cosi' grandi
MAX_VALIDATION_BYTES = 200 * 1024**3
_DATASET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_NIFTI = (".nii.gz", ".nii")
CLAIM_TIMEOUT = datetime.timedelta(minutes=30)


def _destination(user, dest_type, dest_id, level=AccessType.WRITE):
    model = {"folder": Folder, "collection": Collection}.get(dest_type)
    if model is None:
        raise RestException("destinationType must be folder or collection.")
    return model().load(dest_id, user=user, level=level, exc=True)


def _check_free_name(dest, dest_type, name, own_id=None):
    # own_id: una promozione interrotta dopo lo spostamento si puo' ripetere (la cartella e' gia' li')
    taken = Folder().findOne({"parentId": dest["_id"], "parentCollection": dest_type, "name": name,
                              "_id": {"$ne": own_id}})
    if dest_type == "folder":  # in una cartella anche un item omonimo blocca il nome
        taken = taken or Item().findOne({"folderId": dest["_id"], "name": name})
    if taken:
        raise RestException(f"The destination already contains {name}.", 409)


def _staging_info(folder):
    info = folder.get("bidsImport")
    if not isinstance(info, dict):
        raise RestException("Not a BIDS staging folder.")
    if info.get("promoted"):
        raise RestException("This dataset has already been promoted.", 409)
    return info


def _subfolders(folder):
    # senza filtro di permessi (childFolders con user=None vede solo le cartelle pubbliche): la route ha
    # gia' controllato l'accesso alla radice dello staging
    return Folder().find({"parentId": folder["_id"], "parentCollection": "folder"})


def _require_admin_subtree(folder, user):
    """
    La promozione riscrive l'ACL di tutto il sottoalbero: ogni cartella deve essere amministrabile da chi
    promuove (una cartella spostata nello staging da un'altra collection con solo WRITE non lo e').
    """
    for sub in _subfolders(folder):
        if not Folder().hasAccess(sub, user, AccessType.ADMIN):
            raise RestException("The staging folder contains folders you cannot administer.", 403)
        _require_admin_subtree(sub, user)


def _apply_access(folder, access, public):
    """
    ACL della destinazione su tutto il sottoalbero (la ricorsione di Girder filtra per l'utente).
    shortcut: flag di accesso e publicFlags non copiati (nessun flag registrato nel deploy), da gestire se
    un plugin ne registra.
    """
    folder = Folder().setAccessList(folder, access, save=True, setPublic=public)
    for sub in _subfolders(folder):
        _apply_access(sub, access, public)
    return folder


def _walk(folder, prefix=""):
    """(percorso relativo, item) di tutti gli item sotto `folder`."""
    for item in Folder().childItems(folder):
        yield prefix + item["name"], item
    for sub in _subfolders(folder):
        yield from _walk(sub, f"{prefix}{sub['name']}/")


def _check(folder):
    items = list(_walk(folder))
    report = check_paths([path for path, _ in items], read_description(folder))
    for path, item in items:
        if not path.lower().endswith(".nii.gz") or path.split("/")[0] in OTHER_TOP_DIRS:
            continue
        for file in Item().childFiles(item):
            if file.get("linkUrl") or not file["name"].lower().endswith(".nii.gz"):
                continue  # un link non ha byte da controllare
            try:
                with File().open(file) as f:
                    code = None if gzip_intact(f) else "CORRUPT_GZIP"
            except Exception:  # assetstore irraggiungibile o file mancante: avviso, non un 500
                logger.warning("unreadable file %s in staging", file["_id"])
                code = "UNREADABLE_FILE"
            if code:
                report["warnings"].append({"code": code, "path": path})
    return report


def _group_sidecars(folder):
    """
    Ogni `X.json` finisce nell'item del suo `X.nii[.gz]` (stessa cartella): l'upload di Girder crea un item
    per file, mentre l'ingest dei NIfTI e le pipeline leggono il sidecar dallo stesso item.
    Ritorna i file NIfTI degli item che hanno ricevuto un sidecar.
    """
    grouped = []
    items = {i["name"].lower(): i for i in Folder().childItems(folder)}
    for name, item in list(items.items()):
        stem = name[: -len(".json")] if name.endswith(".json") else None
        target = next((items[stem + ext] for ext in _NIFTI if stem and stem + ext in items), None)
        if target is None:
            continue
        for file in list(Item().childFiles(item)):
            file["itemId"] = target["_id"]
            File().save(file, validate=False)
        # prima a zero (propaga il negativo a cartella e radice), poi via: altrimenti le dimensioni si
        # contano due volte, perche' Item.remove non le decrementa per un item senza file
        Item().recalculateSize(item)
        Item().remove(item)
        Item().recalculateSize(target)
        nifti = next((f for f in Item().childFiles(target) if f["name"].lower().endswith(_NIFTI)), None)
        if nifti is not None:
            grouped.append(nifti)
    for sub in _subfolders(folder):
        grouped += _group_sidecars(sub)
    return grouped


def _validation_target(folder, user):
    """Bersaglio valido: uno staging (promosso o no) o la radice di un dataset indicizzato."""
    if not isinstance(folder.get("bidsImport"), dict) and not folder.get("bids"):
        raise RestException("Not a BIDS dataset: validate a staging folder or an indexed dataset root.")


def _targets():
    """L'interfaccia pubblica di BIDS Hive, con il bersaglio registrato; 501 se BIDS Hive non e' caricato
    (bids_import funziona lo stesso, senza validazione)."""
    from girder.plugin import loadedPlugins

    if "bids_hive" not in loadedPlugins():
        raise RestException("Validation is not available: the BIDS Hive plugin is not installed.", 501)
    from girder_bids_hive import targets

    # registrazione qui e non in load(): l'ordine di caricamento dei plugin non e' garantito
    targets.register_target(TARGET_KIND, tools=(VALIDATOR,), check=_validation_target,
                            max_bytes=MAX_VALIDATION_BYTES)
    return targets


class BidsImportResource(Resource):
    def __init__(self):
        super().__init__()
        self.resourceName = "bids_import"
        self.route("POST", ("staging",), self.createStaging)
        self.route("GET", ("staging", ":id", "check"), self.checkStaging)
        self.route("POST", ("staging", ":id", "promote"), self.promoteStaging)
        self.route("GET", ("dataset", ":id"), self.getDataset)
        self.route("POST", ("dataset", ":id", "index"), self.indexDataset)
        self.route("GET", ("datasets",), self.findDatasets)
        self.route("POST", ("dataset", ":id", "validate"), self.validateDataset)
        self.route("POST", ("dataset", ":id", "validate", "cancel"), self.cancelValidation)
        self.route("GET", ("dataset", ":id", "validation"), self.getValidation)

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Validates the whole dataset with bids-validator (a BIDS Hive job).")
        .notes("Errors found by the validator are warnings: they never block the promotion. The report goes "
               "to derivatives/bids-validator/reports/ of the dataset, a summary to the validation state.")
        .modelParam("id", "A staging folder or an indexed dataset root.", model=Folder, level=AccessType.WRITE)
        .param("force", "Relaunch even if a validation is running.", dataType="boolean", default=False,
               required=False)
        .errorResponse("Not a BIDS dataset, or the validator is not approved.", 400)
        .errorResponse("A validation is already running.", 409)
        .errorResponse("The dataset is too large.", 413)
        .errorResponse("BIDS Hive is not installed.", 501)
    )
    def validateDataset(self, folder, force):
        out = _targets().launch(TARGET_KIND, folder, VALIDATOR, self.getCurrentUser(), force=force)
        logger.info("validation of folder %s queued (job %s)", folder["_id"], out["job_id"])
        return out

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Cancels the running validation of a dataset.")
        .modelParam("id", "The dataset folder.", model=Folder, level=AccessType.WRITE)
        .param("jobId", "Cancel only if this is still the current validation job", required=False)
        .errorResponse("No validation running.", 400)
        .errorResponse("The job is not the current one", 409)
    )
    def cancelValidation(self, folder, jobId):
        return _targets().cancel(TARGET_KIND, folder, VALIDATOR, self.getCurrentUser(), job_id=jobId)

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("State and summary of the last validation of a dataset ({} if never validated).")
        .modelParam("id", "The dataset folder.", model=Folder, level=AccessType.READ)
    )
    def getValidation(self, folder):
        # stato scritto da BIDS Hive in folder.diadema.<tool>: lo legge chi ha READ, come i derivati
        return ((folder.get("diadema") or {}).get(VALIDATOR)) or {}

    @access.user(scope=TokenScope.DATA_WRITE)
    @filtermodel(model=Folder)
    @autoDescribeRoute(
        Description("Create a private staging folder for a BIDS dataset.")
        .notes("Upload the dataset into the returned folder, then check and promote it.")
        .param("name", "Dataset folder name at the destination.")
        .param("destinationType", "folder or collection.", enum=["folder", "collection"])
        .param("destinationId", "Where the dataset goes when promoted (WRITE required).")
        .errorResponse("Invalid name or destination.", 400)
        .errorResponse("Write access denied on the destination.", 403)
        .errorResponse("The destination already has a folder with that name.", 409)
    )
    def createStaging(self, name, destinationType, destinationId):
        user = self.getCurrentUser()
        if not _DATASET_NAME.fullmatch(name):
            raise RestException("Dataset name: letters, digits, '.', '_' or '-', at most 100 characters.")
        dest = _destination(user, destinationType, destinationId)
        _check_free_name(dest, destinationType, name)
        root = Folder().createFolder(user, STAGING_ROOT, parentType="user", public=False, creator=user,
                                     reuseExisting=True)
        folder = Folder().createFolder(root, name, parentType="folder", public=False, creator=user,
                                       allowRename=True)
        # privata davvero: se l'utente ha condiviso "BIDS staging", lo staging non ne eredita gli accessi
        folder = Folder().setAccessList(folder, {"users": [{"id": user["_id"], "level": AccessType.ADMIN,
                                                            "flags": []}], "groups": []}, save=True)
        folder["bidsImport"] = {
            "name": name,
            "destinationType": destinationType,
            "destinationId": dest["_id"],
            "created": datetime.datetime.now(datetime.timezone.utc),
        }
        folder = Folder().save(folder)
        logger.info("BIDS staging %s created by user %s", folder["_id"], user["_id"])
        return folder

    @access.user(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("Check the BIDS structure of a staging folder and the integrity of its .nii.gz files.")
        .notes("Problems are warnings: they do not block the promotion.")
        .modelParam("id", "The staging folder.", model=Folder, level=AccessType.WRITE)
        .errorResponse("Not a staging folder.", 400)
    )
    def checkStaging(self, folder):
        _staging_info(folder)
        return _check(folder)

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Promote a staging folder into its destination.")
        .notes("The dataset takes the destination's permissions. Structure problems come back as warnings.")
        .modelParam("id", "The staging folder.", model=Folder, level=AccessType.ADMIN)
        .errorResponse("Not a staging folder.", 400)
        .errorResponse("Write access denied on the destination.", 403)
        .errorResponse("Already promoted, or name taken at the destination.", 409)
    )
    def promoteStaging(self, folder):
        user = self.getCurrentUser()
        info = _staging_info(folder)
        # WRITE ricontrollato ora: i permessi sulla destinazione possono essere cambiati dopo lo staging
        dest = _destination(user, info["destinationType"], info["destinationId"])
        _check_free_name(dest, info["destinationType"], info["name"], own_id=folder["_id"])
        _require_admin_subtree(folder, user)

        # claim atomico: una sola promozione alla volta, rilasciato se fallisce; scade dopo CLAIM_TIMEOUT,
        # cosi' un processo morto a meta' non blocca lo staging
        now = datetime.datetime.now(datetime.timezone.utc)
        claim = Folder().update({"_id": folder["_id"], "bidsImport.promoted": {"$exists": False},
                                 "$or": [{"bidsImport.promoting": {"$exists": False}},
                                         {"bidsImport.promoting": {"$lt": now - CLAIM_TIMEOUT}}]},
                                {"$set": {"bidsImport.promoting": now}})
        if not claim.matched_count:
            raise RestException("A promotion of this dataset is already running.", 409)
        try:
            return self._promote(folder, info, dest, user)
        except Exception:
            # solo il proprio claim: se un'altra richiesta e' subentrata dopo la scadenza, non lo tocca
            # shortcut: senza heartbeat oltre CLAIM_TIMEOUT due promozioni possono girare insieme; heartbeat se servono dataset molto lenti
            Folder().update({"_id": folder["_id"], "bidsImport.promoting": now},
                            {"$unset": {"bidsImport.promoting": ""}})
            raise

    def _promote(self, folder, info, dest, user):
        report = _check(folder)
        grouped = _group_sidecars(folder)

        folder = Folder().load(folder["_id"], force=True)
        folder["name"] = info["name"]
        folder = Folder().move(folder, dest, info["destinationType"])
        # i permessi della destinazione, su tutto il sottoalbero: come se il dataset fosse nato li'
        folder = _apply_access(folder, dest.get("access", {}), bool(dest.get("public")))
        folder["bidsImport"] = {**{k: v for k, v in info.items() if k != "promoting"}, "promoted": datetime.datetime.now(datetime.timezone.utc),
                                "warnings": len(report["warnings"]), "subjects": report["subjects"],
                                "sessions": report["sessions"], "files": report["files"]}
        folder = Folder().save(folder)
        # dopo il save: il documento caricato prima non deve sovrascrivere `bids`. Se l'indice fallisce la
        # promozione e l'ingest vanno avanti (si rifa' con POST .../index)
        _reindex(folder["_id"])
        folder = Folder().load(folder["_id"], force=True)

        # ingest dei NIfTI che ora hanno il sidecar nello stesso item (nifti_viewer ascolta data.process).
        # info ridotta a file e assetstore: un listener che legge anche `upload` qui non lo trova
        for nifti in grouped:
            events.trigger("data.process", {"file": nifti, "assetstore": None})
        logger.info("BIDS staging %s promoted by user %s (%d warnings)", folder["_id"], user["_id"],
                    len(report["warnings"]))
        return {"folder": Folder().filter(folder, user), **report}

    @access.public(scope=TokenScope.DATA_READ)
    @autoDescribeRoute(
        Description("BIDS description of a dataset folder, as indexed from its dataset_description.json.")
        .notes("present=false when the folder is not a BIDS dataset root (or was never indexed).")
        .modelParam("id", "The dataset root folder.", model=Folder, level=AccessType.READ)
    )
    def getDataset(self, folder):
        bids = folder.get("bids")
        return {"folderId": folder["_id"], "present": bids is not None, **(bids or {})}

    @access.user(scope=TokenScope.DATA_WRITE)
    @autoDescribeRoute(
        Description("Read dataset_description.json again and update the dataset index.")
        .modelParam("id", "The dataset root folder.", model=Folder, level=AccessType.WRITE)
    )
    def indexDataset(self, folder):
        bids = index_dataset(folder)
        return {"folderId": folder["_id"], "present": bids is not None, **(bids or {})}

    @access.public(scope=TokenScope.DATA_READ)
    @filtermodel(model=Folder, addFields={"summary"})
    @autoDescribeRoute(
        Description("Find BIDS datasets you can read.")
        .notes("Filters combine with AND. The result is the dataset folders with their `bids` field and a "
               "`summary` computed on what you can read: subjects, sessions, datatypes (NIfTI images per "
               "datatype), sizeBytes (root files and sub-* folders, without derivatives, sourcedata, code) and the last validation. For "
               "derivatives only subjects (from participants.tsv) and validation are set.")
        .param("datasetType", "raw or derivative.", required=False, enum=["raw", "derivative"])
        .param("name", "Substring of the dataset Name (case-insensitive).", required=False)
        .param("bidsVersion", "Exact BIDSVersion.", required=False)
        .param("generatedBy", "Pipeline name in GeneratedBy (exact).", required=False)
        .param("minParticipants", "At least this many participants (participants.tsv).", required=False,
               dataType="integer")
        .param("hasColumn", "participants.tsv has this column (e.g. age, sex, group).", required=False)
        .param("includeStaging", "Also list staging folders not yet promoted.", required=False,
               dataType="boolean", default=False)
        .param("summary", "Add the `summary` of each dataset.", required=False, dataType="boolean",
               default=True)
        .pagingParams(defaultSort="bids.description.Name")
    )
    def findDatasets(self, datasetType, name, bidsVersion, generatedBy, minParticipants, hasColumn,
                     includeStaging, summary, limit, offset, sort):
        q = {"bids": {"$exists": True}}
        if minParticipants is not None:
            q["bids.participants.count"] = {"$gte": minParticipants}
        if hasColumn:
            q["bids.participants.columns.name"] = hasColumn
        if not includeStaging:  # uno staging non e' ancora un dataset pubblicato
            q["$or"] = [{"bidsImport": {"$exists": False}}, {"bidsImport.promoted": {"$exists": True}}]
        if datasetType:
            q["bids.description.DatasetType"] = datasetType
        if name:
            q["bids.description.Name"] = {"$regex": re.escape(name), "$options": "i"}
        if bidsVersion:
            q["bids.description.BIDSVersion"] = bidsVersion
        if generatedBy:
            q["bids.description.GeneratedBy.Name"] = generatedBy
        user = self.getCurrentUser()
        cursor = Folder().findWithPermissions(q, sort=sort, user=user, level=AccessType.READ, limit=limit,
                                              offset=offset)
        if not summary:
            return cursor
        docs = list(cursor)
        # con una lista filtermodel non mette il totale: stesso header che metterebbe per il cursore
        count = getattr(cursor, "count_documents", None) or getattr(cursor, "count", None)
        if count:
            setResponseHeader("Girder-Total-Count", count())
        found = summaries(docs, user)
        return [{**d, "summary": found[d["_id"]]} for d in docs]
