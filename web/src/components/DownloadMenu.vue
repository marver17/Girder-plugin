<script setup>
/** Scarica il dataset: solo i dati (tutto tranne derivatives/) o tutto. */
import { ref } from 'vue';

import { folderZip, resourceZip } from '../api/download.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import DownloadLink from './DownloadLink.vue';

const props = defineProps({
    folderId: { type: String, required: true },
    size: { type: Number, default: null }, // dei soli dati, dalla matrice
});
const raw = ref(null); // { href } | { error }
async function open(shown) {
    if (!shown || raw.value?.href) return;
    raw.value = null;
    const get = (url, data) => restRequest({ url, data: { ...data, limit: 0 }, error: null });
    try {
        const [folders, items] = await Promise.all([
            get('folder', { parentType: 'folder', parentId: props.folderId }),
            get('item', { folderId: props.folderId })]);
        raw.value = { href: resourceZip({
            folder: folders.filter((f) => f.name !== 'derivatives').map((f) => f._id),
            item: items.map((i) => i._id) }) };
    } catch (e) {
        raw.value = { error: errorText(e) };
    }
}
</script>

<template>
    <v-menu :close-on-content-click="false" @update:model-value="open">
        <template #activator="{ props: menu }">
            <v-btn v-bind="menu" size="small" variant="outlined" color="primary">Download</v-btn>
        </template>
        <div class="ng-surface ng-cite">
            <p v-if="!raw" role="status">Listing the dataset…</p>
            <v-alert v-else-if="raw.error" type="error" role="alert">{{ raw.error }}</v-alert>
            <p v-else><DownloadLink :href="raw.href" :size="size" label="Without derivatives" /></p>
            <p><DownloadLink :href="folderZip(folderId)" :size="size" at-least label="With derivatives" /></p>
            <p class="ng-secondary">A zip file. Derivatives can make it much larger.</p>
        </div>
    </v-menu>
</template>
