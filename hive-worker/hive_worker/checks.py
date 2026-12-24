"""Controlli all'avvio del worker: un tool che non puo' riuscire (licenza FreeSurfer mancante o rifiutata,
versione sotto il `min_version` del manifest) non si offre a Girder, invece di far fallire un job dopo ore.

Il contenuto della licenza e' un segreto: non va mai nei log ne' nei messaggi.
"""

import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from hive_worker import DISABLED, TASKS, clean_env, runner

log = logging.getLogger("hive_worker")

LICENSE_SECONDS = 30
VERSION_SECONDS = 60  # il primo `--version` di un tool Python puo' essere lento
_REJECTED = re.compile(r"license (key|file)", re.IGNORECASE)  # FreeSurfer 8.1: chiave rifiutata o file assente
_VERSION = re.compile(r"\d+(?:\.\d+)+")


def freesurfer_license():
    """Motivo per cui la licenza non va, o None. Presenza e forma (email, numero, chiavi), poi un binario
    che la verifica: `mris_volmask` su un soggetto inesistente controlla la licenza prima di tutto
    (`recon-all -version` no) e finisce in pochi secondi."""
    home = os.environ.get("FREESURFER_HOME")
    paths = [os.environ.get("FS_LICENSE")] if os.environ.get("FS_LICENSE") else \
        [os.path.join(home, n) for n in ("license.txt", ".license")] if home else []
    path = next((p for p in paths if os.path.isfile(p)), None)
    if not path:
        return "FreeSurfer license file not found: mount it and set FS_LICENSE"
    try:
        lines = [x.strip() for x in Path(path).read_text().splitlines() if x.strip()]
    except (OSError, UnicodeDecodeError):
        return "FreeSurfer license file is not readable by the worker user"
    if len(lines) < 3 or "@" not in lines[0] or not lines[1].isdigit():
        return "FreeSurfer license file has an unexpected format (email, number and keys on separate lines)"
    exe = shutil.which("mris_volmask")
    if exe:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                r = subprocess.run([exe, "nosubject"], cwd=tmp, env={**clean_env(), "SUBJECTS_DIR": tmp},
                                   capture_output=True, text=True, errors="replace", timeout=LICENSE_SECONDS)
            if _REJECTED.search(r.stdout + r.stderr):
                return "FreeSurfer rejected the license (checked with mris_volmask)"
            if r.returncode not in (126, 127):  # 126/127: binario non eseguibile, esito ignoto
                return None
        except (OSError, subprocess.TimeoutExpired) as e:  # esito ignoto: non si blocca il tool
            log.warning("FreeSurfer license check failed to run: %s", type(e).__name__)
    log.warning("FreeSurfer license not verified with a FreeSurfer binary")
    return None


def too_old(manifest):
    """Motivo per cui lo strumento e' troppo vecchio per il manifest, o None. Versione ignota = rifiutata."""
    minimum = manifest.get("min_version")
    if not minimum:
        return None
    found = _VERSION.search(runner.tool_version(manifest["version_command"], timeout=VERSION_SECONDS))
    if not found:
        return f"the tool version could not be detected (the manifest requires {minimum} or later)"
    a, b = ([int(x) for x in v.split(".")] for v in (found.group(), minimum))
    size = max(len(a), len(b))
    if a + [0] * (size - len(a)) < b + [0] * (size - len(b)):
        return f"tool version {found.group()} is older than the required {minimum}"
    return None


def disable_unusable():
    """Toglie da TASKS i tool che non possono riuscire e ne tiene il motivo in DISABLED (`GET /health`)."""
    for tool in list(TASKS):
        reason = freesurfer_license() if tool == "freesurfer" else None
        reason = reason or too_old(runner.MANIFESTS.get(tool) or {})
        if reason:
            del TASKS[tool]
            DISABLED[tool] = reason
            log.error("tool %s disabled, its jobs are not accepted: %s", tool, reason)
