"""
BIDS Hive Plugin per Girder v5

Orchestratore per analisi neuroimaging multi-tool:
  - MRI QC (MRIQC)
  - FreeSurfer recon-all
  - LST-AI lesion segmentation

Ogni tool gira su un worker registrato per URL (hive_worker): job pull via HTTPS.
"""

import logging
from pathlib import Path

from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item
from girder.plugin import GirderPlugin, registerPluginStaticContent

logger = logging.getLogger(__name__)


class DiademaPlugin(GirderPlugin):
    DISPLAY_NAME = "BIDS Hive"

    def load(self, info):
        from girder.plugin import getPlugin

        # Dipendenze: job (modello Job) e worker (da cui il job pull si distacca)
        getPlugin("jobs").load(info)
        getPlugin("worker").load(info)

        from .rest import DiademaResource
        from .settings import (
            PluginSettings,
        )  # registra validatori e default  # noqa: F401

        from .models.batch import DiademaBatch

        # Esponi il campo diadema (tutti i dati di elaborazione) via REST
        Item().exposeFields(level=AccessType.READ, fields={"diadema", "diademaProvenance"})
        # parametri e autore della variante: il client sceglie le varianti da qui, non dal nome della cartella
        Folder().exposeFields(level=AccessType.READ, fields={"diademaVariant"})

        # Istanzia il modello batch al load: è qui che initialize() crea gli
        # indici e registra exposeFields, non alla prima richiesta REST.
        DiademaBatch()

        # Le copie non ereditano lo stato dei job della sorgente
        from . import copy_events

        copy_events.bind()

        from . import pull_jobs

        pull_jobs.bind(info)

        # Stato DIADEMA della sessione scritto dal server dagli eventi del job pull
        from girder import events

        from .rest import sync_diadema_from_job

        events.bind("jobs.job.update.after", "diadema_status", sync_diadema_from_job)

        # Bersagli generici (I3): un altro plugin li registra con targets.register_target
        from . import targets

        targets.bind()

        resource = DiademaResource()
        targets.bind_routes(resource)

        from . import cohort  # ricerca coorte ed export (F3 ridotta)

        cohort.bind_routes(resource)

        from . import qc  # revisione QC v1

        qc.bind_routes(resource)
        info["apiRoot"].bids_hive = resource
        # vecchio percorso (prima del nome BIDS Hive): lo usano worker e immagini gia' distribuiti.
        # shortcut: alias senza scadenza, da togliere quando nessun worker chiama piu' /diadema_pipeline
        info["apiRoot"].diadema_pipeline = resource

        registerPluginStaticContent(
            plugin="bids_hive",
            css=[],
            js=["/bids-hive.umd.cjs"],
            staticDir=Path(__file__).parent / "web_client" / "dist",
            tree=info["serverRoot"],
        )

        logger.info("[bids_hive] plugin loaded (REST: /api/v1/bids_hive)")
