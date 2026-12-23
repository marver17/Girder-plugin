"""
Task Celery di nifti_viewer sulla coda `local` (F1.e): il parse dei NIfTI caricati scarica il file e
invoca nibabel, lavoro pesante che non deve girare nel processo di Girder. La coda `local` e' servita
solo dal worker accanto a Girder (accesso a DB e assetstore), come i task di girder/tasks.py.
"""
from girder_worker.app import app


@app.task(queue="local")
def nifti_ingest(fileId: str):
    from girder.models.file import File

    from girder_nifti_viewer import _ingestNiftiFile

    file = File().load(fileId, force=True)
    if file is not None:  # file cancellato prima che il task partisse: niente da fare
        _ingestNiftiFile(file)
