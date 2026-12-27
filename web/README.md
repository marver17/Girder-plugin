# NeuroGirder web

App statica sulle API di Girder (`docs/progetto-frontend.md`).

```bash
npm ci
npx playwright install chromium-headless-shell   # una volta: serve a `npm test` e `npm run e2e`
npm run dev          # http://localhost:5173/app/, Girder su :8080
npm test             # node --test; i test di sanitizzazione del Markdown girano in Chromium
npm run e2e          # Playwright con Girder finto
npm run build
```
