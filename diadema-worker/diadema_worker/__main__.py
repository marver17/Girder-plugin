import logging
import sys

from diadema_worker import main
import diadema_worker.mriqc  # noqa: F401  (registra il tool)
from diadema_worker import runner

runner.install()  # i tool con `runner: generic` nel manifest passano al runner generico

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())
