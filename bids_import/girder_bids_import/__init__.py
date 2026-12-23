"""Plugin bids_import: staging privato e promozione di dataset BIDS già pronti."""
from girder.constants import AccessType
from girder.plugin import GirderPlugin


class BidsImportPlugin(GirderPlugin):
    DISPLAY_NAME = "BIDS Import"

    def load(self, info):
        from girder.models.folder import Folder

        from .rest import BidsImportResource

        # destinazione e stato della promozione, senza dati clinici
        Folder().exposeFields(level=AccessType.READ, fields={"bidsImport"})
        info["apiRoot"].bids_import = BidsImportResource()
