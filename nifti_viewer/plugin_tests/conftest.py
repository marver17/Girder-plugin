import pytest
from girder.utility import search


@pytest.fixture(autouse=True)
def _reset_nifti_search_mode():
    # pytest-girder ricarica il plugin a ogni test; addSearchMode rifiuta i duplicati.
    search._allowedSearchMode.pop("nifti", None)


@pytest.fixture
def folder(admin, fsAssetstore):
    from girder.models.folder import Folder
    from girder.models.user import User

    # fsAssetstore: serve un assetstore per gli upload
    return Folder().createFolder(
        User().load(admin["_id"], force=True), "test", parentType="user", creator=admin
    )


@pytest.fixture(autouse=True)
def ingest_queue(monkeypatch):
    """
    Niente task veri su RabbitMQ: l'upload di un NIfTI accoda nifti_ingest (F1.e). Qui si registrano
    gli ID accodati; `ingest_queue.inline = True` esegue l'ingest subito, nel test.
    """
    from girder_nifti_viewer import tasks

    class Queue(list):
        inline = False

    queue = Queue()

    def apply_async(args, **opts):
        # senza Job Girder ne' token utente (vedi _uploadHandler)
        assert opts == {"girder_job_disable": True, "girder_client_token": ""}, opts
        (file_id,) = args
        queue.append(file_id)
        if queue.inline:
            from girder.models.file import File

            from girder_nifti_viewer import _ingestNiftiFile

            _ingestNiftiFile(File().load(file_id, force=True))

    monkeypatch.setattr(tasks.nifti_ingest, "apply_async", apply_async)
    return queue
