# Deploy full

Stack completo dietro nginx (TLS). Avvio: `cp .env.example .env`, compilarlo, `docker compose up -d --build`
(vedi anche il README principale).

## Spazio libero riservato dall'assetstore

Con meno di **10 GB liberi** sul disco dell'assetstore Girder rifiuta gli upload, anche quelli dei derivati
dei worker (`Assetstore is unavailable or has insufficient free space`). La soglia e' in MiB nella variabile
`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES` (predefinita 10240; `0` o un valore non valido valgono il
predefinito). Per cambiarla, aggiungerla all'`environment` del servizio `girder` in `docker-compose.yml`
(metterla solo in `.env` non basta) e ricrearlo con `docker compose up -d girder`:

```yaml
GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES: "2048"
```
