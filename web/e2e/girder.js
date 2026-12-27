/**
 * Girder finto per i test nel browser: solo dati sintetici. Ogni test fallisce anche per errori JavaScript,
 * violazioni della CSP o richieste a /api che il finto non conosce.
 */
import { test as base, expect } from '@playwright/test';

export const USER = { _id: 'u1', login: 'ada' };
export const TOKEN = 'token-finto';
export const COLLECTIONS = [
    {
        _id: 'c1', name: 'Synthetic study A', description: 'Made-up data for tests',
        public: false, size: 1234567890, updated: '2026-12-20T10:00:00+00:00',
    },
    { _id: 'c2', name: `synthetic_${'long'.repeat(20)}`, description: 'Name with no break points',
        public: true, size: 0, updated: '2026-11-02T10:00:00+00:00' },
];

export const test = base.extend({
    // risposte per percorso (senza /api/v1): valore JSON, oppure funzione (request) => opzioni di fulfill
    girder: async ({ page }, use) => {
        const girder = {
            routes: {
                'user/me': (request) => ({ json: request.headers()['girder-token'] === TOKEN ? USER : null }),
                'oauth/provider': [],
                'system/public_settings': {},
                homepage: {},
                'bids_hive/instance': { banner: { text: '', enabled: false, until: null }, landingCollection: null },
                collection: COLLECTIONS,
                'bids_import/datasets': [],
                'bids_hive/tools': {},
                'bids_hive/widget_settings': { can_launch: true },
            },
            sentTokens: [],
            consoleErrors: [],
        };
        const problems = [];
        page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
        page.on('console', (message) => {
            if (/content security policy/i.test(message.text())) problems.push(message.text());
            else if (message.type() === 'error') girder.consoleErrors.push(message.text());
        });
        await page.exposeFunction('reportCspViolation', (violation) => problems.push(violation));
        await page.addInitScript(() => {
            document.addEventListener('securitypolicyviolation', (e) => {
                window.reportCspViolation(`CSP: ${e.violatedDirective} ${e.blockedURI}`);
            });
        });
        await page.route('**/api/**', async (route) => {
            const request = route.request();
            const path = new URL(request.url()).pathname.replace('/api/v1/', '');
            const token = request.headers()['girder-token'];
            if (token) girder.sentTokens.push(token);
            if (!(path in girder.routes)) {
                problems.push(`unmocked request: ${request.method()} ${path}`);
                return route.fulfill({ status: 404, json: { message: 'Not mocked' } });
            }
            const reply = girder.routes[path];
            return route.fulfill(typeof reply === 'function' ? reply(request) : { json: reply });
        });
        await use(girder);
        expect(problems).toEqual([]);
    },
});

/** Sessione gia' aperta: il token si scrive una volta sola, non a ogni ricarica. */
export async function signedIn(page) {
    await page.addInitScript((token) => {
        if (window.origin === 'null') return; // il riquadro chiuso del report: niente storage
        if (!sessionStorage.getItem('e2e.seeded')) localStorage.setItem('girderToken', token);
        sessionStorage.setItem('e2e.seeded', '1');
    }, TOKEN);
}

export const storedToken = (page) => page.evaluate(() => localStorage.getItem('girderToken'));

export { expect };
