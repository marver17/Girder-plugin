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
        from girder_jobs.models.job import Job

        from . import log_redact

        log_redact.install()  # prima di tutto: niente token nei log di accesso (#89)

        # Dipendenze: job (modello Job) e worker (da cui il job pull si distacca)
        getPlugin("jobs").load(info)
        getPlugin("worker").load(info)

        from .rest import DiademaResource
        from .settings import PluginSettings  # noqa: F401 (registra validatori e default)

        from .models.batch import DiademaBatch

        # Esponi il campo diadema (tutti i dati di elaborazione) via REST
        Item().exposeFields(level=AccessType.READ, fields={"diadema", "diademaProvenance"})
        # parametri e autore della variante: il client sceglie le varianti da qui, non dal nome della cartella
        Folder().exposeFields(level=AccessType.READ, fields={"diademaVariant"})
        # chi ha lanciato il job: solo per l'admin del sito (mai nella provenienza ne' negli export)
        Job().exposeFields(level=AccessType.SITE_ADMIN, fields={"userId"})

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

        from .rest import hide_job_labels, hide_worker_secrets, sync_diadema_from_job

        events.bind("jobs.job.update.after", "diadema_status", sync_diadema_from_job)
        # le route di girder_jobs che restituiscono job all'utente
        for route in ("get.job", "get.job/all", "get.job/:id", "put.job/:id", "put.job/:id/cancel"):
            events.bind(f"rest.{route}.after", "bids_hive_job_labels", hide_job_labels)

        events.bind("rest.get.system/setting.after", "bids_hive_worker_secrets", hide_worker_secrets)

        # Bersagli generici (I3): un altro plugin li registra con targets.register_target
        from . import targets

        targets.bind()

        resource = DiademaResource()
        targets.bind_routes(resource)

        from . import cohort  # ricerca coorte ed export (F3 ridotta)

        cohort.bind_routes(resource)

        from . import matrix  # matrice soggetti x tool di un dataset (app web)

        matrix.bind_routes(resource)

        from . import qc  # revisione QC v1

        qc.bind_routes(resource)
        info["apiRoot"].bids_hive = resource

        registerPluginStaticContent(
            plugin="bids_hive",
            css=[],
            js=["/bids-hive.umd.cjs"],
            staticDir=Path(__file__).parent / "web_client" / "dist",
            tree=info["serverRoot"],
        )

        logger.info("[bids_hive] plugin loaded (REST: /api/v1/bids_hive)")
