// Test nel browser sulla build servita da `vite preview` (con la CSP in Report-Only). Girder e' finto:
// le risposte di /api le da' page.route (e2e/girder.js), e il proxy punta a una porta chiusa.
import { defineConfig } from '@playwright/test';

export default defineConfig({
    testDir: './e2e',
    outputDir: './node_modules/.e2e-results',
    forbidOnly: true,
    use: { baseURL: 'http://127.0.0.1:4174/app/' },
    webServer: {
        command: 'npm run build && npm run preview -- --host 127.0.0.1 --port 4174 --strictPort',
        url: 'http://127.0.0.1:4174/app/',
        env: { GIRDER_PROXY: 'http://127.0.0.1:9' },
        reuseExistingServer: false, // un server gia' acceso potrebbe inoltrare al Girder vero
    },
});
