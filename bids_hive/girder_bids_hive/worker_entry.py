"""Entry point `girder_worker_plugins` di BIDS Hive.

I tool di calcolo non usano Celery (F1.f): questo plugin serve solo al worker generico di Girder sul nodo
Girder, che consuma le code `local` e `celery` (cancellazione e copia di cartelle, import, nifti_ingest).
"""

import logging
import os

logger = logging.getLogger(__name__)


def _apply_conf_overrides(app):
    # Con --pool=solo il thread principale e' bloccato durante il task: nessun heartbeat AMQP, RabbitMQ
    # chiude la connessione dopo 60 s, l'ack fallisce e il messaggio viene riconsegnato in un ciclo senza fine.
    app.conf.broker_heartbeat = 0
    app.conf.broker_transport_options = {
        **app.conf.broker_transport_options,
        "heartbeat": 0,
    }
    app.conf.worker_cancel_long_running_tasks_on_connection_loss = True
    # Task lunghi: un messaggio alla volta, e se il worker muore torna in coda invece di andare perso.
    app.conf.worker_prefetch_multiplier = 1
    app.conf.task_acks_late = True
    app.conf.task_reject_on_worker_lost = True
    # NON impostare task_ignore_result=True: girder_worker usa lo stato del task per inviare la PUT finale
    # che chiude il Job; senza, il job resta RUNNING per sempre.


def _on_worker_init(app):
    _apply_conf_overrides(app)
    # L'URL che il server mette nel task (spesso "localhost") non e' quello con cui il worker lo raggiunge:
    # girder_worker lo riscrive con GIRDER_WORKER_API_URL, che qui di default e' GIRDER_API_URL.
    if os.environ.get("GIRDER_API_URL"):
        os.environ.setdefault("GIRDER_WORKER_API_URL", os.environ["GIRDER_API_URL"])


class DiademaWorkerPlugin:
    def __init__(self, girder_worker_app):
        from celery.signals import worker_init

        self.app = girder_worker_app

        # girder_worker.app istanzia questo plugin PRIMA di app.config_from_object(..., force=True), che
        # cancellerebbe quanto scritto ora su app.conf: gli override si applicano su worker_init.
        # La variabile d'ambiente si imposta li' per non toccare il processo del server, che importa
        # anch'esso girder_worker.app.
        worker_init.connect(lambda **kwargs: _on_worker_init(self.app), weak=False)

        # La copia di cartelle gira qui (coda `local`), non nel server: senza questo
        # binding le copie ereditano lo stato dei job.
        # Best-effort: l'import di girder esegue loadConfig() e non deve poter
        # impedire l'avvio del worker.
        try:
            from .copy_events import bind as _bind_copy_events

            _bind_copy_events()
        except Exception:
            logger.warning("[bids_hive] copy_events binding not registered", exc_info=True)

    def task_imports(self):
        return []


def load_worker_plugin(celery_app):
    return DiademaWorkerPlugin(celery_app)
