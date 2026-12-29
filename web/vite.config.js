import { fileURLToPath } from 'node:url';

import vue from '@vitejs/plugin-vue';
import { defineConfig } from 'vite';

const path = (p) => fileURLToPath(new URL(p, import.meta.url));
const girder = process.env.GIRDER_PROXY || 'http://localhost:8080';

// §4 del progetto, per ora solo in prova con `vite preview`. `frame-ancestors` manca perche' in Report-Only
// il browser lo ignora con un errore in console: va nell'header vero del server statico.
const CSP = "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    + "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'self'";

export default defineConfig({
    base: '/app/', // durante la transizione la UI Backbone resta su /
    plugins: [vue()],
    resolve: {
        // i moduli condivisi dei web client importano il core di Girder: qui risponde l'adattatore
        alias: {
            '@girder/core/rest': path('./src/api/rest.js'),
            '@girder/core/events': path('./src/api/events.js'),
        },
        // quei moduli stanno fuori da web/: NiiVue si risolve comunque dai node_modules di web/
        dedupe: ['@niivue/niivue'],
    },
    build: { assetsInlineLimit: 0 }, // nessun `data:` per i font: la CSP li bloccherebbe
    preview: {
        headers: {
            'Content-Security-Policy-Report-Only': CSP,
            'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff',
        },
    },
    server: {
        fs: {
            // solo le cartelle condivise, non tutto il repository (contiene .env e licenze)
            allow: [
                path('.'),
                path('../nifti_viewer/girder_nifti_viewer/web_client'),
                path('../bids_hive/girder_bids_hive/web_client'),
                path('../bids_import/girder_bids_import/web_client'),
            ],
        },
        // solo per lo sviluppo: Girder intero sulla stessa origine; l'app non rimanda mai alla sua UI
        proxy: Object.fromEntries(['/api', '/assets', '/static', '/plugin_static', '^/(\\?.*)?$']
            .map((route) => [route, girder])),
    },
});
