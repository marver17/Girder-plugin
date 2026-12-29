# App web (web/, base /app/) servita da nginx non root. Contesto: la radice del repository; l'app importa moduli
# dei web client dei plugin. Nessun segreto nell'immagine: parla con Girder sulla stessa origine (/api/v1).
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS build
WORKDIR /src
COPY web/package.json web/package-lock.json web/
RUN cd web && npm ci --no-audit --no-fund
COPY web web
COPY nifti_viewer/girder_nifti_viewer/web_client nifti_viewer/girder_nifti_viewer/web_client
COPY bids_hive/girder_bids_hive/web_client bids_hive/girder_bids_hive/web_client
COPY bids_import/girder_bids_import/web_client bids_import/girder_bids_import/web_client
RUN cd web && npx vite build

FROM nginxinc/nginx-unprivileged:1.29-alpine@sha256:0c79d56aee561a1d81c63f00eee5fb5fe29279560cdc55e91425133104c7fbe6
COPY deploy/k8s/components/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/web/dist /usr/share/nginx/html/app
