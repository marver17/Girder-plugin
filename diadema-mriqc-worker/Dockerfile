# Pinned: digest dell'immagine MRIQC v25.1.0.dev45 attualmente deployata
# ("latest" non è riproducibile e può rompere la compatibilità al rebuild)
FROM nipreps/mriqc@sha256:e4b8800c8fb716dc81ae6c7cf2009b4da09eec8ae3caba8aa2083ed4fa94d100

# Install git
RUN apt-get update && apt-get install -qy git && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Pinned al commit girder usato da server e worker (v5.0.10-4-g203cd86a4)
ARG GIRDER_REF=203cd86a409e0b3a88d619508b7372210ced7a60
RUN git clone https://github.com/girder/girder.git /opt/girder && \
    git -C /opt/girder checkout ${GIRDER_REF}

# Build tools
RUN pip install --no-cache-dir setuptools setuptools_scm wheel

# Stack girder_worker (senza web server)
RUN pip install --no-cache-dir -e /opt/girder/clients/python
RUN pip install --no-cache-dir -e /opt/girder/worker
RUN pip install --no-cache-dir -e /opt/girder/plugins/worker

# diadema_pipeline è montato come volume a /opt/diadema_pipeline
# e installato in editable mode all'avvio (live-edit di tasks.py senza rebuild)

WORKDIR /opt

ENTRYPOINT []

CMD ["sh", "-c", \
     "pip install --no-cache-dir --no-build-isolation --no-deps -e /opt/diadema_pipeline && \
      celery -A girder_worker.app worker \
        --queues=diadema_mriqc \
        --loglevel=info \
        --pool=solo \
        --concurrency=1 \
        --heartbeat-interval=0 \
        --include=girder_diadema_pipeline.tasks"]
