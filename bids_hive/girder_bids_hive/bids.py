"""Helper BIDS usati dalle route (etichette, file e modalita' di una sessione).

Lavorano con un GirderClient sul loopback (`rest._internal_api_url`).
"""

import logging
import re

logger = logging.getLogger(__name__)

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


def bids_resolve_participant_label(gc, item_id, hint=None):
    """
    Determina il BIDS participant label per un item Girder.

    Strategia (in ordine):
      1. ``hint`` esplicito (se non vuoto) – rimuove eventuale prefisso "sub-"
      2. Pattern ``sub-XXX`` nel nome del file/item
      3. Cartelle padre in gerarchia (risale fino a 8 livelli, cerca ``sub-XXX``)
      4. Fallback: stem del filename sanitizzato (solo [a-zA-Z0-9]), max 32 char

    Returns:
        str: participant label (senza prefisso ``sub-``)
    """
    hint = (hint or "").strip()
    if hint:
        # Rimuovi prefisso "sub-" se l'utente lo ha incluso per comodità
        if hint.lower().startswith("sub-"):
            hint = hint[4:]
        safe = re.sub(r"[^a-zA-Z0-9]", "", hint)
        return safe or "001"

    try:
        item_doc = gc.get(f"item/{item_id}")
        item_name = item_doc.get("name", "")

        # 1. Cerca sub-XXX nel nome file (es. sub-003_T1w.nii.gz)
        m = re.search(r"(?:^|[_\-.])sub[-_]([a-zA-Z0-9]+)", item_name, re.IGNORECASE)
        if m:
            logger.debug("[bids] participant_label from filename: %s", m.group(1))
            return m.group(1)

        # 2. Risali la gerarchia folder cercando sub-XXX
        folder_id = str(item_doc.get("folderId", ""))
        for _ in range(8):
            if not folder_id:
                break
            folder_doc = gc.get(f"folder/{folder_id}")
            folder_name = folder_doc.get("name", "")
            m = re.match(r"^sub[-_]([a-zA-Z0-9]+)$", folder_name, re.IGNORECASE)
            if m:
                logger.debug(
                    "[bids] participant_label from folder '%s': %s",
                    folder_name,
                    m.group(1),
                )
                return m.group(1)
            parent_type = folder_doc.get("parentCollection", "folder")
            if parent_type != "folder":
                break
            folder_id = str(folder_doc.get("parentId", ""))

        # 3. Fallback: stem del filename
        stem = item_name
        for ext in (".nii.gz", ".nii", ".json", ".tsv", ".csv", ".dcm"):
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
                break
        safe = re.sub(r"[^a-zA-Z0-9]", "", stem)
        if safe:
            logger.debug("[bids] participant_label from filename stem: %s", safe[:32])
            return safe[:32]

    except Exception as exc:
        logger.warning("[bids] bids_resolve_participant_label failed: %s", exc)

    return "001"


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
    # Prende l'ultimo componente dopo '_'
    parts = re.split(r"[_\-]", stem)
    for part in reversed(parts):
        lower = part.lower()
        if lower in _BIDS_MODALITY_DATATYPE:
            return part, _BIDS_MODALITY_DATATYPE[lower]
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
        m = re.match(r"^ses[-_]([a-zA-Z0-9]+)$", doc.get("name", ""), re.IGNORECASE)
        if m:
            return m.group(1)
        if doc.get("parentCollection", "folder") != "folder":
            break
        fid = str(doc.get("parentId", ""))
    return None


def bids_resolve_participant_label_from_folder(gc, folder_id, hint=None):
    """
    Determina il BIDS participant label partendo da una cartella anziché da un item.
    Risale la gerarchia cercando sub-XXX.
    """
    hint = (hint or "").strip()
    if hint:
        if hint.lower().startswith("sub-"):
            hint = hint[4:]
        return re.sub(r"[^a-zA-Z0-9]", "", hint) or "001"
    try:
        fid = folder_id
        for _ in range(10):
            if not fid:
                break
            doc = gc.get(f"folder/{fid}")
            m = re.match(r"^sub[-_]([a-zA-Z0-9]+)$", doc.get("name", ""), re.IGNORECASE)
            if m:
                return m.group(1)
            if doc.get("parentCollection", "folder") != "folder":
                break
            fid = str(doc.get("parentId", ""))
    except Exception as exc:
        logger.warning("[bids] bids_resolve_participant_label_from_folder failed: %s", exc)
    return "001"
