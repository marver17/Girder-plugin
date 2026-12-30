"""Helper BIDS usati dalle route (etichette, file e modalita' di una sessione).

L'unita' di acquisizione (`is_unit`) lavora sui modelli Girder; le funzioni `bids_*` con un GirderClient
sul loopback (`rest._internal_api_url`).
"""

import contextlib
import contextvars
import logging
import re

from girder.models.folder import Folder
from girder.models.item import Item

logger = logging.getLogger(__name__)

SESSION_FOLDER_NAME_RE = re.compile(r"^ses-([a-zA-Z0-9]+)$", re.IGNORECASE)
SUBJECT_FOLDER_NAME_RE = re.compile(r"^sub-([a-zA-Z0-9]+)$", re.IGNORECASE)
DATATYPES = ("anat", "func", "dwi", "fmap", "perf", "pet")
SKIP_DIRS = ("derivatives", "sourcedata", "code")  # non fanno parte del dataset grezzo

_BIDS_MODALITY_DATATYPE = {
    "t1w": "anat",
    "t2w": "anat",
    "flair": "anat",
    "pdw": "anat",
    "t2star": "anat",
    "bold": "func",
    "dwi": "dwi",
    "asl": "perf",
}


_memo = contextvars.ContextVar("bids_hive_memo", default=None)


@contextlib.contextmanager
def memo():
    """Dentro il blocco (un batch: un solo utente, che non scrive nel grezzo) le letture ripetute sugli antenati
    comuni delle sessioni si fanno una volta sola. Usabile anche come decoratore."""
    token = _memo.set({})
    try:
        yield
    finally:
        _memo.reset(token)


def cached(key, read):
    """`read()`, ricordato per `key` dentro `memo()`; fuori legge sempre."""
    cache = _memo.get()
    if cache is None:
        return read()
    if key not in cache:
        cache[key] = read()
    return cache[key]


def load_folder(folder_id):
    """Cartella senza controllo dei permessi, per risalire l'albero; non va modificata."""
    return cached(("folder", folder_id), lambda: Folder().load(folder_id, force=True, exc=False))


def is_dataset_root(folder):
    """True se la cartella contiene dataset_description.json (radice BIDS)."""
    return cached(("root", folder["_id"]), lambda: Item().findOne(
        {"folderId": folder["_id"], "name": "dataset_description.json"}) is not None)


def _in_skipped_dir(folder, max_levels=32):
    """True se la cartella sta dentro una di SKIP_DIRS, sotto la radice del dataset: la cartella piu' in alto con
    dataset_description.json (non derivatives/<pipeline>, che ne ha uno suo), se manca collection o utente."""
    names, below_root = [], None
    for _ in range(max_levels):
        if folder.get("parentCollection", "folder") != "folder":
            break
        folder = load_folder(folder["parentId"])
        if not folder:
            break
        if is_dataset_root(folder):
            below_root = len(names)
        names.append(folder.get("name"))
    return any(n in SKIP_DIRS for n in names[:below_root])


def is_unit(folder):
    """True se la cartella e' un'unita' di acquisizione: ses-*, oppure sub-* con cartelle di datatype
    e nessuna ses-* (un soggetto misto non e' un'unita'). Mai dentro SKIP_DIRS."""
    name = folder.get("name") or ""
    session = SESSION_FOLDER_NAME_RE.match(name)
    if not (session or SUBJECT_FOLDER_NAME_RE.match(name)) or _in_skipped_dir(folder):
        return False
    if session:
        return True
    children = [f["name"] for f in Folder().find(
        {"parentId": folder["_id"], "parentCollection": "folder"}, fields=["name"])]
    return (not any(SESSION_FOLDER_NAME_RE.match(c) for c in children)
            and any(c in DATATYPES for c in children))


def unit_error(folder):
    """Perche' non si puo' lanciare sulla cartella, o None: ses-* (per nome, come sempre) o sub-* senza sessioni."""
    name = folder.get("name") or ""
    if SESSION_FOLDER_NAME_RE.match(name) or is_unit(folder):
        return None
    if not SUBJECT_FOLDER_NAME_RE.match(name):
        return "The folder is not a BIDS subject or session (sub-*, ses-*)"
    children = [f["name"] for f in Folder().find(
        {"parentId": folder["_id"], "parentCollection": "folder"}, fields=["name"])]
    sessions = any(SESSION_FOLDER_NAME_RE.match(c) for c in children)
    data = any(c in DATATYPES for c in children)
    if sessions and data:
        return (f"Subject {name} mixes session folders (ses-*) and data folders (anat/, func/, ...). "
                "Move the data folders into a ses-* folder")
    if sessions:
        return f"Subject {name} has sessions: run the tool on a session (ses-*)"
    if data:
        return f"Subject {name} is inside derivatives/, sourcedata/ or code/: it is not raw data"
    return f"Subject {name} has no data folders (anat/, func/, ...) and no sessions"


def direct_data_folders(folder):
    """Cartelle di datatype dirette di un soggetto misto (con anche ses-*): restano fuori da ogni lancio."""
    if not SUBJECT_FOLDER_NAME_RE.match(folder.get("name") or ""):
        return []
    children = list(Folder().find({"parentId": folder["_id"], "parentCollection": "folder"}))
    if not any(SESSION_FOLDER_NAME_RE.match(c["name"]) for c in children):
        return []
    direct = [c for c in children if c["name"] in DATATYPES]
    # nei derivati (es. fmriprep) anat/ accanto alle ses-* e' normale: nessun avviso
    return direct if direct and not _in_skipped_dir(folder) else []


