import '@fontsource-variable/atkinson-hyperlegible-next';
import '@fontsource-variable/atkinson-hyperlegible-mono';

import { createApp, reactive } from 'vue';

import App from './App.vue';
import events from './api/events.js';
import { startSession, takeTokenFromUrl } from './auth.js';
import { fetchBranding, landingPath, makeBranding } from './branding.js';
import { peekRoute, rememberRoute } from './returnTo.js';
import { createAppRouter } from './router.js';
import vuetify from './vuetify.js';
import './style.css';
import './looks.css';

const fromProvider = takeTokenFromUrl(); // prima istruzione: nessuna richiesta col token nell'URL
// al rientro da OAuth senza una pagina da riaprire si va a quella di atterraggio
const goLanding = fromProvider && !peekRoute();

const session = reactive({ user: null, expired: false, unreachable: false, stale: false });
// build cambiata sotto la scheda: un pezzo caricato a richiesta non esiste piu' e il clic non farebbe nulla
window.addEventListener('vite:preloadError', () => {
    session.stale = true;
});
let router = null;

const brand = reactive(makeBranding());
async function refreshBrand() {
    Object.assign(brand, await fetchBranding());
    document.title = brand.name;
}

events.on('g:login', (user) => {
    session.user = user;
    if (user) session.expired = false;
});
events.on('g:sessionExpired', () => {
    session.expired = true;
    if (!router) return; // all'avvio ci pensa la guardia del router
    const route = router.currentRoute.value;
    if (route.meta.public) return;
    rememberRoute(route.fullPath);
    router.replace({ name: 'login' });
});

refreshBrand();

startSession()
    .catch(() => {
        session.unreachable = true;
    })
    .finally(() => {
        const app = createApp(App).use(vuetify).provide('session', session)
            .provide('brand', brand).provide('refreshBrand', refreshBrand);
        // senza risposta di Girder niente router: si rimanderebbe al login chi forse e' gia' entrato
        if (!session.unreachable) {
            router = createAppRouter();
            router.onError((error) => {
                if (/dynamically imported module|module script|preload/i.test(error?.message)) session.stale = true;
            });
            app.use(router);
        }
        app.mount('#app');
        if (goLanding && session.user) landingPath().then((path) => router.replace(path));
    });
