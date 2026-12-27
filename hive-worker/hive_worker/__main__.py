import logging
import os
import sys

from hive_worker import TASKS, load_secret, main, protect_process
import hive_worker.mriqc  # noqa: F401  (registra il tool)
from hive_worker import checks, runner

runner.install()  # i tool con `runner: generic` nel manifest passano al runner generico
# WORKER_TOOLS: i soli tool che questa immagine sa eseguire (es. bids-validator senza mriqc); vuoto = tutti
_only = {t.strip() for t in os.environ.get("WORKER_TOOLS", "").split(",") if t.strip()}
for _tool in [t for t in TASKS if _only and t not in _only]:
    del TASKS[_tool]

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    protect_process()
    secret = load_secret()  # letto e cancellato prima di eseguire qualunque tool (anche le prove all'avvio)
    checks.disable_unusable()
    runner.purge_subjects()
    sys.exit(main(secret=secret))
