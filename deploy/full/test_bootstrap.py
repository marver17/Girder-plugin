"""Il bootstrap dei deploy non crea mai l'admin senza una password esplicita."""
import pytest
from girder.models.user import User

import bootstrap_girder


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GIRDER_ADMIN_LOGIN", "admin")
    monkeypatch.setenv("GIRDER_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.delenv("GIRDER_ADMIN_PASSWORD_FILE", raising=False)
    return monkeypatch


@pytest.mark.parametrize("password", ["", "changeme_admin"])
def testRefusesDefaultOrMissingPassword(db, env, password):
    env.setenv("GIRDER_ADMIN_PASSWORD", password)
    with pytest.raises(RuntimeError, match="GIRDER_ADMIN_PASSWORD"):
        bootstrap_girder.ensure_admin_user()
    assert User().findOne({"login": "admin"}) is None


def testExistingAdminNeedsNoPassword(db, env):
    env.setenv("GIRDER_ADMIN_PASSWORD", "una-password-lunga")
    bootstrap_girder.ensure_admin_user()
    env.setenv("GIRDER_ADMIN_PASSWORD", "")
    env.setenv("GIRDER_ADMIN_RESET_PASSWORD", "false")
    bootstrap_girder.ensure_admin_user()
    # un altro admin esiste gia': nessun nuovo account, nessun errore
    env.setenv("GIRDER_ADMIN_LOGIN", "secondo")
    bootstrap_girder.ensure_admin_user()
    assert User().findOne({"login": "secondo"}) is None


def testResetRefusesDefaultPassword(db, env):
    env.setenv("GIRDER_ADMIN_PASSWORD", "una-password-lunga")
    bootstrap_girder.ensure_admin_user()
    env.setenv("GIRDER_ADMIN_PASSWORD", "changeme_admin")
    env.setenv("GIRDER_ADMIN_RESET_PASSWORD", "true")
    with pytest.raises(RuntimeError, match="GIRDER_ADMIN_PASSWORD"):
        bootstrap_girder.ensure_admin_user()
