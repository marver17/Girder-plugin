"""Plugin bids_import: staging privato e promozione di dataset BIDS già pronti, indice dei dataset."""
from pathlib import Path

from girder.constants import AccessType
from girder.plugin import GirderPlugin, registerPluginStaticContent


class BidsImportPlugin(GirderPlugin):
    DISPLAY_NAME = "BIDS Import"

    def load(self, info):
        from girder.models.folder import Folder

        from . import dataset
        from .rest import BidsImportResource

        # bidsImport: destinazione e stato della promozione; bids: descrizione filtrata del dataset
        Folder().exposeFields(level=AccessType.READ, fields={"bidsImport", "bids"})
        # indici parziali: solo le cartelle indicizzate, non tutte quelle di Girder con valore nullo
        partial = {"partialFilterExpression": {"bids": {"$exists": True}}}
        Folder().ensureIndices([("bids.description.DatasetType", partial), ("bids.description.Name", partial),
                                ("bids.participants.columns.name", partial)])
        dataset.bind()
        info["apiRoot"].bids_import = BidsImportResource()
        registerPluginStaticContent(
            plugin="bids_import",
            css=["/style.css"],
            js=["/bids-import.umd.cjs"],
            staticDir=Path(__file__).parent / "web_client" / "dist",
            tree=info["serverRoot"],
        )
