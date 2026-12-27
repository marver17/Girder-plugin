<script setup>
/**
 * Scelta di un item da Girder (collezioni e cartelle dell'utente), come il BrowserWidget del core: per aprire
 * un'immagine dal menu "Viewer" e per la tabella delle label (LUT) di una segmentazione. Solo lettura: si vede
 * quello che il server permette.
 */
import { mdiFileOutline, mdiFolderOutline } from '@mdi/js';
import { computed, inject, ref, shallowRef } from 'vue';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';

const props = defineProps({
    title: { type: String, required: true },
    accept: { type: RegExp, required: true },
    hint: { type: String, required: true },
});
const emit = defineEmits(['pick']);
const session = inject('session');

// shortcut: al massimo 500 voci per livello, senza paginazione
const MAX = 500;
const dialog = ref(null);
const path = shallowRef([]); // [{type, _id, name}] dal primo livello a quello aperto
const folders = shallowRef([]);
const items = shallowRef([]);
const query = ref('');
const status = ref('');
let request = 0;

const match = (list) => list.filter((d) => d.name.toLowerCase().includes(query.value.trim().toLowerCase()));
const shownFolders = computed(() => match(folders.value));
const shownItems = computed(() => match(items.value).filter((i) => props.accept.test(i.name)));

const get = (url, data) => restRequest({ url, data: { limit: MAX, ...data }, error: null });

async function show(next) {
    const mine = ++request;
    path.value = next;
    query.value = '';
    folders.value = [];
    items.value = [];
    status.value = 'Loading…';
    const here = next.at(-1);
    try {
        let found;
        if (here) {
            found = await Promise.all([get('folder', { parentType: here.type, parentId: here._id }),
                here.type === 'folder' ? get('item', { folderId: here._id, sort: 'lowerName' }) : []]);
        } else {
            const [collections, own] = await Promise.all([get('collection'),
                get('folder', { parentType: 'user', parentId: session.user._id })]);
            found = [[...collections.map((c) => ({ ...c, type: 'collection' })), ...own], []];
        }
        if (mine !== request) return;
        [folders.value, items.value] = found;
        status.value = '';
    } catch (e) {
        if (mine === request) status.value = errorText(e);
    }
}

const into = (doc) => show([...path.value, { type: doc.type ?? 'folder', _id: doc._id, name: doc.name }]);
function pick(item) {
    dialog.value.close();
    emit('pick', item._id);
}
/** `chain`: cartella di partenza e antenati come li da' itemContext (dal piu' vicino); senza, dall'inizio. */
function open(chain = []) {
    dialog.value.showModal();
    show([...chain].reverse().filter((c) => c.type !== 'user').map((c) => ({ type: c.type, _id: c._id, name: c.name })));
}

defineExpose({ open });
</script>

<template>
    <dialog ref="dialog" class="ng-picker" :aria-label="title">
        <h2>{{ title }}</h2>
        <p class="ng-secondary">{{ hint }}</p>
        <nav class="ng-crumbs" aria-label="Folder path">
            <button type="button" class="ng-chip" @click="show([])">All</button>
            <button v-for="(p, i) in path" :key="p._id" type="button" class="ng-chip"
                    @click="show(path.slice(0, i + 1))">{{ p.name }}</button>
        </nav>
        <input v-model="query" type="search" aria-label="Filter by name" placeholder="Filter by name">
        <ul class="ng-picker-list ng-browse">
            <li v-for="f in shownFolders" :key="f._id">
                <button type="button" @click="into(f)">
                    <v-icon :icon="mdiFolderOutline" size="18" /><span>{{ f.name }}</span></button>
            </li>
            <li v-for="i in shownItems" :key="i._id">
                <button type="button" class="ng-id" @click="pick(i)">
                    <v-icon :icon="mdiFileOutline" size="18" /><span>{{ i.name }}</span></button>
            </li>
        </ul>
        <p class="ng-secondary" role="status">
            {{ status || (shownFolders.length + shownItems.length ? '' : 'Nothing to open here.') }}</p>
        <div class="ng-picker-actions"><v-btn variant="text" @click="dialog.close()">Cancel</v-btn></div>
    </dialog>
</template>

<style>
.ng-crumbs {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-bottom: 8px;
}

.ng-browse {
    padding: 0;
    list-style: none;
}

.ng-browse button {
    display: flex;
    gap: 8px;
    align-items: center;
    width: 100%;
    padding: 4px 6px;
    text-align: left;
    overflow-wrap: anywhere;
}

.ng-browse button:hover {
    background: rgba(127, 127, 127, 0.15);
}
</style>
