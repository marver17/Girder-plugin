"""Download dei derivati di una pipeline con il layout BIDS. Nessun file fuori da `dest`."""
import re
from pathlib import Path

from .errors import GirderBidsError, NotFound, PermissionDenied, translate

# come SUBJECT_FOLDER_NAME_RE e SESSION_FOLDER_NAME_RE di bids_hive/bids.py
_SUBJECT = re.compile(r"sub-[A-Za-z0-9]+", re.IGNORECASE)
_SESSION = re.compile(r"ses-[A-Za-z0-9]+", re.IGNORECASE)
_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)


def safe_name(name):
    """Un solo componente di percorso: i nomi arrivano da Girder e non sono affidabili."""
    # ':' e gli altri, i nomi riservati e il punto/spazio finale: Windows li rifiuta o li riscrive
    return (bool(name) and not name.endswith((".", " "))
            and not any(c < " " or c == "\x7f" or c in '/\\:<>"|?*' for c in name)
            and not _WINDOWS_RESERVED.fullmatch(name))


def derivatives_root(gc, session):
    """(id, tipo, etichetta sub) risalendo dalla sessione: il primo antenato con dataset_description.json,
    altrimenti la collection. Il ripiego sulla collection resta solo per scaricare i risultati vecchi: il
    server non ci scrive piu' e rifiuta il lancio. `sub` e' il nome della cartella soggetto."""
    doc, sub = session, None
    try:
        with translate():
            for _ in range(16):
                if sub is None and _SUBJECT.fullmatch(doc["name"]):
                    sub = doc["name"]
                if next(iter(gc.listItem(doc["_id"], name="dataset_description.json")), None):
                    return doc["_id"], "folder", sub
                if doc["parentCollection"] == "collection":
                    return doc["parentId"], "collection", sub
                if doc["parentCollection"] != "folder":
                    break
                doc = gc.getFolder(doc["parentId"])
    except PermissionDenied as e:
        raise PermissionDenied(f"Cannot download the derivatives of session {session['_id']}: READ access on "
                               "its parent folders up to the dataset root is needed", status=e.status) from None
    raise NotFound(f"Cannot determine the derivatives root of folder {session['_id']}")


def _child(gc, parent_id, parent_type, name):
    return next(iter(gc.listFolder(parent_id, parentFolderType=parent_type, name=name)), None)


def pick_pipeline(gc, root_id, root_type, tool, variant=None):
    """Nome della cartella in derivatives/: `<tool>-<variant>` (`variant="-"`: `<tool>`); senza `variant`
    l'unica scelta presente, altrimenti un errore che le elenca. Le varianti si riconoscono dal campo
    `diademaVariant` della cartella, non dal nome."""
    if variant:
        return tool if variant == "-" else f"{tool}-{variant}"
    choices = {}
    with translate():
        top = _child(gc, root_id, root_type, "derivatives")
        for f in gc.listFolder(top["_id"], parentFolderType="folder") if top else ():
            doc = f.get("diademaVariant") or {}
            if f["name"] == tool:  # i parametri di default, o i risultati di prima delle varianti
                choices["-"] = tool
            elif doc.get("tool") == tool:
                choices[doc["name"]] = f["name"]
    if len(choices) > 1:
        raise GirderBidsError(f"Several variants of {tool}: pass variant= ({', '.join(sorted(choices))}; "
                              f"'-' is derivatives/{tool})")
    return next(iter(choices.values()), tool)


