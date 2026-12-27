"""Personalizzazione dell'istanza: impostazione `diadema.instance` e route pubblica `GET /bids_hive/instance`."""

import json

import pytest
from girder.constants import AccessType
from girder.models.collection import Collection
from girder.models.setting import Setting

pytestmark = pytest.mark.plugin("bids_hive")

KEY = "diadema.instance"
DEFAULT = {"banner": {"text": "", "enabled": False, "until": None}, "landingCollection": None}


def _value(text="Manutenzione", enabled=True, until=None, landing=None):
    return {"banner": {"text": text, "enabled": enabled, "until": until}, "landingCollection": landing}


def _put(server, user, value):
    return server.request(path="/system/setting", method="PUT", user=user,
                          params={"key": KEY, "value": json.dumps(value)})


def _get(server, user=None):
    resp = server.request(path="/bids_hive/instance", user=user)
    assert resp.status.startswith("200"), (resp.status, resp.json)
    return resp.json


def test_default_anonymous(server, db):
    assert _get(server) == DEFAULT


@pytest.mark.parametrize("value", [
    [],
    {**DEFAULT, "extra": 1},
    {"banner": DEFAULT["banner"]},
    {**DEFAULT, "banner": {**DEFAULT["banner"], "color": "red"}},
    _value(text="x" * 301),
    _value(text=5),
    _value(enabled="true"),
    _value(until="domani"),
    _value(until="2026-13-01"),
    _value(until=20270101),
    _value(landing="non-un-id"),
    _value(landing="0123456789abcdef01234567"),
])
def test_invalid_values(server, admin, value):
    resp = _put(server, admin, value)
    assert resp.status.startswith("400"), (resp.status, resp.json)


def test_admin_writes_user_does_not(server, admin, user):
    assert _put(server, user, _value()).status.startswith("403")
    assert _put(server, None, _value()).status.startswith("401")
    assert _get(server) == DEFAULT
    resp = _put(server, admin, _value(text="  <b>Ciao</b>  " + " " * 300, until="2999-01-01T10:00:00Z"))
    assert resp.status.startswith("200"), resp.json
    assert _get(server) == _value(text="<b>Ciao</b>", until="2999-01-01T10:00:00+00:00")


def test_until_saved_normalized(server, admin):
    _put(server, admin, _value(until="2999-01-01"))
    assert _get(server)["banner"]["until"] == "2999-01-01T23:59:59.999999+00:00"
    _put(server, admin, _value(until="2999-01-01T10"))
    assert _get(server)["banner"]["until"] == "2999-01-01T10:00:00+00:00"


def test_public_landing_collection_for_anonymous(server, admin):
    coll = Collection().createCollection("pubblica", creator=admin, public=True)
    Setting().set(KEY, _value(landing=str(coll["_id"])))
    assert _get(server)["landingCollection"] == str(coll["_id"])


def test_null_restores_default(server, admin):
    Setting().set(KEY, _value())
    assert _put(server, admin, None).status.startswith("200")
    assert _get(server) == DEFAULT


@pytest.mark.parametrize("until,enabled", [
    (None, True),
    ("2999-01-01", True),
    ("2000-01-01", False),
    ("2000-01-01T00:00:00+02:00", False),
    ("2000-01-01T00:00:00", False),
])
def test_until(server, db, until, enabled):
    Setting().set(KEY, _value(until=until))
    banner = _get(server)["banner"]
    assert banner["enabled"] is enabled
    assert banner["text"] == ("Manutenzione" if enabled else "")


def test_disabled_banner_hides_draft(server, db):
    Setting().set(KEY, _value(enabled=False))
    assert _get(server)["banner"] == {"text": "", "enabled": False, "until": None}


def test_date_only_lasts_the_whole_day(server, db):
    from datetime import datetime, timezone

    Setting().set(KEY, _value(until=datetime.now(timezone.utc).date().isoformat()))
    assert _get(server)["banner"]["enabled"] is True


def test_private_landing_collection(server, admin, user):
    from girder.models.user import User

    member = User().createUser(login="member", password="password", firstName="M", lastName="M",
                               email="member@example.com")
    coll = Collection().createCollection("privata", creator=admin, public=False)
    Collection().setUserAccess(coll, member, AccessType.READ, save=True)
    cid = str(coll["_id"])
    Setting().set(KEY, _value(landing=cid))
    assert _get(server)["landingCollection"] is None
    assert _get(server, user)["landingCollection"] is None
    assert _get(server, member)["landingCollection"] == cid
    assert _get(server, admin)["landingCollection"] == cid
    Collection().remove(coll)  # collezione cancellata dopo il salvataggio: nessun errore
    assert _get(server, admin)["landingCollection"] is None
