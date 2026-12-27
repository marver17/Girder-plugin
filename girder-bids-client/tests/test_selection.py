"""`selection`: passa al server per i tool a ruoli; il 400 `ambiguous` e' un errore chiaro."""
import json

import pytest
from girder_client import HttpError
from test_unit import fs, gc, h, ses, state  # noqa: F401 (fixture)

import girder_bids
from girder_bids.errors import translate


def test_ambiguous_error():
    body = {"message": "Choose with selection=all", "extra": {"code": "ambiguous", "ambiguous": []}}
    with pytest.raises(girder_bids.AmbiguousInputs, match="selection") as info:
        with translate():
            raise HttpError(400, json.dumps(body), "u", "POST")
    assert info.value.extra["code"] == "ambiguous"


def test_selection_only_for_role_tools(h, gc):  # noqa: F811
    with pytest.raises(girder_bids.ParameterError):
        h.mriqc.run(ses(h), selection="highest-run")


def test_selection_reaches_the_server(h, gc, fs):  # noqa: F811
    h.freesurfer.run(ses(h), selection="highest-run")
    assert gc.calls[-1][2]["selection"] == "highest-run"


def test_optional_role_left_empty(h, gc, fs):  # noqa: F811
    run = h.freesurfer.run(ses(h), t2w="none")
    assert gc.calls[-1][2]["t2wFileId"] == "none" and "T2w" not in run.command()
