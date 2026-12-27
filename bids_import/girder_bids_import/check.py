"""
Controllo strutturale BIDS (I1), senza Girder: sui nomi (percorsi relativi dei file della cartella di
staging -> avvisi) e sull'integrita' dei .nii.gz (`gzip_intact`). Gli errori non bloccano la promozione (decisione del 2026-12-23): la
validazione completa (bids-validator) e' del worker (I4).
"""
import gzip
import io
import re
import struct
import zlib

LABEL = r"[A-Za-z0-9]+"
DATATYPES = frozenset({"anat", "func", "dwi", "fmap", "perf", "pet", "meg", "eeg", "ieeg", "beh",
                       "micr", "nirs", "motion"})
# cartelle di primo livello che BIDS ammette e che qui non si controllano dentro
OTHER_TOP_DIRS = frozenset({"derivatives", "sourcedata", "code", "phenotype", "stimuli"})
_TOP_FILE = re.compile(r"(README(\.\w+)?|CHANGES|LICENSE|CITATION\.cff|\.bidsignore|[^/]+\.(json|tsv))")
_ENTITY_NAME = re.compile(rf"sub-{LABEL}(_[a-z]+-{LABEL})*_[A-Za-z0-9]+(\.[A-Za-z0-9]+)+")
# shortcut: .bidsignore non viene applicato e le cartelle-file (*.ds MEG, *.ome.zarr) danno avviso; da
# gestire con il bids-validator del worker (I4)


def _nifti_bytes(head):
    """Byte non compressi attesi (vox_offset + voxel) dall'header NIfTI-1/2; None se non e' riconoscibile."""
    for endian in "<>":
        try:
            size = struct.unpack_from(endian + "i", head)[0]
            if size == 348:
                dim = struct.unpack_from(endian + "8h", head, 40)
                bitpix = struct.unpack_from(endian + "h", head, 72)[0]
                offset = int(struct.unpack_from(endian + "f", head, 108)[0])
            elif size == 540:
                bitpix = struct.unpack_from(endian + "h", head, 14)[0]
                dim = struct.unpack_from(endian + "8q", head, 16)
                offset = struct.unpack_from(endian + "q", head, 168)[0]
            else:
                continue
        except (struct.error, ValueError, OverflowError):
            return None
        if not 1 <= dim[0] <= 7:
            return None
        voxels = 1
        for n in dim[1:dim[0] + 1]:
            voxels *= n
        return offset + voxels * bitpix // 8
    return None


def gzip_intact(f):
    """
    False se il flusso gzip (un .nii.gz) e' troncato o corrotto. Di norma legge solo l'header NIfTI e gli ultimi
    4 byte (ISIZE, la lunghezza non compressa); se non tornano (file troncato, ma anche gzip a piu' membri)
    decomprime tutto a blocchi, che verifica CRC e fine del flusso.
    """
    try:
        expected = _nifti_bytes(gzip.GzipFile(fileobj=f).read(540))
        if expected is not None:
            f.seek(-4, io.SEEK_END)
            if int.from_bytes(f.read(4), "little") == expected % 2**32:
                return True
        # shortcut: un CRC sbagliato a lunghezza giusta non si vede; file sospetti grandi rallentano la richiesta
        # (job sul worker se diventa un problema)
        f.seek(0)
        stream = gzip.GzipFile(fileobj=f)
        while stream.read(1 << 20):
            pass
    except (OSError, EOFError, zlib.error):
        return False
    return True


def check_paths(paths, description):
    """
    :param paths: percorsi relativi dei file ("sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz").
    :param description: contenuto di dataset_description.json (dict), None se assente, False se illeggibile.
    :returns: {"warnings": [{"code", "path"}], "subjects", "sessions", "files"}.
    """
    warnings, subjects, sessions = [], set(), set()

    def warn(code, path=""):
        warnings.append({"code": code, "path": path})

    if description is None:
        warn("MISSING_DATASET_DESCRIPTION", "dataset_description.json")
    elif not (isinstance(description, dict) and description.get("Name") and description.get("BIDSVersion")):
        warn("INVALID_DATASET_DESCRIPTION", "dataset_description.json")

    for path in sorted(paths):
        parts = path.split("/")
        name = parts[-1]
        if len(parts) == 1:
            if not _TOP_FILE.fullmatch(name):
                warn("UNEXPECTED_TOP_LEVEL_FILE", path)
            continue
        top = parts[0]
        if top in OTHER_TOP_DIRS:
            continue
        if not re.fullmatch(rf"sub-{LABEL}", top):
            warn("UNEXPECTED_TOP_LEVEL_FOLDER", top)
            continue
        subjects.add(top)
        rest = parts[1:]
        prefix = top
        if rest[0].startswith("ses-") and len(rest) > 1:
            if not re.fullmatch(rf"ses-{LABEL}", rest[0]):
                warn("INVALID_SESSION_FOLDER", "/".join(parts[:2]))
                continue
            sessions.add(f"{top}/{rest[0]}")
            prefix = f"{top}_{rest[0]}"
            rest = rest[1:]
        if len(rest) == 1:  # sub-X_ses-Y_scans.tsv nella sessione; sub-X_scans/_sessions.tsv nel soggetto
            allowed = "scans" if prefix != top else "scans|sessions"
            if not re.fullmatch(rf"{re.escape(prefix)}_({allowed})\.(tsv|json)", name):
                warn("UNEXPECTED_FILE", path)
            continue
        if len(rest) != 2 or rest[0] not in DATATYPES:
            warn("INVALID_DATATYPE_FOLDER", "/".join(parts[:-1]))
            continue
        if not _ENTITY_NAME.fullmatch(name):
            warn("INVALID_FILENAME", path)
        elif not name.startswith(prefix + "_") or (prefix == top and name.startswith(top + "_ses-")):
            warn("NAME_DOES_NOT_MATCH_FOLDERS", path)  # anche ses- nel nome senza cartella di sessione

    return {"warnings": warnings, "subjects": len(subjects), "sessions": len(sessions), "files": len(paths)}
