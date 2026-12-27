"""Riga di comando nel log, log senza codici ANSI, limite di memoria assente, zombie (#75, #84, #85)."""

import os
import subprocess
import time

import hive_worker as dw
from hive_worker import limits, mriqc


def test_comando_in_testa_al_log_del_tool(tmp_path):
    with open(tmp_path / "tool.log", "ab") as out:
        mriqc.log_command(out, ["mriqc", "/tmp/a b/input", "--nprocs", "4"])
        subprocess.run(["echo", "output"], stdout=out, check=True)
    assert (tmp_path / "tool.log").read_text() == "Command: mriqc '/tmp/a b/input' --nprocs 4\noutput\n"


def test_log_del_tool_senza_codici_ansi(tmp_path):
    path = tmp_path / "tool.log"
    path.write_bytes(b"\x1b[1;31m[ERROR]\x1b[0m x\r\n50%\r100%\n")
    dw._strip_ansi(str(path))
    assert path.read_bytes() == b"[ERROR] x\r\n50%\r100%\n"


def test_limite_di_memoria_assente_detto_chiaro():
    assert limits.describe_memory(None, 2 * 1024 ** 3) == ("2.0 GiB", "not detected")


def test_i_figli_morti_vengono_raccolti():
    pid = os.posix_spawn("/bin/true", ["true"], {})
    for _ in range(200):
        with open(f"/proc/{pid}/stat") as f:
            if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                break
        time.sleep(0.01)
    dw.reap_orphans()
    assert not os.path.exists(f"/proc/{pid}")
    dw.reap_orphans()  # senza figli non solleva
