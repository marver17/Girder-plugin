"""Mount contro lo stack di sviluppo, con soli dati sintetici creati e cancellati qui.

La prima parte usa `GirderFS` senza FUSE (letture Range e permessi veri); la seconda monta davvero e si salta,
con il motivo, dove FUSE non puo' montare.
"""
import errno
import gzip
import hashlib
import os
import subprocess
import sys
import uuid

import girder_client
import pytest
from test_integration import URL, h, user  # noqa: F401 (fixture)

import girder_bids
from girder_bids import mount

pytestmark = pytest.mark.integration
NAMES = ["sub-01_ses-01_T1w.json", "sub-01_ses-01_T1w.nii", "sub-01_ses-01_T1w.nii.gz"]


@pytest.fixture(scope="module")
def data(h, tmp_path_factory):  # noqa: F811
    """ds/sub-01/ses-01/anat con un solo item di tre file (come dopo la promozione); .nii oltre un blocco."""
    import nibabel as nib
    import numpy as np

    tmp = tmp_path_factory.mktemp("synthetic-mount")
    image = np.random.default_rng(0).integers(0, 500, (128, 128, 160)).astype("int16")  # 5 MB
    for name in NAMES[1:]:
        nib.save(nib.Nifti1Image(image, np.eye(4)), tmp / name)
    (tmp / NAMES[0]).write_text('{"Modality": "MR"}')
    gc = h.gc
    coll = gc.createCollection(f"girder-bids-client-test-{uuid.uuid4().hex[:8]}")
    try:
        ds = gc.createFolder(coll["_id"], "ds", parentType="collection")
        folder = ds
        for name in ("sub-01", "ses-01", "anat"):
            folder = gc.createFolder(folder["_id"], name)
        item = gc.createItem(folder["_id"], NAMES[2])
        for name in NAMES:
            gc.uploadFileToItem(item["_id"], str(tmp / name))
        yield {"dataset": ds, "path": f"/collection/{coll['name']}/ds", "local": tmp, "image": image}
    finally:
        gc.delete(f"collection/{coll['_id']}")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


ANAT = "sub-01/ses-01/anat"


def test_ranges_against_girder(h, data):  # noqa: F811
    fs = mount.GirderFS(h.gc, data["dataset"]["_id"])
    assert sorted(fs.readdir(f"/{ANAT}", None))[2:] == NAMES
    for name in NAMES:
        expected = (data["local"] / name).read_bytes()
        fh = fs.open(f"/{ANAT}/{name}", os.O_RDONLY)
        size = len(expected)
        for offset, length in [(0, 352), (size // 2, 1000), (size - 7, 100), (size, 10), (size + 5, 10),
                               (mount.BLOCK - 3, 10), (0, size)]:
            assert fs.read(name, length, offset, fh) == expected[offset:offset + length], (name, offset)
    assert gzip.decompress(fs.read("x", 10**8, 0, fh)) == (data["local"] / NAMES[1]).read_bytes()


def test_no_read_access(h, user, data):  # noqa: F811
    with pytest.raises(girder_bids.PermissionDenied):
        user["hive"].dataset(data["dataset"]["_id"])
    fs = mount.GirderFS(user["hive"].gc, data["dataset"]["_id"])
    with pytest.raises(OSError) as e:
        fs.readdir("/", None)
    assert e.value.errno == errno.EACCES
    gc = girder_client.GirderClient(apiUrl=URL)
    gc.setToken("x" * 64)  # token non valido o scaduto
    with pytest.raises(OSError) as e:
        mount.GirderFS(gc, data["dataset"]["_id"]).readdir("/", None)
    assert e.value.errno == errno.EACCES


@pytest.fixture
def mounted(h, data, tmp_path):  # noqa: F811
    """Mount vero della cartella del dataset; smontato sempre."""
    point, cache = tmp_path / "mnt", tmp_path / "cache"
    point.mkdir()
    try:
        handle = h.mount(data["path"], point, cache_dir=cache)
    except girder_bids.GirderBidsError as e:
        if "FUSE could not mount" not in str(e) and "not installed" not in str(e):
            raise
        pytest.skip(f"cannot mount here: {e}")
    with handle:
        yield handle, point, cache
    assert handle.process.returncode == 0 and not os.path.ismount(point) and list(cache.iterdir()) == []


def test_real_mount(mounted, data):
    import nibabel as nib
    import numpy as np

    _, point, cache = mounted
    assert os.listdir(point) == ["sub-01"] and sorted(os.listdir(point / ANAT)) == NAMES
    for name in NAMES:
        assert digest(point / ANAT / name) == digest(data["local"] / name)
    for name in NAMES[1:]:
        assert np.array_equal(np.asanyarray(nib.load(point / ANAT / name).dataobj), data["image"])
    assert list(cache.glob("girder-bids-*/*.blk"))
    for write in (lambda: (point / "new").write_text("x"), lambda: (point / ANAT / NAMES[0]).unlink()):
        with pytest.raises(OSError) as e:
            write()
        assert e.value.errno == errno.EROFS


def test_real_mount_cli(mounted, data, tmp_path):
    """`mounted` salta dove non si monta; qui si prova il comando su un secondo mountpoint."""
    point = tmp_path / "cli"
    point.mkdir()
    env = {**os.environ, "GIRDER_API_URL": URL, "GIRDER_TOKEN": os.environ["GIRDER_TEST_TOKEN"]}
    env.pop("GIRDER_API_KEY", None)

    def cli(*argv):
        return subprocess.run([sys.executable, "-m", "girder_bids.cli", *argv], env=env, capture_output=True,
                              text=True, timeout=60)

    done = cli("mount", data["path"], str(point))
    try:
        assert done.returncode == 0, done.stderr
        assert os.listdir(point) == ["sub-01"]
    finally:
        done = cli("umount", str(point))
    assert done.returncode == 0 and os.listdir(point) == [], done.stderr
