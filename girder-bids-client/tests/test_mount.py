"""Mount: logica senza libfuse, sul Girder finto. In fondo, lo strato mfusepy senza montare."""
import contextlib
import ctypes
import errno
import io
import json
import logging
import os
import socket
import stat
import threading
from types import SimpleNamespace

import girder_client
import pytest
import requests
from fake import FakeGC, http_error

from girder_bids import cli, fuse_os, mount
from girder_bids.errors import GirderBidsError, ParameterError

DATA = bytes(range(256)) * 10  # 2560 byte


class Response:
    def __init__(self, status, headers, content=b""):
        self.status_code, self.headers, self.content = status, headers, content

    def close(self):
        pass


class MountGC(FakeGC):
    """In piu': dimensioni, `getFile` e il download con Range come lo fa Girder."""

    token_expired = False
    ignore_range = False

    def item(self, folder_id, *names, item_name=None):
        super().item(folder_id, *names)
        if item_name:
            self.items[f"i{len(self.items) - 1}"]["name"] = item_name
        for doc in list(self.files.values())[-len(names):]:
            doc.update(size=len(DATA), updated="2026-01-02T03:04:05.000000+00:00")

    def listFolder(self, *args, **kwargs):
        if self.token_expired:
            raise http_error(401, "You must be logged in.")
        return super().listFolder(*args, **kwargs)

    def getFile(self, fid):
        if self.token_expired:
            raise http_error(401, "You must be logged in.")
        return self.files[fid]

    def sendRestRequest(self, method, path, headers=None, **kwargs):
        start, last = (int(x) for x in headers["Range"].removeprefix("bytes=").split("-"))
        self.calls.append(("range", start, last))
        if self.ignore_range:
            return Response(200, {"Content-Length": str(len(DATA))}, DATA)
        return Response(200, {"Content-Range": f"bytes {start}-{last}/{len(DATA)}"}, DATA[start:last + 1])


@pytest.fixture
def gc():
    gc = MountGC()
    gc.folder("root", "ds001", "c", "collection")
    gc.folder("sub", "sub-01", "root")
    gc.item("sub", "sub-01_T1w.nii.gz", "sub-01_T1w.json", item_name="sub-01_T1w.nii.gz")
    gc.item("root", "README")
    return gc


@pytest.fixture
def small_blocks(monkeypatch):
    monkeypatch.setattr(mount, "BLOCK", 1000)


def code(fn, *args):
    with pytest.raises(OSError) as e:
        fn(*args)
    return e.value.errno


def names(fs, path="/"):
    return sorted(fs.readdir(path, None))[2:]


def test_layout_and_attributes(gc):
    fs = mount.GirderFS(gc, "root")
    assert names(fs) == ["README", "sub-01"]
    assert names(fs, "/sub-01") == ["sub-01_T1w.json", "sub-01_T1w.nii.gz"]
    st = fs.getattr("/sub-01/sub-01_T1w.json")
    assert stat.S_ISREG(st["st_mode"]) and st["st_mode"] & 0o777 == 0o400 and st["st_size"] == len(DATA)
    assert stat.S_ISDIR(fs.getattr("/")["st_mode"]) and st["st_mtime"] > 0
    assert code(fs.getattr, "/nope") == errno.ENOENT
    assert code(fs.getattr, "/README/x") == errno.ENOTDIR
    assert code(fs.getattr, "/..") == errno.ENOENT  # sopra la radice non si sale


