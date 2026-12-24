"""Mount FUSE in sola lettura di una cartella Girder.

Il server FUSE gira sempre in un processo a parte (`python -m girder_bids.mount`), anche da Python: nello stesso
processo, leggere il proprio mount (es. il memmap di nibabel) puo' bloccarsi sul GIL.

Qui stanno layout, letture, cache e permessi; cio' che dipende dal sistema operativo sta in `fuse_os`.
`GirderFS` non dipende da mfusepy (le operazioni si riconoscono dal nome, gli errori sono `OSError`): si prova
senza libfuse. Dati clinici: nei log solo id e codici, mai nomi o percorsi.
"""
import atexit
import contextlib
import errno
import functools
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import girder_client
import requests

from . import fuse_os
from .download import safe_name
from .errors import GirderBidsError, ParameterError

log = logging.getLogger(__name__)

BLOCK = 4 * 1024 * 1024  # blocco letto da Girder con una richiesta Range
MEMORY_BLOCKS = 8  # blocchi tenuti in memoria senza cache su disco
TTL = 30  # secondi di validita' dell'elenco di una cartella
TIMEOUT = 60
_SIZE = re.compile(r"(\d+)\s*([KMGT]?)(i?B)?", re.IGNORECASE)


def parse_size(value):
    """Byte da un intero o da "500M", "2G" (multipli di 1024)."""
    match = _SIZE.fullmatch(str(value).strip())
    if not match or not int(match[1]):
        raise ParameterError("cache size must be a positive number of bytes, optionally with K, M, G or T")
    return int(match[1]) * 1024 ** (" KMGT".index(match[2].upper() or " "))


class _Session(requests.Session):
    """`girder_client` non ha timeout: senza, una richiesta appesa bloccherebbe il filesystem (un solo thread)."""

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", TIMEOUT)
        return super().request(method, url, **kwargs)


class BlockCache:
    """Blocchi dei file: in memoria, oppure su disco (`directory`) con un limite in byte. LRU."""

    def __init__(self, directory=None, limit=0):
        self.directory, self.limit = directory, limit
        self._entries = OrderedDict()  # su disco: chiave -> dimensione; in memoria: chiave -> byte
        if directory:
            for tmp in directory.glob("*.tmp"):  # resti di un processo ucciso a meta' scrittura
                with contextlib.suppress(OSError):
                    tmp.unlink()
            found = []
            for path in directory.glob("*.blk"):
                with contextlib.suppress(FileNotFoundError):  # un altro mount sulla stessa cache lo ha appena tolto
                    st = path.stat()
                    found.append((st.st_mtime, path.stem, st.st_size))
            for _, key, size in sorted(found):
                self._entries[key] = size
            self._evict()

    def get(self, key, length):
        if key not in self._entries:
            return None
        self._entries.move_to_end(key)
        if not self.directory:
            return self._entries[key]
        try:
            data = (self.directory / f"{key}.blk").read_bytes()
        except OSError:
            data = b""
        if len(data) != length:  # troncato o cancellato da fuori: si rilegge dal server
            del self._entries[key]
            return None
        return data

    def put(self, key, data):
        if not self.directory:
            self._entries[key] = data
            while len(self._entries) > MEMORY_BLOCKS:
                self._entries.popitem(last=False)
            return
        if len(data) > self.limit:
            return
        try:
            # nome unico: due mount sulla stessa cache non scrivono nello stesso file temporaneo
            fd, tmp = tempfile.mkstemp(dir=self.directory, prefix=f"{key}.", suffix=".tmp")  # 0600
            with open(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, self.directory / f"{key}.blk")
        except OSError as e:  # disco pieno: si continua senza cache
            log.warning("cannot write the cache: %s", e.strerror)
            return
        self._entries[key] = len(data)
        self._evict()

    def _evict(self):
        total = sum(self._entries.values())
        while total > self.limit and self._entries:
            key, size = self._entries.popitem(last=False)
            total -= size
            with contextlib.suppress(OSError):
                (self.directory / f"{key}.blk").unlink()


