"""
DIADEMA Pipeline Plugin per Girder v5

Orchestratore per analisi neuroimaging multi-tool:
  - MRI QC (MRIQC)
  - FreeSurfer recon-all
  - LST-AI lesion segmentation

Ogni tool gira in un container Docker dedicato e comunica
tramite Celery worker + RabbitMQ.
"""

import logging
from pathlib import Path

from girder.constants import AccessType
from girder.models.item import Item
from girder.plugin import GirderPlugin, registerPluginStaticContent

logger = logging.getLogger(__name__)


class DiademaPlugin(GirderPlugin):
    DISPLAY_NAME = "DIADEMA Pipeline"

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
        Item().exposeFields(level=AccessType.READ, fields={"diadema"})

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

        info["apiRoot"].diadema_pipeline = DiademaResource()

        registerPluginStaticContent(
            plugin="diadema_pipeline",
            css=[],
            js=["/diadema-pipeline.umd.cjs"],
            staticDir=Path(__file__).parent / "web_client" / "dist",
            tree=info["serverRoot"],
        )

        logger.info("[diadema_pipeline] plugin loaded (REST: /api/v1/diadema_pipeline)")
