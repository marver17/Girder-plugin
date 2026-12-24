"""L'unico punto che dipende dal sistema operativo. Provato solo su Linux: i rami macOS e Windows no."""
import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .errors import GirderBidsError, ParameterError

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
INSTALL = ("Install: pip install 'girder-bids-client[mount]', plus the FUSE library of your system "
           "(Linux: libfuse and fusermount3, package 'fuse3'; macOS: macFUSE or FUSE-T; Windows: WinFsp)")
FSNAME = "girder-bids"
MOUNTINFO = "/proc/self/mountinfo"
MOUNT_HINT = ("On Linux check /dev/fuse. Ubuntu's AppArmor allows mountpoints only under your home, /tmp, /mnt, "
              "/media or /run/user, and may block mounts from a snap or flatpak terminal (e.g. VS Code installed "
              "as a snap): use a regular terminal")


def load_fuse():
    """Il modulo mfusepy, che cerca lui libfuse / macFUSE / FUSE-T / winfsp-*.dll (FUSE_LIBRARY_PATH per forzarla)."""
    try:
        import mfusepy
    except ImportError:
        raise GirderBidsError(f"FUSE support is not installed. {INSTALL}") from None
    except OSError:
        raise GirderBidsError(f"The FUSE library was not found. {INSTALL}") from None
    return mfusepy


def mount_options():
    """Opzioni di `FUSE(...)`. Niente `allow_other`: il mount lo vede solo chi l'ha creato."""
    # attr_timeout=0: un file cambiato sul server mostra subito la dimensione nuova al kernel
    options = {"foreground": True, "nothreads": True, "ro": True, "fsname": FSNAME, "attr_timeout": 0}
    if WINDOWS:
        options.update(uid=-1, gid=-1)  # WinFsp: i file appaiono dell'utente che monta
    return options


def owner():
    """(uid, gid) dei file mostrati."""
    return (0, 0) if WINDOWS else (os.getuid(), os.getgid())


def check_mountpoint(path):
    """Il mountpoint e' una cartella vuota; con WinFsp, invece, non deve esistere."""
    path = Path(os.path.abspath(os.path.expanduser(path)))
    try:
        if WINDOWS:
            if path.exists():
                raise ParameterError("On Windows the mountpoint must not exist")
        elif any(path.iterdir()):
            raise ParameterError("The mountpoint must be an existing empty directory")
    except (FileNotFoundError, NotADirectoryError):
        raise ParameterError("The mountpoint must be an existing empty directory") from None
    except OSError as e:
        raise GirderBidsError(f"Cannot use the mountpoint ({e.strerror}): if a previous mount died, "
                              "run 'girder-bids umount' on it") from None
    return path


def private_directory(path):
    """Cartella solo per l'utente (0700), non un link e non di altri. Su Windows valgono le ACL del profilo."""
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or (not WINDOWS and path.stat().st_uid != os.getuid()):
        raise GirderBidsError("The cache directory is a link or belongs to another user")
    path.chmod(0o700)
    return path


def detached():
    """Argomenti di `Popen` perche' il Ctrl-C del terminale non arrivi al processo del mount."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def lock(fd, block=True):
    """Lock esclusivo sul file aperto `fd`, rilasciato alla chiusura (anche se il processo muore).
    Con `block=False` ritorna False se lo tiene un altro."""
    try:
        if WINDOWS:
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK if block else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
    except OSError:
        if block:
            raise
        return False
    return True


def _is_ours(path):
    """Linux: il mount in cima a `path` e' un mount girder-bids (fsname in mountinfo, senza toccare il mount)."""
    wanted = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    source = None
    with open(MOUNTINFO, encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            left, _, right = line.partition(" - ")
            # spazi e simili sono scritti in ottale (\040)
            point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), left.split()[4])
            if point == wanted:
                source = right.split()[1]  # l'ultimo e' quello in cima
    return source == FSNAME


def unmount(mountpoint, lazy=False):
    """Smonta. `lazy` (Linux): stacca subito anche se un programma sta usando il mount."""
    path = os.path.abspath(os.path.expanduser(mountpoint))  # niente stat: il mount puo' essere morto
    if WINDOWS:
        raise GirderBidsError("On Windows stop the process that runs the mount (Ctrl-C with --foreground)")
    if MACOS:
        command = ["umount", path]
    else:
        if sys.platform.startswith("linux") and not _is_ours(path):
            raise GirderBidsError("Cannot unmount: not a girder-bids mount")
        tool = shutil.which("fusermount3") or shutil.which("fusermount")
        if not tool:
            raise GirderBidsError(f"fusermount3 not found. {INSTALL}")
        command = [tool, "-u", *(["-z"] if lazy else []), "--", path]
    if subprocess.run(command, capture_output=True).returncode:
        raise GirderBidsError("Cannot unmount: not mounted, or a program (or a shell's current directory) "
                              "is still using it")


def _unmount_anyway(path):
    try:
        unmount(path)
    except GirderBidsError:
        with contextlib.suppress(GirderBidsError):  # gia' smontato, oppure in uso
            unmount(path, lazy=True)


def stop(process, path):
    """Dal padre: chiude il mount servito da `process`."""
    if WINDOWS:  # non c'e' un comando per smontare: si ferma il processo
        process.terminate()
    else:
        _unmount_anyway(path)


def unmount_self(path):
    """Dal processo del mount, quando il padre e' morto."""
    if WINDOWS:
        os._exit(0)  # la cache temporanea la rimuove il mount successivo
    _unmount_anyway(path)
