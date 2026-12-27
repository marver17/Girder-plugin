<script setup>
/**
 * Soggetto e sessione: ricerca, elenco delle sessioni, precedente/successivo (tasti P e N) nell'ordine delle
 * cartelle. Porting di nifti_viewer/views/SubjectPicker.js. `select(target, {skipped})` ritorna false se il
 * bersaglio non ha i volumi a video: P/N allora passa oltre.
 */
import { mdiChevronLeft, mdiChevronRight } from '@mdi/js';
import { onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';

import {
    neighbourSubject, sessionNames, subjectFolder, subjectSearch,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/models/layerSources.js';
import { firstAccepted, shortcutKey } from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';

const props = defineProps({
    root: { type: Object, required: true },
    current: { type: Object, required: true }, // {sub, ses}
    select: { type: Function, required: true },
    keys: { type: Boolean, default: true },
});

const MAX_MATCHES = 50;
// shortcut: ogni candidato costa una scansione della sessione; oltre questo numero P/N si ferma con un messaggio
const MAX_SKIP = 50;
const listId = useId();
const search = subjectSearch(props.root);
const text = ref(props.current.sub);
const sessions = ref([]);
const matches = ref([]);
const status = ref('');

let folder = null;
let loaded = null;
let loads = 0;
let requests = 0;
let scan = null;
let scanning = null;
let busy = false;
let dead = false;

async function loadSessions() {
    const load = ++loads;
    let found = null;
    let names = [];
    try {
        found = await subjectFolder(props.root, props.current.sub);
        names = found ? await sessionNames(found) : [];
    } catch {
        found = null;
    }
    // una richiesta piu' vecchia (il soggetto e' gia' cambiato) non sovrascrive le sessioni
    if (load !== loads) return;
    folder = found;
    sessions.value = names;
}

watch(() => `${props.current.sub} ${props.current.ses}`, () => {
    text.value = props.current.sub;
    loaded = loadSessions();
});

const none = (t) => `${[t.sub, t.ses].filter(Boolean).join(' ')} has none of the displayed volumes.`;

/** Un cambio alla volta. `task` ritorna il messaggio da mostrare (o null). */
async function run(task) {
    if (busy) return;
    busy = true;
    status.value = 'Loading…';
    try {
        const message = await task();
        if (!dead) status.value = message || '';
    } catch {
        if (!dead) status.value = 'Could not change subject. Check the connection and try again.';
    } finally {
        busy = false;
    }
}

const go = async (target) => (await props.select(target, { skipped: 0 }) === false ? none(target) : null);

async function typed(event) {
    const { value } = event.target;
    // scelta dall'elenco: l'evento non e' una digitazione
    const picked = (!event.inputType || event.inputType === 'insertReplacementText') && matches.value.includes(value);
    if (picked) {
        choose();
        return;
    }
    const request = ++requests;
    const stale = () => dead || request !== requests;
    try {
        const names = await search(value, MAX_MATCHES, stale);
        if (stale()) return;
        matches.value = names;
        status.value = names.length ? '' : 'No matching subject.';
    } catch {
        if (!stale()) status.value = 'Could not list the subjects.';
    }
}

/** Cambia soggetto solo con un'etichetta esistente, tenendo la sessione se c'e'. */
function choose() {
    const sub = text.value.trim();
    if (!sub || sub === props.current.sub) return;
    requests++; // i suggerimenti ancora in volo non coprono il messaggio
    if (!/^sub-[A-Za-z0-9]+$/.test(sub)) {
        status.value = 'No such subject.';
        return;
    }
    scan = null;
    run(async () => {
        const found = await subjectFolder(props.root, sub);
        if (!found) return 'No such subject.';
        const names = await sessionNames(found);
        return go({ sub, ses: names.includes(props.current.ses) ? props.current.ses : names[0] || null });
    });
}

function chooseSession(event) {
    scan = null;
    const target = { sub: props.current.sub, ses: event.target.value };
    run(() => go(target));
}

/** Candidati in ordine: le altre sessioni del soggetto, poi i soggetti vicini (prima o ultima sessione). */
async function* targets(delta) {
    const index = sessions.value.indexOf(props.current.ses);
    const { sub } = props.current;
    const own = [...sessions.value];
    let next = folder;
    for (let i = index + delta; index >= 0 && i >= 0 && i < own.length; i += delta) yield { sub, ses: own[i] };
    for (;;) {
        next = await neighbourSubject(props.root, next, delta);
        if (!next) return;
        const names = await sessionNames(next);
        yield { sub: next.name, ses: names[delta > 0 ? 0 : names.length - 1] || null };
    }
}

/** Il primo candidato accettato; un secondo tasto mentre si cerca annulla, dopo il limite si riprende da li'. */
function step(delta) {
    if (scanning) {
        scanning.cancelled = true;
        return;
    }
    run(async () => {
        await loaded;
        if (!folder) return 'This subject has no folder in the raw data.';
        if (!scan || scan.delta !== delta) scan = { delta, count: 0, targets: targets(delta) };
        const current = scan;
        const progress = { skipped: 0, cancelled: false };
        scanning = progress;
        let found;
        try {
            found = await firstAccepted(current.targets, (t, skipped) => {
                current.count += 1;
                if (skipped) {
                    status.value = `Checked ${skipped} subjects or sessions without the displayed volumes… `
                        + '(press P or N again to cancel)';
                }
                return props.select(t, { skipped });
            }, MAX_SKIP, progress);
        } finally {
            scanning = null;
        }
        if (dead || found.cancelled) {
            scan = null;
            return 'Search cancelled.';
        }
        if (found.capped) {
            return `Stopped after ${MAX_SKIP} subjects or sessions with none of the displayed volumes: `
                + 'press P or N to continue.';
        }
        scan = null;
        if (found.target) return null;
        if (!current.count) return delta < 0 ? 'First subject' : 'Last subject';
        return 'No other subject or session has an image matching the ones shown.';
    });
}

function shortcut(event) {
    const delta = { p: -1, n: 1 }[shortcutKey(event)];
    if (delta && !document.querySelector('dialog[open]')) step(delta);
}

onMounted(() => {
    loaded = loadSessions();
    // in cattura: sul canvas il viewer ferma la propagazione dei tasti
    if (props.keys) document.addEventListener('keydown', shortcut, true);
});
onBeforeUnmount(() => {
    dead = true;
    if (scanning) scanning.cancelled = true;
    document.removeEventListener('keydown', shortcut, true);
});
</script>

<template>
    <div class="ng-subjects">
        <button type="button" class="ng-icon" aria-label="Previous subject or session" title="Previous (P)"
                @click="step(-1)"><v-icon :icon="mdiChevronLeft" size="18" /></button>
        <form @submit.prevent="choose">
            <input v-model="text" class="ng-id" type="search" :list="listId" aria-label="Subject"
                   autocomplete="off" @focus="$event.target.select()" @input="typed">
            <datalist :id="listId"><option v-for="m in matches" :key="m" :value="m" /></datalist>
        </form>
        <select v-if="sessions.length" :value="current.ses" class="ng-id" aria-label="Session" @change="chooseSession">
            <option v-for="s in sessions" :key="s" :value="s">{{ s }}</option>
        </select>
        <button type="button" class="ng-icon" aria-label="Next subject or session" title="Next (N)"
                @click="step(1)"><v-icon :icon="mdiChevronRight" size="18" /></button>
        <span class="ng-secondary" role="status">{{ status }}</span>
    </div>
</template>
