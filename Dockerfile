######### Dockerfile for Girder 5 #########
# Builds a Girder 5 server image with the BIDS Hive plugins
# (oauth2, nifti_viewer, bids_hive, bids_import) pre-installed.
#
# Girder is served as an ASGI app via uvicorn, as recommended by the
# Girder 5 deployment guide:
#   https://girder.readthedocs.io/en/latest/deployment.html

FROM ubuntu:22.04

LABEL maintainer="Mario Verdicchio <marioverd95@gmail.com>"

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=en_US.UTF-8 \
    LC_ALL=C.UTF-8

# Pinned Girder commit for reproducible builds (matches the worker images).
ENV GIRDER_COMMIT=203cd86a409e0b3a88d619508b7372210ced7a60

RUN apt-get update && apt-get install -qy \
    gcc \
    libpython3-dev \
    python3-venv \
    git \
    libldap2-dev \
    libsasl2-dev \
    python3-pip \
    curl \
    locales \
    ca-certificates \
    # tzdata: kombu/celery fanno ZoneInfo("UTC") all'import; senza, il worker
    # Celery di Girder (code celery/local) va in crash-loop all'avvio.
    tzdata \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Non-root user
RUN groupadd -g 1000 girder && \
    useradd -m -u 1000 -g girder -s /bin/bash girder

# tini for correct signal handling / zombie reaping (PID 1)
RUN curl -fsSL https://github.com/krallin/tini/releases/download/v0.19.0/tini -o /sbin/tini && \
    echo "93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c  /sbin/tini" | sha256sum -c - && \
    chmod +x /sbin/tini

# Node.js (for building plugin web clients): repository apt di NodeSource con chiave, senza eseguire script remoti
RUN mkdir -p /etc/apt/keyrings && \
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o /etc/apt/keyrings/nodesource.asc && \
    echo "b42e0321dabdc24e892115da705cf061167eac12a317f23d329862d0aa0a271d  /etc/apt/keyrings/nodesource.asc" \
        | sha256sum -c - && \
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.asc] https://deb.nodesource.com/node_22.x nodistro main" \
        > /etc/apt/sources.list.d/nodesource.list && \
    apt-get update && apt-get install -qy nodejs && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Isolated virtualenv instead of --break-system-packages (PEP 668)
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir --upgrade pip setuptools wheel "uvicorn[standard]"

RUN mkdir /girder /plugins && \
    mkdir -p /home/girder/.local/share/girder /workspace /data/assetstore && \
    chown -R girder:girder /girder /plugins /home/girder /workspace /data /opt/venv

# Da qui in poi tutto gira come `girder`: venv, dist-info e sorgenti dei plugin nascono suoi, cosi' l'entrypoint
# puo' reinstallare i plugin da /workspace senza un `chown -R` finale (che ricopiava tutto il venv in un nuovo strato).
USER girder

# Girder (pinned commit)
RUN git config --global --add safe.directory /girder && \
    git clone https://github.com/girder/girder.git /girder && \
    cd /girder && git checkout "$GIRDER_COMMIT"
RUN cd /girder/girder/web && npm i && npm run build
RUN pip install --no-cache-dir /girder
# Personalizzazione dell istanza (nome, benvenuto, logo, pagina iniziale in Markdown): plugin ufficiale, stessa serie di girder-jobs
RUN pip install --no-cache-dir girder-homepage==5.0.27

# ── Plugin: oauth2 ───────────────────────────────────────────────────────────
COPY --chown=girder:girder ./oauth2 /plugins/oauth2
RUN cd /plugins/oauth2/girder_oauth/web_client && \
    npm install && npm run build
RUN pip install --no-cache-dir /plugins/oauth2

# ── Plugin: nifti_viewer (with frontend build) ───────────────────────────────
COPY --chown=girder:girder ./nifti_viewer /plugins/nifti_viewer
RUN cd /plugins/nifti_viewer/girder_nifti_viewer/web_client && \
    npm install && npm run build
RUN pip install --no-cache-dir /plugins/nifti_viewer

# ── Plugin: bids_hive (with frontend build) ───────────────────────────
COPY --chown=girder:girder ./bids_hive /plugins/bids_hive
RUN cd /plugins/bids_hive/girder_bids_hive/web_client && \
    npm install && npm run build
RUN pip install --no-cache-dir /plugins/bids_hive

# ── Plugin: bids_import (staging, indice dei dataset, scheda del dataset) ────
COPY --chown=girder:girder ./bids_import /plugins/bids_import
RUN cd /plugins/bids_import/girder_bids_import/web_client && \
    npm install && npm run build
RUN pip install --no-cache-dir /plugins/bids_import

# Trim npm cache to reduce image size
RUN npm cache clean --force

# Dipendenze di test (pytest-girder & co.): solo nell'immagine di sviluppo,
# attivate dal docker-compose.yml di root con INSTALL_TEST_DEPS=true.
ARG INSTALL_TEST_DEPS=false
RUN if [ "$INSTALL_TEST_DEPS" = "true" ]; then \
        pip install --no-cache-dir pytest "pytest-girder==5.0.27" httmock; \
    fi

EXPOSE 8080
# connessioni ferme tenute oltre l'attesa del proxy (nginx 60 s, Traefik 90 s): altrimenti un upload può prendere 502 (#99)
ENV UVICORN_TIMEOUT_KEEP_ALIVE=120

# tini as PID 1; default command serves Girder's ASGI app via uvicorn.
# (deploy/* compose files override `command` to run the entrypoint script,
#  which bootstraps Girder and then execs uvicorn.)
ENTRYPOINT ["/sbin/tini", "--"]
CMD ["uvicorn", "girder.asgi:app", "--host", "0.0.0.0", "--port", "8080"]
