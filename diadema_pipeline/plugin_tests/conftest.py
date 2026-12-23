import os

import pytest

# niente thread dispatcher nei test: lo chiamano esplicitamente (`pull_jobs.dispatch()`)
os.environ["DIADEMA_DISPATCHER"] = "0"


@pytest.fixture(autouse=True)
def _no_web_client_dist(monkeypatch):
    # load() richiede web_client/dist (build vite); nei test non serve il bundle.
    import girder_diadema_pipeline

    monkeypatch.setattr(girder_diadema_pipeline, "registerPluginStaticContent", lambda **kw: None)
