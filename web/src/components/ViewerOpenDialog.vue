<script setup>
/**
 * "Open image": le immagini di una sessione raggruppate (dati grezzi, derivati per tool), con nome BIDS a pezzi,
 * tipo, matrice e peso; si apre sopra il pannello attivo, accanto o al suo posto. `open()` la mostra.
 */
import { computed, reactive, ref, shallowRef } from 'vue';

import { sessionCandidates } from '../../../nifti_viewer/girder_nifti_viewer/web_client/models/layerSources.js';
import { pool } from '../api/datasets.js';
import { restRequest } from '../api/rest.js';
import { describeImage, groupImages, matchesImage } from '../bidsName.js';
import { size } from '../format.js';
import { toolName } from '../matrix.js';
import { TEXT } from '../viewerText.js';
import ViewerSubjects from './ViewerSubjects.vue';

// pick(azione, id): 'overlay' | 'new' | 'replace' | 'surface'
const emit = defineEmits(['pick']);
const dialog = ref(null);
const context = shallowRef(null); // {dataset, current, candidates, surfaces, loaded, *Blocked, overlayName}
const current = shallowRef(null);
const list = shallowRef([]);
const details = reactive({}); // id -> {size, matrix}
const query = ref('');
const picked = ref('');
const note = ref('');
let request = 0;

const rows = computed(() => {
    const images = list.value.filter((c) => !context.value.loaded.includes(c.id))
        .map((c) => ({ ...c, ...describeImage(c) }));
    // le superfici si accendono sul pannello attivo: solo quelle della sua sessione
    const surfaces = current.value === context.value.current
        ? context.value.surfaces.map((s) => ({ ...s, ...describeImage(s), title: s.name, type: 'surface' })) : [];
    return [...images, ...surfaces];
});
const shown = computed(() => rows.value.filter((r) => matchesImage(r, query.value)));
const groups = computed(() => groupImages(shown.value));
const chosen = computed(() => shown.value.find((r) => r.id === picked.value) ?? null);
const count = computed(() => {
    if (note.value) return note.value;
    if (shown.value.length) return `${shown.value.length} ${shown.value.length === 1 ? 'file' : 'files'}`;
    return query.value ? 'Nothing matches the search.' : 'No other image in this session.';
});
function heading({ key, group, tool }) {
    if (key === 'surfaces') return TEXT.surfaces;
    if (group === 'raw') return TEXT.rawData;
    return tool ? toolName({ id: tool, title: tool }) : TEXT.outsideBids;
}
/** Invio su una riga apre l'immagine; sul titolo del gruppo chiuso lo apre. */
function enter(event) {
    if (event.target.tagName === 'SUMMARY') return;
    event.preventDefault();
    pickDefault();
}

/** Peso e matrice arrivano dall'item, poche richieste alla volta; l'elenco si vede subito. */
function loadDetails(images) {
    pool(images.filter((c) => !details[c.id]), async ({ id }) => {
        const item = await restRequest({ url: `item/${id}`, error: null }).catch(() => null);
        if (item) {
            details[id] = { size: size(item.size ?? 0),
                matrix: item.nifti?.meta?.dimensions?.filter((d) => d > 0).join(' × ') ?? null };
        }
    }, 4);
}

function open(value) {
    context.value = value;
    current.value = value.current;
    list.value = value.candidates;
    query.value = '';
    picked.value = '';
    note.value = '';
    request++;
    dialog.value.showModal();
    loadDetails(value.candidates);
}

/** Soggetto o sessione cambiati: l'elenco si ricarica; una risposta vecchia non sovrascrive. */
async function show(target) {
    current.value = target;
    const mine = ++request;
    list.value = [];
    note.value = 'Loading…';
    try {
        const { candidates } = await sessionCandidates(context.value.dataset, target.sub, target.ses);
        if (mine !== request) return true;
        list.value = candidates;
        note.value = '';
        loadDetails(candidates);
    } catch {
        if (mine === request) note.value = 'Could not list the images of this session.';
    }
    return true;
}