def test_layout_collisions_and_unsafe_names(caplog):
    def f(fid, name, **extra):
        return {"_id": fid, "name": name, "size": 1, **extra}

    folders = [{"_id": "d1", "name": "anat"}, {"_id": "d2", "name": ".."}, {"_id": "d3", "name": "a/b"}]
    items = [
        ({"name": "other"}, [f("a1", "T1.nii.gz")]),  # piu' vecchio, ma l'item ha un altro nome
        ({"name": "T1.nii.gz"}, [f("a2", "T1.nii.gz")]),
        ({"name": "anat"}, [f("a3", "anat")]),  # la cartella vince
        ({"name": "x"}, [f("b1", ".."), f("b2", "a/b"), f("b3", "n\0"), f("b4", ""), f("b5", "."),
                         f("b6", "link", linkUrl="http://elsewhere"), f("b7", "x" * 300),
                         f("b9", "a\nb"), f("c1", "a\x1bb"), f("c2", "a\x7f"),
                         {"_id": "b8", "name": "nosize", "size": None}]),
    ]
    with caplog.at_level(logging.WARNING):
        out = mount.layout(folders, items)
    assert {name: doc["_id"] for name, (_, doc) in out.items()} == {
        "anat": "d1", "T1.nii.gz": "a2", "T1~a1.nii.gz": "a1", "anat~a3": "a3"}
    assert "nosize" not in caplog.text and "a/b" not in caplog.text  # solo id


@pytest.mark.parametrize("offset,size", [(0, 10), (995, 10), (1500, 1000), (0, 99999), (2550, 100),
                                         (2560, 10), (9999, 10)])
def test_read_ranges(gc, small_blocks, offset, size):
    fs = mount.GirderFS(gc, "root")
    fh = fs.open("/README", os.O_RDONLY)
    assert fs.read("/README", size, offset, fh) == DATA[offset:offset + size]
    assert all(last < len(DATA) for kind, _, last in [c for c in gc.calls if c[0] == "range"])
    fs.release("/README", fh)
    assert code(fs.read, "/README", 1, 0, fh) == errno.EBADF


def test_memory_cache_and_revoked_token(gc, small_blocks, caplog):
    fs = mount.GirderFS(gc, "root")
    fh = fs.open("/README", os.O_RDONLY)
    fs.read("/README", 3000, 0, fh)
    fs.read("/README", 3000, 0, fh)
    assert [c[1] for c in gc.calls if c[0] == "range"] == [0, 1000, 2000]
    gc.token_expired = True
    # anche con i blocchi in cache il permesso si ricontrolla all'apertura
    assert code(fs.open, "/README", os.O_RDONLY) == errno.EACCES
    fs._dirs.clear()
    assert code(fs.readdir, "/", None) == errno.EACCES
    assert "token expired" in caplog.text


def test_server_errors(gc, caplog):
    fs = mount.GirderFS(gc, "root")
    fh = fs.open("/sub-01/sub-01_T1w.json", os.O_RDONLY)
    gc.ignore_range = True  # file intero al posto di un intervallo: va bene solo se l'intervallo e' tutto
    assert fs.read("x", len(DATA), 0, fh) == DATA
    fs.cache = mount.BlockCache()
    gc.sendRestRequest = lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("sub-01"))
    assert code(fs.read, "x", 10, 0, fh) == errno.EIO
    assert "sub-01" not in caplog.text
    gc.getFile = lambda fid: {**gc.files[fid], "size": 5}
    assert code(fs.open, "/sub-01/sub-01_T1w.json", os.O_RDONLY) == errno.EIO  # cambiato sul server


def test_ignored_range_is_refused(gc, small_blocks):
    fs = mount.GirderFS(gc, "root")
    gc.ignore_range = True
    fh = fs.open("/README", os.O_RDONLY)
    assert code(fs.read, "/README", 10, 0, fh) == errno.EIO


def test_external_assetstore_redirect_has_no_token(gc, monkeypatch):
    seen = {}

    def external(url, headers, **kwargs):
        seen.update(url=url, headers=headers)
        r = Response(206, {"Content-Range": f"bytes 0-{len(DATA) - 1}/{len(DATA)}"}, DATA)
        r.raise_for_status = lambda: None
        return r

    gc.sendRestRequest = lambda *a, **k: Response(303, {"Location": "https://bucket.example/o"})
    monkeypatch.setattr(mount.requests, "get", external)
    fs = mount.GirderFS(gc, "root")
    fh = fs.open("/README", os.O_RDONLY)
    assert fs.read("/README", 10, 0, fh) == DATA[:10]
    assert seen["url"] == "https://bucket.example/o" and set(seen["headers"]) == {"Range", "Accept-Encoding"}


