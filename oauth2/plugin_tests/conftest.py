"""
Shim per eseguire oauth_test.py (scritto per `tests.base.TestCase` di Girder 3,
non più presente in Girder 5) sotto pytest-girder, senza riscrivere il test.
"""
import sys
import types
import unittest

import pytest
from pytest_girder import assertions


class _TestCase(unittest.TestCase):
    server = None  # iniettato dalla fixture _bind_server

    def setUp(self):
        # il vecchio base.TestCase azzerava il DB a ogni setUp (il test lo richiama a mano)
        from girder.models.folder import Folder
        from girder.models.group import Group
        from girder.models.setting import Setting
        from girder.models.token import Token
        from girder.models.user import User

        for model in (User, Group, Folder, Token, Setting):
            model().collection.delete_many({})

    def request(self, *args, **kwargs):
        return self.server.request(*args, **kwargs)

    def assertStatus(self, response, code):
        assertions.assertStatus(response, code)

    def assertStatusOk(self, response):
        assertions.assertStatusOk(response)

    def assertNotHasKeys(self, obj, keys):
        for k in keys:
            self.assertNotIn(k, obj)


_base = types.ModuleType("tests.base")
_base.TestCase = _TestCase
_base.enabledPlugins = []
_base.startServer = _base.stopServer = lambda *a, **k: None  # gestiti da pytest-girder
_tests = types.ModuleType("tests")
_tests.base = _base
sys.modules.setdefault("tests", _tests)
sys.modules.setdefault("tests.base", _base)


@pytest.fixture(autouse=True)
def _bind_server(request):
    if isinstance(request.instance, _TestCase):
        request.instance.server = request.getfixturevalue("server")
