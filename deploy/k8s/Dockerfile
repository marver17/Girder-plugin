# Immagine Girder per Kubernetes: quella del Dockerfile di radice (plugin gia' installati) piu' lo script di
# bootstrap, che negli stack Compose arriva dal mount di /workspace.
ARG BASE=neurogirder/girder-base
FROM ${BASE}
COPY deploy/full/bootstrap_girder.py /opt/bootstrap_girder.py
