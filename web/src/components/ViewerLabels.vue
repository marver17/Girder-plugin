<script setup>
/**
 * Label presenti in uno strato a etichette: colore, nome e numero, ricerca, mostra/nascondi, "solo questa" (porta il
 * mirino sulla label), tutte/nessuna, esportazione TSV. La label sotto il mirino (`current`) e' evidenziata.
 */
import { computed, nextTick, ref, watch } from 'vue';

import {
    displayRgb, legendTsv, matchesQuery,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/labels.js';
import { bulk, isolate, toggle } from '../labelList.js';
import { TEXT } from '../viewerText.js';

const props = defineProps({
    rows: { type: Array, required: true }, // da legendEntries
    hidden: { type: Set, required: true },
    isolated: { type: Object, default: null },
    current: { type: Number, default: null },
    fileName: { type: String, required: true },
});
// change({hidden, isolated}), goTo(label)
const emit = defineEmits(['change', 'goTo']);

const query = ref('');
const list = ref(null);
const matches = computed(() => props.rows.filter((r) => matchesQuery(r, query.value)));
const shown = computed(() => props.rows.filter((r) => r.unknown || !props.hidden.has(r.index)).length);
const currentRow = computed(() => props.rows.find((r) => r.index === props.current));
const nameOf = (r) => r.name ?? `Label ${r.index}`;
const colour = (r) => `rgb(${displayRgb(r, r.index).join(', ')})`;
const send = (hidden, isolated = null) => emit('change', { hidden, isolated });

function only(label) {
    const next = isolate(props.rows, props.hidden, props.isolated, label);
    send(next.hidden, next.isolated);
    if (next.isolated) emit('goTo', label);
}
function showAll() {
    query.value = '';
    send(new Set());
}

/** La label cliccata sull'immagine si porta in vista scorrendo solo l'elenco, non la pagina. */
watch(() => props.current, async () => {
    await nextTick();
    const row = list.value?.querySelector('[aria-current="true"]');
    if (row) list.value.scrollTop = row.offsetTop - list.value.clientHeight / 2;
}, { immediate: true });

function exportTsv() {
    const text = legendTsv(props.rows.map((r) => (
        { index: r.index, name: nameOf(r), voxels: r.voxels, volume_mm3: r.mm3.toFixed(3) })));
    const url = URL.createObjectURL(new Blob([text], { type: 'text/tab-separated-values' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = props.fileName;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}
</script>

<template>
    <div class="ng-labels">
        <p class="ng-labels-current">
            <template v-if="currentRow">
                At crosshair: <span class="ng-swatch" :style="{ background: colour(currentRow) }" />
                <strong>{{ nameOf(currentRow) }}</strong> ({{ currentRow.index }})
            </template>
            <span v-else class="ng-secondary">Click the image to find a label in the list.</span>
        </p>
        <input v-model="query" type="search" :aria-label="TEXT.searchLabels" :placeholder="TEXT.searchLabels">
        <div class="ng-labels-bulk">
            <button type="button" class="ng-chip" @click="showAll">{{ TEXT.all }}</button>
            <button type="button" class="ng-chip" @click="send(bulk(rows, hidden, '', 'hide'))">{{ TEXT.none }}</button>
            <button type="button" class="ng-chip" :disabled="!query || !matches.length"
                    @click="send(bulk(rows, hidden, query, 'only'))">{{ TEXT.onlyMatches }}</button>
            <button type="button" class="ng-chip" @click="exportTsv">{{ TEXT.exportTsv }}</button>
        </div>
        <p class="ng-secondary" role="status">{{ shown }} of {{ rows.length }} shown<template v-if="query">,
            {{ matches.length }} match</template></p>
        <ul ref="list" class="ng-labels-list">
            <li v-for="r in matches" :key="r.index" :aria-current="r.index === current ? 'true' : undefined">
                <label>
                    <input type="checkbox" :checked="r.unknown || !hidden.has(r.index)" :disabled="r.unknown"
                           @change="send(toggle(hidden, r.index))">
                    <span class="ng-swatch" :style="{ background: colour(r) }" />
                    <span class="ng-labels-name">{{ nameOf(r) }}</span>
                    <span class="ng-secondary" :title="`${r.voxels} voxels, ${Math.round(r.mm3)} mm³`">{{ r.index }}</span>
                </label>
                <button type="button" class="ng-chip" :aria-pressed="isolated?.label === r.index"
                        :aria-label="`${TEXT.only} ${nameOf(r)}`" :disabled="r.unknown"
                        @click="only(r.index)">{{ TEXT.only }}</button>
            </li>
        </ul>
        <p v-if="rows.length && !matches.length" class="ng-secondary">No label matches.</p>
    </div>
</template>
