<script setup>
/** File di una cartella, con le sottocartelle che si leggono solo quando si aprono. */
import { mdiDownload } from '@mdi/js';
import { onMounted, reactive, ref, shallowRef } from 'vue';

import { errorText } from '../api/errors.js';
import { getApiRoot, restRequest } from '../api/rest.js';
import { size } from '../format.js';

const props = defineProps({ folderId: { type: String, required: true } });

// shortcut: al massimo 500 cartelle e 500 file per cartella; paginare se serve
const MAX = 500;
const list = shallowRef(null); // { folders, items }
const error = ref('');
const open = reactive(new Set());

async function load() {
    error.value = '';
    const get = (url, data) => restRequest({ url, data: { ...data, limit: MAX + 1 }, error: null });
    try {
        const [folders, items] = await Promise.all([
            get('folder', { parentType: 'folder', parentId: props.folderId }),
            get('item', { folderId: props.folderId })]);
        list.value = { folders, items };
    } catch (e) {
        error.value = errorText(e);
    }
}
onMounted(load);
</script>

<template>
    <template v-if="error">
        <v-alert type="error" class="mb-2" role="alert">{{ error }}</v-alert>
        <v-btn size="small" @click="load">Try again</v-btn>
    </template>
    <p v-else-if="!list" role="status">Loading files…</p>
    <p v-else-if="!list.folders.length && !list.items.length" class="ng-secondary">Empty folder.</p>
    <ul v-else class="ng-sidecars">
        <li v-for="f in list.folders.slice(0, MAX)" :key="f._id">
            <details @toggle="$event.target.open && open.add(f._id)">
                <summary class="ng-id">{{ f.name }}/</summary>
                <FolderFiles v-if="open.has(f._id)" :folder-id="f._id" />
            </details>
        </li>
        <li v-for="i in list.items.slice(0, MAX)" :key="i._id">
            <router-link class="ng-id" :to="`/item/${i._id}`">{{ i.name }}</router-link>
            <span class="ng-secondary">{{ size(i.size) }}</span>
            <a :href="`${getApiRoot()}/item/${i._id}/download`" download :aria-label="`Download ${i.name}`">
                <v-icon :icon="mdiDownload" size="16" /></a>
        </li>
        <li v-if="list.folders.length > MAX || list.items.length > MAX">Only the first {{ MAX }} are listed.</li>
    </ul>
</template>
