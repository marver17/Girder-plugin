import os

import pytest

# BIDS Hive nei test di validazione: nessun dispatcher (nessun worker), come nei test di bids_hive
os.environ.setdefault("DIADEMA_DISPATCHER", "0")


@pytest.fixture
def people(admin, user, fsAssetstore):
    """admin, uploader con WRITE sulla collection di destinazione, collega con solo READ, estraneo."""
    from girder.constants import AccessType
    from girder.models.collection import Collection
    from girder.models.user import User

    colleague = User().createUser("colleague", "password", "Col", "League", "colleague@example.org")
    stranger = User().createUser("stranger", "password", "Str", "Anger", "stranger@example.org")
    coll = Collection().createCollection("study", creator=admin, public=False)
    coll = Collection().setUserAccess(coll, user, AccessType.WRITE, save=True)
    coll = Collection().setUserAccess(coll, colleague, AccessType.READ, save=True)
    return {"admin": admin, "uploader": user, "colleague": colleague, "stranger": stranger, "collection": coll}