@pytest.mark.parametrize("op", ["chmod", "chown", "create", "link", "mkdir", "mknod", "removexattr", "rename",
                                "rmdir", "setxattr", "symlink", "truncate", "unlink", "utimens", "write"])
def test_read_only(gc, op):
    assert code(getattr(mount.GirderFS(gc, "root"), op), "/README", 0) == errno.EROFS


def test_open_for_writing(gc):
    fs = mount.GirderFS(gc, "root")
    for flags in (os.O_WRONLY, os.O_RDWR, os.O_RDONLY | os.O_TRUNC, os.O_APPEND):
        assert code(fs.open, "/README", flags) == errno.EROFS


def test_disk_cache(tmp_path):
    with mount._cache(tmp_path / "c", 25, False) as cache:
        directory = cache.directory
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700 and (directory / "lock").exists()
        cache.put("a", b"a" * 10)
        cache.put("b", b"b" * 10)
        assert cache.get("a", 10) == b"a" * 10
        cache.put("c", b"c" * 10)  # supera il limite: esce il meno usato
        assert cache.get("b", 10) is None and sorted(p.name for p in directory.glob("*.blk")) == ["a.blk", "c.blk"]
        assert stat.S_IMODE((directory / "a.blk").stat().st_mode) == 0o600
        (directory / "a.blk").write_bytes(b"short")
        assert cache.get("a", 10) is None
    assert not directory.exists()  # svuotata allo smontaggio


def test_kept_cache(tmp_path):
    with mount._cache(tmp_path, 100, True) as cache:
        cache.put("a", b"123")
    with mount._cache(tmp_path, 100, True) as cache:
        assert cache.get("a", 3) == b"123"
    with mount._cache(tmp_path, 2, True) as cache:  # limite piu' stretto
        assert cache.get("a", 3) is None
    (tmp_path / "evil").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "girder-bids-blocks").symlink_to(tmp_path / "evil")
    with pytest.raises(GirderBidsError), mount._cache(tmp_path / "other", 100, True):
        pass


def test_options(tmp_path):
    assert mount.parse_size("2G") == 2 * 1024**3 and mount.parse_size(5) == 5 and mount.parse_size("1 kib") == 1024
    for bad in ("0", "-1", "big", "1X"):
        with pytest.raises(ParameterError):
            mount.parse_size(bad)
    empty = tmp_path / "m"
    empty.mkdir()
    for args in [(tmp_path, None, 1, False), (tmp_path / "no", None, 1, False), (empty, None, 1, True),
                 (empty, empty / "cache", 1, False)]:
        with pytest.raises(ParameterError):
            mount._options(*args)


def test_missing_extra(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "mfusepy", None)
    with pytest.raises(GirderBidsError, match="girder-bids-client\\[mount\\]"):
        fuse_os.load_fuse()


