import logging
import os
import sys

from hive_worker import TASKS, load_secret, main, protect_process
import hive_worker.mriqc  # noqa: F401  (registra il tool)
from hive_worker import checks, runner

runner.install()  # i tool con `runner: generic` nel manifest passano al runner generico
# WORKER_TOOLS: i soli tool che questa immagine sa eseguire (es. bids-validator senza mriqc); vuoto = tutti
_only = {t.strip() for t in os.environ.get("WORKER_TOOLS", "").split(",") if t.strip()}
# con WORKER_MANIFEST_DIR l'immagine offre solo i suoi manifest, non i task Python del pacchetto
if os.environ.get("WORKER_MANIFEST_DIR"):
    _only = (_only or set(runner.MANIFESTS)) & set(runner.MANIFESTS) or {""}
for _tool in [t for t in TASKS if _only and t not in _only]:
    del TASKS[_tool]

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    protect_process()
    secret = load_secret()  # letto e cancellato prima di eseguire qualunque tool (anche le prove all'avvio)
    checks.disable_unusable()
    if not TASKS:
        logging.getLogger("hive_worker").warning("no tool to offer: check WORKER_MANIFEST_DIR and WORKER_TOOLS")
    runner.purge_subjects()
    sys.exit(main(secret=secret))