def download_pipeline(gc, root_id, root_type, tool, dest, sub=None, ses=None, written=None, tree_job=None,
                      keep=None):
    """`<root>/derivatives/<tool>/` in `dest`. Con `sub`/`ses` (nomi delle cartelle) solo quella sessione (solo
    `sub`: il soggetto senza sessioni, senza cio' che e' di una ses-):
    il suo sottoalbero piu' i file di radice e di logs/ col suo prefisso (i report HTML di MRIQC).
    `tree_job` (tool che caricano una cartella per soggetto): sottoalbero `sub-X[_ses-Y]/` e solo il log di quel job.
    `keep` = (filtro radice, filtro logs/): solo quei file (analisi di gruppo)."""
    pipeline = _child(gc, root_id, root_type, "derivatives")
    pipeline = pipeline and _child(gc, pipeline["_id"], "folder", tool)
    if not pipeline:
        raise NotFound(f"No readable derivatives/{tool} folder under {root_type} {root_id}")
    wanted = None
    if sub or ses:
        if not sub:  # l'etichetta e' quella data al lancio, qui ignota: mai indovinarla
            raise GirderBidsError(f"No sub-XX folder above the session: the participant label is unknown, "
                                  f"download derivatives/{tool} of the dataset instead")
        # stesse etichette che il server mette nel job
        wanted = (f"sub-{re.sub('^sub-', '', sub, flags=re.IGNORECASE)}",)
        if ses:
            if not _SESSION.fullmatch(ses):  # es. vecchia `ses_01`: meglio un errore che scaricare quasi nulla
                raise GirderBidsError(f"{ses} is not a BIDS session folder (ses-<label>): rename it to download")
            wanted += (ses,)
    subject_unit = wanted is not None and len(wanted) == 1

    dest = Path(dest).resolve()
    done = []
    written = {} if written is None else written

    def claim(target, resource_id):
        # casefold: su macOS e Windows due nomi che differiscono per maiuscole sono lo stesso file
        if written.setdefault(str(target).casefold(), resource_id) != resource_id:
            raise GirderBidsError(f"Two resources would be written to the same path (id {resource_id} and "
                                  f"{written[str(target).casefold()]}): duplicate names on Girder")

    def files_of(folder_id, local, keep=None):
        for item in gc.listItem(folder_id):
            # nomi dei file, non dell'item (un item puo' avere .nii.gz e .json)
            for f in gc.listFile(item["_id"]):
                if keep and not keep(f["name"]):
                    continue
                target = local / f["name"]
                # resolve(): un symlink gia' presente in dest non deve portare la scrittura fuori
                if not safe_name(f["name"]) or not target.resolve().is_relative_to(dest):
                    raise GirderBidsError(f"Unsafe file name, not downloaded (file {f['_id']})")
                if written.get(str(target).casefold()) == f["_id"]:
                    continue  # gia' scaricato da un'altra sessione del batch (config-*.toml, description)
                claim(target, f["_id"])
                gc.downloadFile(f["_id"], str(target))
                done.append(target)

    def tree(folder_id, local):
        # unita' soggetto: cio' che e' di una ses- (soggetto diventato longitudinale) non e' suo
        files_of(folder_id, local, (lambda n: "_ses-" not in n) if subject_unit else None)
        for child in gc.listFolder(folder_id, parentFolderType="folder"):
            if not safe_name(child["name"]):
                raise GirderBidsError(f"Unsafe folder name, not downloaded (folder {child['_id']})")
            if subject_unit and _SESSION.fullmatch(child["name"]):
                continue
            claim(local / child["name"], child["_id"])
            tree(child["_id"], local / child["name"])

    with gc.session():
        if keep:
            files_of(pipeline["_id"], dest, keep[0])
            logs = _child(gc, pipeline["_id"], "folder", "logs")
            if logs:
                files_of(logs["_id"], dest / "logs", keep[1])
            return done
        if wanted is None:
            tree(pipeline["_id"], dest)
            return done
        prefix = "_".join(wanted)
        mine = re.compile(re.escape(prefix) + (r"(?!_ses-)" if subject_unit else "") + r"[_.]")
        files_of(pipeline["_id"], dest,
                 lambda n: n in ("dataset_description.json", "README", ".bidsignore") or bool(mine.match(n)))
        logs = _child(gc, pipeline["_id"], "folder", "logs")
        if logs:
            # config-<data>_<uuid>.toml (MRIQC 26) non dice di che sessione e': si scaricano tutti
            files_of(logs["_id"], dest / "logs",
                     lambda n: (bool(mine.match(n)) and (not tree_job or n.endswith(f"-{tree_job}.log")))
                     or (not tree_job and n.startswith("config-") and n.endswith(".toml")))
        # figure dei report MRIQC: sub-X/figures/, fuori dalla cartella della sessione
        # per il soggetto senza sessioni le figure stanno gia' nel suo sottoalbero
        subject = None if tree_job or subject_unit else _child(gc, pipeline["_id"], "folder", wanted[0])
        figures = subject and _child(gc, subject["_id"], "folder", "figures")
        if figures:
            files_of(figures["_id"], dest / wanted[0] / "figures", lambda n: bool(mine.match(n)))
        parts = (prefix,) if tree_job else wanted
        folder, local = pipeline, dest
        for part in parts:
            folder = folder and _child(gc, folder["_id"], "folder", part)
            local = local / part
        if folder:
            tree(folder["_id"], local)
    return done
