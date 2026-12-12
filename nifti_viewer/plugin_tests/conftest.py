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
