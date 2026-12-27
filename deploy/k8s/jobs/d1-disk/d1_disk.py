#!/usr/bin/env python3
"""Prova di scrittura sul tipo di volume dell'assetstore (test D1). Stampa una riga JSON per prova.

- dd_direct: 4 GiB sequenziali, bs=1M, oflag=direct e fsync finale;
- dd_buffered: come sopra senza O_DIRECT (termine di paragone per le scritture di Girder, che sono bufferizzate);
- girder_chunks: lo schema del FilesystemAssetstoreAdapter di Girder 5 con file da 5 MiB (un solo chunk ciascuno,
  il client spezza oltre 64 MiB): file temporaneo in temp/, riapertura in append, blocchi da 64 KiB con SHA-512,
  poi rinomina in xx/yy/<sha512>. Girder non fa fsync: il tempo e' riportato prima e dopo un sync finale.
`python3 d1_disk.py --selftest` prova tutto in piccolo sotto la cartella corrente (O_DIRECT non va su tmpfs).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

MIB = 1 << 20
BUF = 65536  # BUF_SIZE dell'adapter


def dd(root, block, count, direct):
    """Scrive len(block)*count byte passandoli a dd (dati non nulli senza leggere /dev/urandom)."""
    path = os.path.join(root, "dd.bin")
    flags = ["oflag=direct"] if direct else []
    start = time.monotonic()
    p = subprocess.Popen(["dd", f"of={path}", "bs=1M", "iflag=fullblock", "conv=fsync", "status=none", *flags],
                         stdin=subprocess.PIPE)
    for _ in range(count):
        p.stdin.write(block)
    p.stdin.close()
    if p.wait():
        raise SystemExit("dd failed")
    seconds = time.monotonic() - start
    size = os.path.getsize(path)
    assert size == len(block) * count
    os.unlink(path)
    return {"bytes": size, "seconds": round(seconds, 2), "MB_s": round(size / seconds / 1e6, 1)}


def girder_chunks(root, block, files, file_size):
    store = os.path.join(root, "assetstore")
    temp = os.path.join(store, "temp")
    os.makedirs(temp)
    start = time.monotonic()
    for n in range(files):
        # ogni file e' diverso: nessuna deduplica per contenuto
        offset = (n % 8) * MIB
        data = n.to_bytes(8, "big") + block[offset:offset + file_size - 8]
        assert len(data) == file_size
        fd, path = tempfile.mkstemp(dir=temp)
        os.close(fd)
        digest = hashlib.sha512()
        with open(path, "a+b") as out:
            for i in range(0, file_size, BUF):
                piece = data[i:i + BUF]
                out.write(piece)
                digest.update(piece)
        name = digest.hexdigest()
        folder = os.path.join(store, name[0:2], name[2:4])
        os.makedirs(folder, exist_ok=True)
        shutil.move(path, os.path.join(folder, name))
    written = time.monotonic() - start
    os.sync()
    synced = time.monotonic() - start
    size = files * file_size
    shutil.rmtree(store)
    return {"bytes": size, "files": files, "seconds": round(written, 2), "MB_s": round(size / written / 1e6, 1),
            "seconds_with_sync": round(synced, 2), "MB_s_with_sync": round(size / synced / 1e6, 1)}


def run(root, blocks, files, reps, pause):
    block = os.urandom(64 * MIB)
    tests = {"dd_direct": lambda: dd(root, block, blocks, True),
             "dd_buffered": lambda: dd(root, block, blocks, False),
             "girder_chunks": lambda: girder_chunks(root, block, files, 5 * MIB)}
    for name, test in tests.items():
        for rep in range(1, reps + 1):
            os.sync()
            time.sleep(pause)
            print(json.dumps({"test": name, "rep": rep, **test()}), flush=True)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        with tempfile.TemporaryDirectory(dir=".") as here:
            run(here, 1, 3, 1, 0)
        print("selftest ok")
    else:
        run(os.environ.get("WORKDIR", "/data"), 64, 819, 3, 10)  # 4 GiB e 819 x 5 MiB (~4 GiB)