def test_cli_umount_needs_no_credentials(tmp_path, monkeypatch, capsys):
    for name in ("GIRDER_API_URL", "GIRDER_API_KEY", "GIRDER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main(["umount", str(tmp_path)]) == 1
    assert "not a girder-bids mount" in capsys.readouterr().err


def test_fuse_layer(gc, tmp_path, monkeypatch):
    """Le callback vere che mfusepy passa a libfuse, chiamate qui senza montare."""
    mfusepy = pytest.importorskip("mfusepy", exc_type=(ImportError, OSError))
    if mfusepy.fuse_version_major != 3:
        pytest.skip("libfuse 3 callbacks")
    seen = []

    def fake_main(argc, argv, ops, size, data):
        ops = ops.contents
        seen.append([argv[i] for i in range(argc)])
        ops.init(None, None)
        st = mfusepy.c_stat()
        assert ops.getattr(b"/README", ctypes.byref(st), None) == 0 and st.st_size == len(DATA)
        assert ops.getattr(b"/missing", ctypes.byref(st), None) == -errno.ENOENT
        info = mfusepy.fuse_file_info()
        info.flags = os.O_RDONLY
        assert ops.open(b"/README", ctypes.byref(info)) == 0
        out = ctypes.create_string_buffer(64)
        read = ops.read(b"/README", ctypes.cast(out, mfusepy.c_byte_p), 64, 10, ctypes.byref(info))
        assert read == 64 and out.raw == DATA[10:74]
        assert ops.mkdir(b"/x", 0o700) == -errno.EROFS
        assert ops.unlink(b"/README") == -errno.EROFS
        return 0

    monkeypatch.setattr(mfusepy, "fuse_main_real", fake_main)
    gc.session = lambda session=None: contextlib.nullcontext()
    ready = []
    mount.serve(gc, "root", tmp_path, on_ready=lambda: ready.append(1))
    assert ready and b"-f" in seen[0] and b"-s" in seen[0]
    options = seen[0][-2].split(b",")
    assert {b"ro", b"attr_timeout=0", b"fsname=girder-bids"} <= set(options) and b"allow_other" not in options


def test_requests_have_a_timeout(gc, tmp_path, monkeypatch):
    """Una risposta che non arriva diventa EIO: anche per le chiamate che `girder_client` fa senza timeout."""
    server = socket.create_server(("127.0.0.1", 0))  # accetta la connessione e non risponde
    monkeypatch.setattr(mount, "TIMEOUT", 0.2)
    real = girder_client.GirderClient(apiUrl=f"http://127.0.0.1:{server.getsockname()[1]}/api/v1")
    with server, real.session(mount._Session()):
        assert code(mount.GirderFS(real, "root").readdir, "/", None) == errno.EIO
        assert code(mount.GirderFS(real, "root").getattr, "/x") == errno.EIO


class FakeProcess:
    def __init__(self, args=(), **kwargs):
        self.args, self.kwargs = args, kwargs
        self.stdin = io.BytesIO()
        self.stdin.close = lambda: setattr(self, "stdin_closed", True)
        self.stdout = io.BytesIO(b"ready\n")
        self.stdin_closed = False

    def poll(self):
        return 0


@pytest.mark.parametrize("follow_parent", [True, False])
def test_child_gets_no_secrets_on_the_command_line(tmp_path, monkeypatch, follow_parent):
    monkeypatch.setenv("GIRDER_API_KEY", "the-api-key")
    monkeypatch.setenv("GIRDER_TOKEN", "the-token")
    monkeypatch.setattr(fuse_os, "load_fuse", lambda: None)
    monkeypatch.setattr(mount.subprocess, "Popen", FakeProcess)
    gc = SimpleNamespace(urlBase="http://x/api/v1/", token="the-token")
    handle = mount.start(gc, "folder-id", tmp_path, follow_parent=follow_parent)
    process = handle.process
    assert process.args[1:] == ["-m", "girder_bids.mount"]  # ne' segreti, ne' percorsi, ne' id
    env = process.kwargs["env"]
    assert "GIRDER_TOKEN" not in env and "GIRDER_API_KEY" not in env  # /proc/pid/environ resta leggibile
    assert process.kwargs["cwd"] == os.path.abspath(os.sep)
    sent = process.stdin.getvalue()
    assert json.loads(sent)["mountpoint"] == str(tmp_path) and json.loads(sent)["token"] == gc.token
    assert process.stdin_closed is not follow_parent  # la pipe resta aperta solo per l'API Python


def child_stdin(monkeypatch, **config):
    line = json.dumps({"api_url": "http://x/api/v1", "token": "t", "folder_id": "f", "mountpoint": "/m",
                       "follow_parent": False, **config}).encode()
    monkeypatch.setattr(mount.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(line + b"\n")))