def layout(folders, items):
    """{nome: ("dir" | "file", documento)} di una cartella. `items`: [(item, [file])].

    I file di ogni item stanno direttamente nella cartella, col nome del file (il nome dell'item non conta).
    Con due voci omonime: la cartella vince sui file; tra file vince quello il cui item ha lo stesso nome, poi
    il piu' vecchio; gli altri diventano `nome~<id file>.estensione`. Nomi non sicuri, file-link (puntano fuori
    da Girder) e file senza dimensione non si mostrano.
    """
    entries = {}

    def usable(name):
        return safe_name(name) and len(name.encode("utf-8", "surrogatepass")) <= 255

    for folder in sorted(folders, key=lambda d: d["_id"]):
        if usable(folder["name"]) and folder["name"] not in entries:
            entries[folder["name"]] = ("dir", folder)
        else:
            log.warning("folder %s not shown: unsafe or duplicate name", folder["_id"])
    files = [(f["name"] != item["name"], f["_id"], f) for item, found in items for f in found]
    for _, file_id, doc in sorted(files, key=lambda t: t[:2]):
        name = doc["name"]
        if usable(name) and name in entries:
            dot = name.find(".", 1)
            stem, ext = (name, "") if dot < 0 else (name[:dot], name[dot:])
            name = f"{stem}~{file_id}{ext}"
        if not usable(name) or name in entries or doc.get("linkUrl") or not isinstance(doc.get("size"), int):
            log.warning("file %s not shown: unsafe or duplicate name, link or unknown size", file_id)
            continue
        entries[name] = ("file", doc)
    return entries


def _operation(method):
    """Ogni errore diventa un errno: mfusepy scriverebbe nei log la traccia e il percorso."""

    @functools.wraps(method)
    def wrapper(self, *args):
        try:
            return method(self, *args)
        except girder_client.HttpError as e:
            code = {400: errno.ENOENT, 404: errno.ENOENT, 401: errno.EACCES, 403: errno.EACCES}.get(
                e.status, errno.EIO)
            if e.status == 401:
                log.warning("Girder refused the request (401): the token expired or is not valid. "
                            "Unmount and mount again with valid credentials")
            elif code != errno.ENOENT:
                log.warning("Girder returned %s", e.status)
            raise OSError(code, f"Girder returned {e.status}") from None
        except requests.RequestException as e:  # prima di OSError, di cui e' una sottoclasse
            log.warning("communication with Girder failed (%s)", type(e).__name__)
            raise OSError(errno.EIO, "communication with Girder failed") from None
        except OSError:
            raise
        except Exception as e:
            log.warning("unexpected error (%s)", type(e).__name__)
            log.debug("traceback", exc_info=True)
            raise OSError(errno.EIO, "unexpected error") from None

    return wrapper


def _time_ns(doc):
    try:
        return int(datetime.fromisoformat(doc.get("updated") or doc["created"]).timestamp() * 1e9)
    except (KeyError, TypeError, ValueError):
        return 0