def session_label(folder):
    """Etichetta di sessione (senza 'ses-') della cartella, o None se non e' una ses-*."""
    m = SESSION_FOLDER_NAME_RE.match(folder.get("name") or "")
    return m.group(1) if m else None


def bids_prefix(pl, sl=None):
    """Prefisso dei nomi BIDS: `sub-<pl>_` e, se c'e' una sessione, `ses-<sl>_`."""
    return f"sub-{pl}_" + (f"ses-{sl}_" if sl else "")


def get_nifti_file_from_item(gc, item_id):
    """
    Restituisce il file NIfTI (.nii.gz o .nii) dentro un item Girder.
    Un item BIDS tipicamente contiene sia il NIfTI che il JSON sidecar:
    questa funzione trova specificamente il file NIfTI evitando di restituire il JSON.
    Ritorna il dict del file, o None se non trovato.
    """
    try:
        files = gc.get(f"item/{item_id}/files", parameters={"limit": 20})
        for f in files:
            fname = f.get("name", "").lower()
            if fname.endswith(".nii.gz") or fname.endswith(".nii"):
                return f
    except Exception as exc:
        logger.warning("[bids] get_nifti_file_from_item item=%s failed: %s", item_id, exc)
    return None


def bids_list_session_files(gc, folder_id):
    """
    Elenca gli item NIfTI dentro una cartella sessione BIDS (ricorsivo).
    Rileva item NIfTI sia dal nome dell'item (se include .nii/.nii.gz)
    sia cercando il file NIfTI all'interno dell'item (per item con nome
    senza estensione che contengono NIfTI + JSON sidecar).
    """
    nifti_items = []

    def _collect(fid):
        items = gc.get("item", parameters={"folderId": fid, "limit": 200})
        for item in items:
            name = item.get("name", "")
            # Caso 1: il nome item termina in .nii/.nii.gz
            if name.lower().endswith((".nii.gz", ".nii")):
                nifti_items.append(item)
                continue
            # Caso 2: item senza estensione che contiene NIfTI + JSON
            # (struttura BIDS tipica: item "sub-001_T1w" con file .nii.gz e .json)
            modality, _ = bids_detect_modality(name)
            if modality:
                nifti_file = get_nifti_file_from_item(gc, str(item["_id"]))
                if nifti_file:
                    nifti_items.append(item)

        subfolders = gc.get(
            "folder",
            parameters={"parentType": "folder", "parentId": fid, "limit": 50},
        )
        for sf in subfolders:
            if sf.get("name") not in SKIP_DIRS:
                _collect(str(sf["_id"]))

    try:
        _collect(folder_id)
    except Exception as exc:
        logger.warning("[bids] bids_list_session_files failed: %s", exc)
    return nifti_items


def bids_detect_modality(item_name):
    """
    Rileva la modalità BIDS dal nome del file NIfTI.
    Restituisce (modality, datatype) o (None, None) se non riconosciuto.
    Esempio: 'sub-001_ses-01_T1w.nii.gz' → ('T1w', 'anat')
    """
    stem = item_name
    for ext in (".nii.gz", ".nii"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    # la modalità è il suffisso BIDS, cioè solo l'ultimo componente dopo '_': `_FLAIR_roi` è una maschera, non una FLAIR (#100)
    suffix = stem.rsplit("_", 1)[-1]
    if suffix.lower() in _BIDS_MODALITY_DATATYPE:
        return suffix, _BIDS_MODALITY_DATATYPE[suffix.lower()]
    return None, None


def bids_resolve_session_label(gc, folder_id):
    """
    Rileva il BIDS session label (ses-XX) dalla cartella o dalla gerarchia.
    Restituisce il label senza prefisso 'ses-' (es. '01'), o None se nel percorso non c'e' una sessione.
    """
    # Gli errori di rete si propagano: un None per errore farebbe caricare i derivati senza ses-.
    fid = folder_id
    for _ in range(6):
        if not fid:
            break
        doc = gc.get(f"folder/{fid}")
        label = session_label(doc)
        if label:
            return label
        if doc.get("parentCollection", "folder") != "folder":
            break
        fid = str(doc.get("parentId", ""))
    return None


def bids_resolve_participant_label_from_folder(gc, folder_id, hint=None):
    """
    Determina il BIDS participant label partendo da una cartella anziché da un item.
    Risale la gerarchia cercando sub-XXX; "" se non c'e' (mai un'etichetta inventata).
    """
    hint = (hint or "").strip()
    if hint:
        if hint.lower().startswith("sub-"):
            hint = hint[4:]
        return re.sub(r"[^a-zA-Z0-9]", "", hint)
    try:
        fid = folder_id
        for _ in range(10):
            if not fid:
                break
            doc = gc.get(f"folder/{fid}")
            m = SUBJECT_FOLDER_NAME_RE.match(doc.get("name", ""))
            if m:
                return m.group(1)
            if doc.get("parentCollection", "folder") != "folder":
                break
            fid = str(doc.get("parentId", ""))
    except Exception as exc:
        logger.warning("[bids] bids_resolve_participant_label_from_folder failed: %s", exc)
    return ""
