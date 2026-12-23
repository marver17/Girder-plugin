"""Upload di un dataset BIDS locale: staging privato, controllo, promozione (come il pannello web, I2)."""
import datetime
import hashlib
import logging
import os
import re
from pathlib import Path

from girder_client import HttpError

from .errors import Conflict, GirderBidsError, NotFound, ParameterError, PermissionDenied, translate

log = logging.getLogger("girder_bids")

STAGING_ROOT = "BIDS staging"
# senza sha512 fa fede l'orologio: un file si salta solo se modificato almeno tanto prima del caricamento
# shortcut: con orologi client/server sfasati di piu', o mtime conservato (cp -p), serve lo sha512 sul server
_CLOCK_MARGIN = 300
_DATASET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
# file di sistema che non fanno parte del dataset (come upload.js)
_JUNK = re.compile(r"(\.DS_Store|Thumbs\.db|desktop\.ini|\._.*)", re.IGNORECASE)


def local_files(root):
    """[(percorso relativo, Path)]: senza cartelle nascoste (.git, .datalad) e file di sistema."""
    out, seen = [], set()
    for current, dirs, files in os.walk(root, followlinks=True):
        real = os.path.realpath(current)
        if real in seen:  # due link alla stessa cartella, o un ciclo: non se ne omette una in silenzio
            raise GirderBidsError("Two paths of the dataset lead to the same folder (symbolic links or a link "
                                  "loop): nothing was uploaded")
        seen.add(real)
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in files:
            if _JUNK.fullmatch(name) or (name.startswith(".") and name != ".bidsignore"):
                continue
            path = Path(current) / name
            if not path.is_file():  # es. link di git-annex senza contenuto: non si pubblica un dataset a meta'
                raise GirderBidsError("The dataset has broken links or special files (e.g. git-annex content "
                                      "not downloaded): nothing was uploaded")
            out.append((path.relative_to(root).as_posix(), path))
    return sorted(out)


def _destination(hive, ref):
    """(id, "folder" | "collection") da oggetto, percorso Girder o id. Solo il 400 vuol dire "non c'e'":
    permessi ed errori di rete restano tali (li traduce `translate`)."""
    if hasattr(ref, "doc"):
        return ref.id, "folder"
    ref = str(ref)
    with translate():
        if ref.startswith("/"):
            try:
                doc = hive.gc.resourceLookup(ref)
            except HttpError as e:
                if e.status != 400:
                    raise
                raise NotFound("No resource at the destination path", status=400) from None
            if doc.get("_modelType") not in ("folder", "collection"):
                raise NotFound("The destination must be a collection or a folder")
            return doc["_id"], doc["_modelType"]
        try:
            return hive.gc.getFolder(ref)["_id"], "folder"
        except HttpError as e:
            if e.status != 400:
                raise
            return hive.gc.get(f"collection/{ref}")["_id"], "collection"


def _unpublished(folder, name, destination_id):
    info = folder.get("bidsImport") or {}
    return bool(info and not info.get("promoted") and info.get("name") == name
                and str(info.get("destinationId")) == destination_id)


def _resumable(gc, name, destination_id):
    """Staging non pubblicato dello stesso dataset (nome e destinazione), il piu' recente."""
    me = gc.get("user/me")
    found = []
    for root in gc.listFolder(me["_id"], parentFolderType="user", name=STAGING_ROOT):
        found += [f for f in gc.listFolder(root["_id"], parentFolderType="folder")
                  if _unpublished(f, name, destination_id)]
    return max(found, key=lambda f: str(f["bidsImport"].get("created")), default=None)


def _already_there(doc, path):
    """Il file locale e' gia' quello caricato: sha512 se il server lo espone, altrimenti stessa dimensione e
    mtime ben precedente al caricamento (un sidecar corretto a pari lunghezza va ricaricato)."""
    if doc.get("size") != path.stat().st_size:
        return False
    if doc.get("sha512"):
        digest = hashlib.sha512()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest() == doc["sha512"]
    created = datetime.datetime.fromisoformat(doc["created"].replace("Z", "+00:00"))
    return path.stat().st_mtime + _CLOCK_MARGIN <= created.timestamp()


def _count_files(gc, folder_id):
    return (sum(len(list(gc.listFile(i["_id"]))) for i in gc.listItem(folder_id))
            + sum(_count_files(gc, c["_id"]) for c in gc.listFolder(folder_id, parentFolderType="folder")))


def _prune(gc, staging_id, wanted, prune):
    """Toglie dallo staging (privato e non pubblicato) cio' che non c'e' piu' in locale, doppioni compresi.
    Se ci sono file assenti in locale e `prune` e' falso non cancella nulla e solleva `Conflict`: la copia
    nello staging potrebbe essere l'unica, o `local_dir` quella sbagliata.
    Ritorna ({percorso: (item_id, file)} di cio' che resta, n. di file tolti, n. di cartelle tolte)."""
    folders_wanted = {"/".join(parts[:i]) for parts in (p.split("/") for p in wanted) for i in range(1, len(parts))}
    kept, doomed, removed_files, removed_folders, absent = {}, [], 0, 0, 0

    def walk(folder_id, prefix):
        nonlocal removed_files, removed_folders, absent
        for child in gc.listFolder(folder_id, parentFolderType="folder"):
            if prefix + child["name"] in folders_wanted:
                walk(child["_id"], f"{prefix}{child['name']}/")
            else:
                absent += _count_files(gc, child["_id"])
                doomed.append(f"folder/{child['_id']}")
                removed_folders += 1
        for item in gc.listItem(folder_id):
            files, extra = list(gc.listFile(item["_id"])), []
            for f in files:
                relative = prefix + f["name"]
                if relative in wanted and relative not in kept:
                    kept[relative] = (item["_id"], f)
                else:
                    extra.append(f)
                    absent += relative not in wanted  # un doppione si toglie comunque: in locale c'e'
            removed_files += len(extra)
            if len(extra) == len(files):
                doomed.append(f"item/{item['_id']}")
            else:
                doomed.extend(f"file/{f['_id']}" for f in extra)

    walk(staging_id, "")
    if absent and not prune:
        raise Conflict(f"The staging folder {staging_id} has {absent} file(s) that are not in local_dir: nothing "
                       "was changed. Check that local_dir is the right one and complete (those may be the only "
                       "copies). To delete them from the staging folder pass prune=True (--prune)")
    for path in doomed:
        gc.delete(path)
    return kept, removed_files, removed_folders


