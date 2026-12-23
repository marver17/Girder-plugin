import logging
import sys

from diadema_worker import main
import diadema_worker.mriqc  # noqa: F401  (registra il tool)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())