class GirderFS:
    """Operazioni FUSE sulla cartella `folder_id`, che e' la radice: sopra non si sale. Un solo thread."""

    use_ns = True

    def __init__(self, gc, folder_id, cache=None, on_ready=None):
        self.gc, self.root, self.cache = gc, folder_id, cache or BlockCache()
        self.mounted = False
        self._on_ready = on_ready
        self._dirs = {}  # id cartella -> (scadenza, voci)
        self._open = {}  # fh -> (id file, dimensione, versione)
        self._next = 0

    def init(self, path):
        self.mounted = True
        if self._on_ready:
            self._on_ready()

    def _list(self, folder_id):
        cached = self._dirs.get(folder_id)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        folders = list(self.gc.listFolder(folder_id, parentFolderType="folder"))
        # ponytail: una richiesta per item (non c'e' una route che elenchi i file di una cartella)
        items = [(i, list(self.gc.listFile(i["_id"]))) for i in self.gc.listItem(folder_id)]
        entries = layout(folders, items)
        self._dirs[folder_id] = (time.monotonic() + TTL, entries)
        return entries

    def _node(self, path):
        node = ("dir", {"_id": self.root})
        for part in filter(None, path.split("/")):
            if node[0] != "dir":
                raise OSError(errno.ENOTDIR, "not a directory")
            node = self._list(node[1]["_id"]).get(part)
            if node is None:
                raise OSError(errno.ENOENT, "no such entry")
        return node

    @_operation
    def getattr(self, path, fh=None):
        kind, doc = self._node(path)
        size = doc["size"] if kind == "file" else 0
        mtime = _time_ns(doc)
        uid, gid = fuse_os.owner()
        return {
            "st_mode": stat.S_IFREG | 0o400 if kind == "file" else stat.S_IFDIR | 0o500,
            "st_nlink": 1 if kind == "file" else 2,
            "st_size": size, "st_blocks": (size + 511) // 512, "st_uid": uid, "st_gid": gid,
            "st_mtime": mtime, "st_ctime": mtime, "st_atime": mtime,
        }

    @_operation
    def readdir(self, path, fh):
        kind, doc = self._node(path)
        if kind != "dir":
            raise OSError(errno.ENOTDIR, "not a directory")
        return [".", "..", *self._list(doc["_id"])]

    @_operation
    def open(self, path, flags):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_APPEND | os.O_CREAT):
            raise OSError(errno.EROFS, "read-only file system")
        kind, listed = self._node(path)
        if kind != "file":
            raise OSError(errno.EISDIR, "is a directory")
        # il server ricontrolla il permesso a ogni apertura, anche se i blocchi sono gia' in cache
        doc = self.gc.getFile(listed["_id"])
        if doc.get("linkUrl") or doc.get("size") != listed["size"]:
            self._dirs.clear()  # cambiato sul server: la dimensione che il kernel conosce e' vecchia
            raise OSError(errno.EIO, "the file changed on the server, open it again")
        stamp = doc.get("sha512") or f"{doc['size']} {doc.get('updated') or doc.get('created')}"
        self._next += 1
        self._open[self._next] = (doc["_id"], doc["size"], hashlib.sha256(stamp.encode()).hexdigest()[:16])
        return self._next

    @_operation
    def read(self, path, size, offset, fh):
        if fh not in self._open:
            raise OSError(errno.EBADF, "bad file handle")
        file_id, total, version = self._open[fh]
        end = min(offset + size, total)
        if offset >= end:  # mai un Range oltre la fine: Girder risponderebbe col file intero
            return b""
        out = []
        for index in range(offset // BLOCK, (end - 1) // BLOCK + 1):
            start = index * BLOCK
            stop = min(start + BLOCK, total)
            key = f"{file_id}-{version}-{BLOCK}-{index}"
            data = self.cache.get(key, stop - start)
            if data is None:
                data = self._fetch(file_id, start, stop, total)
                self.cache.put(key, data)
            out.append(data[max(offset - start, 0):end - start])
        return b"".join(out)

    def _fetch(self, file_id, start, stop, total):
        log.debug("GET file %s bytes %d-%d", file_id, start, stop - 1)
        headers = {"Range": f"bytes={start}-{stop - 1}", "Accept-Encoding": "identity"}
        response = self.gc.sendRestRequest("get", f"file/{file_id}/download", headers=headers, jsonResp=False,
                                           stream=True, allow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            # assetstore esterno (es. S3): si segue l'indirizzo SENZA il token di Girder
            response.close()
            response = requests.get(response.headers["Location"], headers=headers, stream=True, timeout=TIMEOUT)
            response.raise_for_status()
        with contextlib.closing(response):
            # si controllano le intestazioni prima di leggere: un Range ignorato manderebbe il file intero
            expected = f"bytes {start}-{stop - 1}/{total}"
            whole = (start, stop) == (0, total) and response.headers.get("Content-Length") == str(total)
            if response.headers.get("Content-Range") != expected and not whole:
                log.warning("file %s: unexpected answer to a range request", file_id)
                raise OSError(errno.EIO, "unexpected answer to a range request")
            data = response.content
        if len(data) != stop - start:
            log.warning("file %s: incomplete download", file_id)
            raise OSError(errno.EIO, "incomplete download")
        return data

    @_operation
    def release(self, path, fh):
        self._open.pop(fh, None)
        return 0

    def statfs(self, path):
        return {"f_bsize": 4096, "f_frsize": 4096, "f_namemax": 255}

    def _read_only(self, *args):
        raise OSError(errno.EROFS, "read-only file system")

    chmod = chown = create = link = mkdir = mknod = removexattr = rename = rmdir = _read_only
    setxattr = symlink = truncate = unlink = utimens = write = _read_only


def _options(mountpoint, cache_dir, cache_size, keep_cache):
    """Controlli prima di montare: (mountpoint assoluto, cartella di cache o None, limite in byte)."""
    if keep_cache and not cache_dir:
        raise ParameterError("keep_cache needs a cache directory")
    limit = parse_size(cache_size)
    mountpoint = fuse_os.check_mountpoint(mountpoint)
    if cache_dir:
        cache_dir = Path(cache_dir).expanduser().resolve()
        if cache_dir.is_relative_to(mountpoint.resolve()):
            raise ParameterError("The cache directory cannot be inside the mountpoint")
        # in una cartella scrivibile da altri (es. /tmp) un altro utente potrebbe tenere il lock e bloccare il mount
        if cache_dir.exists() and os.name == "posix" and cache_dir.stat().st_mode & 0o022:
            raise ParameterError("The cache directory must not be writable by other users (use e.g. ~/.cache/x)")
    return mountpoint, cache_dir or None, limit


@contextlib.contextmanager
def _locked(path):
    """Il file `path` (creato 0600, non seguendo link) aperto e bloccato."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fuse_os.lock(fd)
        yield fd
    finally:
        os.close(fd)


def _remove_orphans(cache_dir):
    """Cache temporanee di mount morti (kill -9): quelle col file `lock` che nessuno tiene piu'."""
    for directory in cache_dir.glob("girder-bids-*"):
        if directory.is_symlink():
            continue
        try:
            fd = os.open(directory / "lock", os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        except OSError:  # non e' una cache temporanea, o e' di un altro utente
            continue
        free = fuse_os.lock(fd, block=False)
        os.close(fd)
        if free:
            shutil.rmtree(directory, ignore_errors=True)


@contextlib.contextmanager
def _cache(cache_dir, limit, keep):
    """La cache su disco sta in una sottocartella privata, cancellata alla fine se non `keep`."""
    if not cache_dir:
        yield BlockCache()
        return
    cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = None
    # un lock della cartella di cache: nessuno puo' vedere una cache appena creata e non ancora bloccata
    with _locked(cache_dir / f".girder-bids-{fuse_os.owner()[0]}.lock"):
        _remove_orphans(cache_dir)
        if keep:
            directory = fuse_os.private_directory(cache_dir / "girder-bids-blocks")
        else:
            directory = Path(tempfile.mkdtemp(prefix="girder-bids-", dir=cache_dir))  # 0700
            held = os.open(directory / "lock", os.O_RDWR | os.O_CREAT, 0o600)
            fuse_os.lock(held)
    try:
        yield BlockCache(directory, limit)
    finally:
        if held is not None:
            os.close(held)
            shutil.rmtree(directory, ignore_errors=True)


def serve(gc, folder_id, mountpoint, cache_dir=None, cache_size="2G", keep_cache=False, debug=False,
          on_ready=None):
    """Monta e resta in ascolto in questo processo fino allo smontaggio (o SIGINT/SIGTERM)."""
    fuse = fuse_os.load_fuse()
    mountpoint, cache_dir, limit = _options(mountpoint, cache_dir, cache_size, keep_cache)
    logging.getLogger("fuse").setLevel(logging.CRITICAL + 1)  # i messaggi di mfusepy contengono i percorsi
    log.setLevel(logging.DEBUG if debug else logging.INFO)
    with _cache(cache_dir, limit, keep_cache) as cache, gc.session(_Session()):
        fs = GirderFS(gc, folder_id, cache, on_ready)
        try:
            fuse.FUSE(fs, str(mountpoint), **fuse_os.mount_options())
        except RuntimeError:
            if not fs.mounted:  # dopo il mount e' solo l'uscita per un segnale
                raise GirderBidsError(f"FUSE could not mount (the FUSE library's message is shown with "
                                      f"--foreground). {fuse_os.MOUNT_HINT}") from None


class Mount:
    """Un mount attivo in un processo figlio. `close()` smonta; vale anche come context manager.
    Si smonta comunque all'uscita di Python."""

    def __init__(self, process, path, folder_id):
        self.process, self.path, self.folder_id = process, path, folder_id

    def close(self):
        atexit.unregister(self.close)
        if self.process.poll() != 0:  # se e' gia' smontato, sullo stesso percorso potrebbe esserci un altro mount
            fuse_os.stop(self.process, self.path)
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()  # libfuse esce in ordine: la cache si cancella
                self.process.wait(timeout=30)
        if self.process.stdin:
            self.process.stdin.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self):
        return f"<Mount of folder {self.folder_id}>"


def start(gc, folder_id, mountpoint, cache_dir=None, cache_size="2G", keep_cache=False, debug=False,
          stderr=None, follow_parent=False):
    """Monta in un processo separato e ritorna il `Mount` quando e' pronto.

    Token e configurazione su stdin: niente sulla riga di comando (`ps`) ne' nell'ambiente (/proc/pid/environ
    resta leggibile per tutta la vita del processo anche dopo os.environ.pop). Con `follow_parent`
    la pipe resta aperta e, se questo processo muore in qualunque modo, il figlio smonta."""
    fuse_os.load_fuse()
    mountpoint, cache_dir, limit = _options(mountpoint, cache_dir, cache_size, keep_cache)
    env = {k: v for k, v in os.environ.items() if k not in ("GIRDER_TOKEN", "GIRDER_API_KEY")}
    config = {"api_url": gc.urlBase, "token": gc.token, "folder_id": folder_id, "mountpoint": str(mountpoint), "cache_dir": cache_dir and str(cache_dir),
              "cache_size": limit, "keep_cache": keep_cache, "debug": debug, "follow_parent": follow_parent}
    # cwd="/": con -m la cartella corrente va in sys.path, e potrebbe contenere file scaricati
    process = subprocess.Popen([sys.executable, "-m", "girder_bids.mount"], env=env,
                               cwd=os.path.abspath(os.sep), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=stderr, **fuse_os.detached())
    try:
        with contextlib.suppress(BrokenPipeError):  # il figlio e' gia' morto: lo dice stdout
            process.stdin.write(json.dumps(config).encode() + b"\n")
            process.stdin.flush()
            if not follow_parent:
                process.stdin.close()
        line = process.stdout.readline().decode(errors="replace").strip()
    except BaseException:
        process.terminate()
        raise
    finally:
        process.stdout.close()
    if line != "ready":
        process.wait()
        raise GirderBidsError(line or "The mount process failed to start (try --foreground --debug)")
    return Mount(process, str(mountpoint), folder_id)


def _watch_parent(fd, mountpoint):
    """Aspetta che il padre chiuda la pipe (o muoia) e smonta: libfuse esce e la cache si cancella."""
    while os.read(fd, 4096):
        pass
    fuse_os.unmount_self(mountpoint)


def _main():
    """Processo figlio di `start`: legge la configurazione da stdin; su stdout scrive "ready" a mount fatto,
    oppure il messaggio d'errore."""
    logging.basicConfig(format="girder-bids mount: %(message)s")
    config = json.loads(sys.stdin.buffer.readline())
    follow_parent = config.pop("follow_parent")

    def ready():
        with contextlib.suppress(OSError):  # padre gia' morto: ci pensa `_watch_parent`
            os.write(1, b"ready\n")
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        if follow_parent:
            threading.Thread(target=_watch_parent, args=(0, config["mountpoint"]), daemon=True).start()

    try:
        gc = girder_client.GirderClient(apiUrl=config.pop("api_url"))
        gc.setToken(config.pop("token"))
        serve(gc, on_ready=ready, **config)
    except GirderBidsError as e:
        os.write(1, f"{e}\n".encode())
        return 1
    except OSError as e:  # senza il nome del file
        os.write(1, f"Cannot mount: {e.strerror or type(e).__name__}\n".encode())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main())
