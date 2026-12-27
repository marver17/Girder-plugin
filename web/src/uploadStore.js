/** Un upload alla volta, fuori dalle viste: sopravvive al cambio di pagina e al nuovo accesso. */
import { reactive } from 'vue';

import events from './api/events.js';
import { getCurrentUser } from './auth.js';
import { createJob, run } from './upload.js';

export const store = reactive({ job: null });
const signedIn = () => getCurrentUser()?._id ?? null;

export const resume = () => store.job && run(store.job, signedIn);

export function start(options) {
    store.job = reactive(createJob({ ...options, userId: signedIn() }));
    return resume();
}

// un altro utente non eredita la coda del precedente
events.on('g:login', (user) => {
    if (!store.job) return;
    if (user && user._id !== store.job.userId) {
        store.job.pauseRequested = true;
        store.job = null;
    }
});

// ricaricare la pagina perde la coda (i file scelti non si possono conservare): il browser chiede conferma
globalThis.addEventListener?.('beforeunload', (event) => {
    if (store.job && !['ready', 'finished'].includes(store.job.status)) event.preventDefault();
});
