# Worker BIDS Hive per la validazione dei dataset (I4): bids-validator (v2, Deno, binario compilato
# distribuito come pacchetto PyPI) + hive_worker. Girder gli consegna i job con POST {url}/jobs (F1.g);
# il manifest e' hive_worker/manifests/bids-validator.yaml, da approvare nella pagina admin (Workers, Test).
# Build dalla root del repo: docker build -f bids-validator-worker/Dockerfile .
FROM python:3.12-slim

# versione fissata: un validatore diverso puo' dare problemi diversi sullo stesso dataset
RUN pip install --no-cache-dir bids-validator-deno==3.1.1

COPY hive-worker /opt/hive-worker
RUN rm -rf /opt/hive-worker/.venv && pip install --no-cache-dir /opt/hive-worker

# utente non root; HOME scrivibile per la cache di Deno, i dati dei job in /tmp (rimossi a fine job)
RUN useradd --system --create-home --home-dir /home/worker worker
USER worker
# ripiego se `bids-validator-deno --version` non risponde; come la versione installata sopra
ENV WORKER_TOOL_VERSION=3.1.1
ENV HOME=/home/worker PYTHONUNBUFFERED=1 WORKER_PORT=8000 WORKER_TOOLS=bids-validator
EXPOSE 8000
CMD ["python", "-m", "hive_worker"]