def _send(gc, folder_id, files, staged, say):
    """Carica i file mancanti o cambiati nelle cartelle dello staging."""
    folders = {(): folder_id}

    def folder(parts):
        if parts not in folders:
            folders[parts] = gc.loadOrCreateFolder(parts[-1], folder(parts[:-1]), "folder")["_id"]
        return folders[parts]

    already = 0
    for n, (relative, path) in enumerate(files, 1):
        *parts, filename = relative.split("/")
        if relative not in staged:
            gc.uploadFileToFolder(folder(tuple(parts)), str(path), filename=filename)
        else:
            item_id, doc = staged[relative]
            if _already_there(doc, path):
                already += 1
            else:
                # solo quel file, sul posto: l'item puo' contenere anche il sidecar (o il suo NIfTI). Non
                # uploadFileToItem, che a pari nome riusa lo stesso file (o non carica nulla): cancellare poi il
                # "vecchio" lo perdeva. Il contenuto precedente resta finche' il nuovo non e' arrivato tutto
                with path.open("rb") as stream:
                    gc.uploadFileContents(doc["_id"], stream, path.stat().st_size)
        say(f"file {n}/{len(files)}")
    if already:
        say(f"{already} file(s) were already there")


def _show_warnings(warnings):
    groups = {}
    for w in warnings:
        groups.setdefault(w.get("code"), []).append(w.get("path"))
    print(f"{len(warnings)} structure warning(s), they do not block the publication:")
    for code, paths in groups.items():
        more = f", ... {len(paths) - 5} more" if len(paths) > 5 else ""
        print(f"  {code} ({len(paths)}): {', '.join(str(p) for p in paths[:5])}{more}")


def upload(hive, local_dir, destination, name, validate, verbose, prune=False):
    from .client import Dataset

    root = Path(local_dir).resolve()
    if not root.is_dir():
        raise ParameterError("local_dir is not a directory")
    files = local_files(root)
    if not files:
        raise ParameterError("local_dir has no files")
    if name is None:  # come il pannello web
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", root.name)
        name = re.sub(r"^[^A-Za-z0-9]+", "", name)[:100].rstrip("._-") or "bids-dataset"
    if not _DATASET_NAME.fullmatch(name):
        raise ParameterError("Dataset name: letters, digits, '.', '_' or '-', at most 100 characters")
    gc = hive.gc
    dest_id, dest_type = _destination(hive, destination)
    say = print if verbose else (lambda *a, **k: None)
    with gc.session():
        with translate():
            # promozione interrotta dopo lo spostamento: la cartella e' gia' in destinazione, si ripete promote
            moved = next((f for f in gc.listFolder(dest_id, parentFolderType=dest_type, name=name)
                          if _unpublished(f, name, dest_id)), None)
        if moved and str(moved.get("creatorId")) != str(gc.get("user/me")["_id"]):
            # chi ha ADMIN sulla destinazione vede anche le promozioni interrotte di altri: non pubblicarle a nome loro
            raise Conflict(f"An interrupted publication by another user occupies the name {name!r} at the "
                           f"destination (folder {moved['_id']}): choose another name or ask an administrator",
                           status=409)
        if moved:
            log.warning("folder %s was already at the destination but not published: publishing it as it is, "
                        "local changes are not uploaded", moved["_id"])
            try:
                with translate():
                    published = gc.post(f"bids_import/staging/{moved['_id']}/promote")
            except PermissionDenied as e:
                raise PermissionDenied(f"An interrupted publication left folder {moved['_id']} at the destination: "
                                       "ask an administrator to complete or remove it", status=e.status) from None
        else:
            with translate():
                folder = _resumable(gc, name, dest_id)
                staged = {}
                if folder:
                    say(f"Resuming staging folder {folder['_id']}")
                    staged, gone_files, gone_folders = _prune(gc, folder["_id"], {r for r, _ in files}, prune)
                    if gone_files or gone_folders:
                        say(f"Removed from the staging folder, no longer in local_dir: {gone_files} file(s), "
                            f"{gone_folders} folder(s)")
                else:
                    folder = gc.post("bids_import/staging", parameters={
                        "name": name, "destinationType": dest_type, "destinationId": dest_id})
                    say(f"Created staging folder {folder['_id']}")
                _send(gc, folder["_id"], files, staged, say)
                warnings = gc.get(f"bids_import/staging/{folder['_id']}/check")["warnings"]
                if verbose and warnings:
                    _show_warnings(warnings)
                published = gc.post(f"bids_import/staging/{folder['_id']}/promote")
    dataset = Dataset(hive, published["folder"])
    dataset.warnings, dataset.validation = published.get("warnings") or [], None
    dataset.repeated_promotion = bool(moved)  # True: pubblicato lo staging precedente, non il contenuto locale
    if validate:
        try:  # il dataset e' gia' pubblicato: senza validatore l'upload resta riuscito
            dataset.validation = hive.validate(dataset)
        except GirderBidsError as e:
            log.warning("dataset %s published but not validated: %s", dataset.id, e)
    return dataset
