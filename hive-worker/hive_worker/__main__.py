import logging
import sys

from hive_worker import main
import hive_worker.mriqc  # noqa: F401  (registra il tool)
from hive_worker import runner

runner.install()  # i tool con `runner: generic` nel manifest passano al runner generico

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())
