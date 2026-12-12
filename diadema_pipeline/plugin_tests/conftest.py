import pytest


@pytest.fixture(autouse=True)
def _no_web_client_dist(monkeypatch):
    # load() richiede web_client/dist (build vite); nei test non serve il bundle.
    import girder_diadema_pipeline

    monkeypatch.setattr(girder_diadema_pipeline, "registerPluginStaticContent", lambda **kw: None)