def test_child_errors_have_no_paths(monkeypatch, capfd):
    def fail(gc, **kwargs):
        assert gc.token == "t" and "token" not in kwargs and "api_url" not in kwargs
        raise OSError(errno.EACCES, "Permission denied", "/path/sub-01")

    monkeypatch.setattr(mount, "serve", fail)
    child_stdin(monkeypatch)
    assert mount._main() == 1
    assert capfd.readouterr().out == "Cannot mount: Permission denied\n"


def test_unmount_when_the_parent_dies(monkeypatch):
    called = threading.Event()
    monkeypatch.setattr(fuse_os, "unmount_self", lambda path: called.set())
    read, write = os.pipe()
    thread = threading.Thread(target=mount._watch_parent, args=(read, "/m"), daemon=True)
    thread.start()
    assert not called.wait(0.1)  # padre vivo
    os.close(write)
    assert called.wait(5)
    os.close(read)


@pytest.mark.parametrize("returncode,calls", [(0, 0), (None, 1), (-9, 1)])
def test_close(monkeypatch, returncode, calls):
    stopped = []
    monkeypatch.setattr(fuse_os, "stop", lambda process, path: stopped.append(path))
    process = SimpleNamespace(poll=lambda: returncode, wait=lambda timeout: None, stdin=None)
    mount.Mount(process, "/m", "f").close()
    assert len(stopped) == calls


@pytest.mark.skipif(not os.path.exists("/proc/self/mountinfo"), reason="Linux")
def test_unmount_only_girder_bids(tmp_path, monkeypatch):
    info = tmp_path / "mountinfo"
    info.write_text(f"1 1 0:1 / {tmp_path}/a\\040b ro - fuse girder-bids ro\n"
                    f"2 1 0:2 / {tmp_path}/c ro - fuse girder-bids ro\n"
                    f"3 2 0:3 / {tmp_path}/c rw - fuse.sshfs host: rw\n")  # montato sopra
    monkeypatch.setattr(fuse_os, "MOUNTINFO", str(info))
    ran = []
    monkeypatch.setattr(fuse_os.subprocess, "run",
                        lambda cmd, **k: ran.append(cmd) or SimpleNamespace(returncode=0))
    fuse_os.unmount(tmp_path / "a b")
    for other in (tmp_path / "c", tmp_path / "not-mounted"):
        with pytest.raises(GirderBidsError, match="not a girder-bids mount"):
            fuse_os.unmount(other)
    assert len(ran) == 1 and ran[0][-1] == str(tmp_path / "a b")


def test_orphan_caches(tmp_path):
    cache = tmp_path / "c"
    with mount._cache(cache, 100, False) as live:
        dead = cache / "girder-bids-dead"  # lasciata da un processo ucciso: lock libero
        dead.mkdir()
        (dead / "lock").touch()
        (dead / "x.blk").write_bytes(b"patient")
        other = cache / "girder-bids-notes"  # senza lock: non e' nostra
        other.mkdir()
        with mount._cache(cache, 100, False):
            assert not dead.exists() and live.directory.exists() and other.exists()


def test_shared_disk_cache_survives_leftovers_and_writes_unique_temp_files(tmp_path):
    (tmp_path / "old.tmp").write_bytes(b"x" * 10)
    cache = mount.BlockCache(tmp_path, limit=1000)
    assert not (tmp_path / "old.tmp").exists()
    cache.put("k", b"abc")
    assert cache.get("k", 3) == b"abc" and not list(tmp_path.glob("*.tmp"))


def test_cache_dir_writable_by_others_is_refused(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    monkeypatch.setattr(fuse_os, "check_mountpoint", lambda p: p)
    with pytest.raises(mount.ParameterError, match="writable by other users"):
        mount._options(tmp_path / "mp", shared, "1G", False)
