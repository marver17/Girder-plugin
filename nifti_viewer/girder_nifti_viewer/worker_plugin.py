from girder_worker import GirderWorkerPluginABC


class NiftiWorkerPlugin(GirderWorkerPluginABC):
    """Rende nifti_ingest visibile al worker Celery (stesso schema di girder.worker_plugin)."""

    def __init__(self, app, *args, **kwargs):
        self.app = app

    def task_imports(self):
        return ["girder_nifti_viewer.tasks"]
