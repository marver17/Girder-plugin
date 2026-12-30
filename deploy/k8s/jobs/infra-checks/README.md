# Infrastruttura: TLS, immagini, NetworkPolicy (I2, I4, I5)

- I4 (`images.py`): immagini di pod e ScaledJob, registro, digest, `latest`, dimensioni sui nodi (solo CSV).
- I2 e I5 (`probe.py`): da un pod con la policy di un worker, Girder risponde in HTTPS solo con la CA interna e
  MongoDB, RabbitMQ, Redis, il DB di Keycloak e la porta 8080 di Girder non sono raggiungibili.

**Prerequisiti**: permesso `get nodes` (risorsa di cluster) oltre a quelli sul namespace; KEDA installato.
Nessuna credenziale.

```bash
deploy/k8s/jobs/infra-checks/run.sh <ctx>      # --dry-run per il solo controllo lato server
```

**Esito**: lo script esce 1 se una prova di I2/I5 fallisce; per I4 si legge la riga finale di riepilogo (nessuna
soglia). In locale: `python3 images.py --selftest`.

**Crea e cancella**: ConfigMap e pod `infra-probe`, tolti alla fine.

Annotare le immagini e i digest elencati
(esiti: vedi il paper, Table 1 e materiale supplementare).
