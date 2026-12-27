# Worker push di BIDS Hive per MRIQC (mriqc e mriqc-group) su una release stabile.
# 26.1.1 (nipreps/mriqc:26.1.1, digest dell'indice multi-arch): fissata per digest, cosi' i risultati sono
# confrontabili con `docker run nipreps/mriqc:26.1.1` in locale. Cambiarla cambia gli IQM: va annunciato.
# L'immagine e' un ambiente pixi senza pip (si aggiunge con ensurepip); niente Celery ne' girder_worker.
FROM nipreps/mriqc@sha256:1681044b678caba0de8b4df8a7f33f83a38173098d468acfb885cb29a4efe15c

# versioni di hive-worker/uv.lock (Python >= 3.10)
RUN python -m ensurepip \
    && python -m pip install --no-cache-dir "setuptools>=61" girder-client==5.0.27 pyyaml==6.0.5

COPY hive-worker /opt/hive-worker
RUN python -m pip install --no-cache-dir --no-deps --no-build-isolation /opt/hive-worker

WORKDIR /opt/hive-worker
# utente non root dell'immagine nipreps (uid 1000): HOME e la cache TemplateFlow inclusa sono scrivibili
# ~/.config dell'immagine e' di root: senza questo matplotlib avvisa a ogni run
ENV MPLCONFIGDIR=/tmp/matplotlib
# ripiego se `mriqc --version` non risponde; va cambiata insieme al FROM
ENV WORKER_TOOL_VERSION=26.1.1
USER mriqc
ENTRYPOINT []
CMD ["python", "-m", "hive_worker"]