const blocked = (action) => ({ overlay: context.value.overlayBlocked, new: context.value.newBlocked })[action];
const can = (action) => !!chosen.value && !blocked(action);

function pick(action) {
    if (action !== 'surface' && !can(action)) return;
    const { id } = chosen.value;
    dialog.value.close();
    emit('pick', action, id);
}
const pickDefault = () => chosen.value
    && pick(chosen.value.type === 'surface' ? 'surface' : can('new') ? 'new' : 'overlay');

defineExpose({ open });
</script>

<template>
    <dialog ref="dialog" class="ng-picker" aria-labelledby="ng-picker-title" @close="context = null">
        <template v-if="context">
            <h2 id="ng-picker-title">{{ TEXT.openImage }}</h2>
            <ViewerSubjects v-if="context.dataset && current.sub" :root="context.dataset.root" :current="current"
                            :select="show" :keys="false" />
            <p v-else class="ng-secondary">Subject and session are shown only for BIDS datasets.</p>
            <input v-model="query" type="search" aria-label="Search images"
                   placeholder="Search: T1w, run 2, synthseg…">
            <div class="ng-picker-list" @keydown.enter="enter">
                <component :is="g.key === 'more' ? 'details' : 'div'" v-for="g in groups" :key="g.key"
                           :open="g.key === 'more' && query ? true : undefined">
                    <summary v-if="g.key === 'more'">{{ TEXT.otherFiles }} ({{ g.rows.length }})</summary>
                    <fieldset :aria-label="g.key === 'more' ? TEXT.otherFiles : undefined">
                        <legend v-if="g.key !== 'more'">{{ heading(g) }}</legend>
                        <label v-for="r in g.rows" :key="r.id" class="ng-picker-row">
                            <input v-model="picked" type="radio" name="ng-image" :value="r.id" @dblclick="pickDefault">
                            <span>
                                <span class="ng-picker-name">
                                    <strong>{{ r.title }}</strong>
                                    <span v-if="r.datatype" class="ng-tag">{{ r.datatype }}</span>
                                    <span v-for="[key, val] in r.entities" :key="key" class="ng-tag">{{ key }} {{ val }}</span>
                                </span>
                                <span class="ng-picker-file ng-id">{{ r.name }}</span>
                            </span>
                            <span class="ng-picker-facts">
                                <span class="ng-type" :data-type="r.type">{{ TEXT.types[r.type] }}</span>
                                <span>{{ details[r.id]?.matrix }}</span>
                                <span>{{ details[r.id]?.size }}</span>
                            </span>
                        </label>
                    </fieldset>
                </component>
            </div>
            <p class="ng-secondary" role="status">{{ count }}</p>
            <p v-if="context.newBlocked" class="ng-secondary">{{ TEXT.sideBySide }}: {{ context.newBlocked }}</p>
            <p v-if="context.overlayBlocked" class="ng-secondary">{{ TEXT.addOnTop }}: {{ context.overlayBlocked }}</p>
            <div class="ng-picker-actions">
                <v-btn variant="text" @click="dialog.close()">Cancel</v-btn>
                <v-btn v-if="chosen?.type === 'surface'" color="primary" @click="pick('surface')">
                    Show surface</v-btn>
                <template v-else>
                    <v-btn variant="outlined" :disabled="!can('replace')" @click="pick('replace')">
                        {{ TEXT.replace }}</v-btn>
                    <v-btn variant="outlined" :disabled="!can('overlay')" :title="context.overlayName ?? undefined"
                           :aria-label="context.overlayName ?? undefined"
                           @click="pick('overlay')">{{ TEXT.addOnTop }}</v-btn>
                    <v-btn color="primary" :disabled="!can('new')" @click="pick('new')">{{ TEXT.sideBySide }}</v-btn>
                </template>
            </div>
        </template>
    </dialog>
</template>
