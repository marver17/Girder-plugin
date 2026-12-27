<script setup>
/** Cartella (non BIDS) o collezione: contenuto, upload di file, download e permessi. */
import { mdiDownload, mdiEarth, mdiFolderOutline, mdiLockOutline } from '@mdi/js';
import { computed, onMounted, ref, shallowRef } from 'vue';
import { useRouter } from 'vue-router';

import { folderZip, resourceZip } from '../api/download.js';
import { errorText } from '../api/errors.js';
import { createFolder } from '../api/manage.js';
import { getApiRoot, restRequest } from '../api/rest.js';
import { size } from '../format.js';
import AccessDialog from './AccessDialog.vue';
import DownloadLink from './DownloadLink.vue';
import FileUpload from './FileUpload.vue';
import ManageActions from './ManageActions.vue';

const props = defineProps({
    type: { type: String, required: true }, // folder | collection | user (cartelle personali: niente download)
    doc: { type: Object, required: true },
});

// shortcut: al massimo 500 cartelle e 500 file; paginare se serve
const MAX = 500;
const list = shallowRef(null);
const error = ref('');
const isPublic = ref(!!props.doc.public);
async function load() {
    error.value = '';
    const get = (url, data) => restRequest({ url, data: { ...data, limit: MAX + 1 }, error: null });
    try {
        const [folders, items] = await Promise.all([
            get('folder', { parentType: props.type, parentId: props.doc._id }),
            props.type === 'folder' ? get('item', { folderId: props.doc._id }) : []]);
        list.value = { folders, items };
    } catch (e) {
        error.value = errorText(e);
    }
}
// Girder non da' la dimensione di un albero: e' esatta solo senza sottocartelle. Quella di una collezione e' totale
const total = computed(() => {
    if (props.type === 'collection') return { size: props.doc.size ?? null, atLeast: props.doc.size == null };
    const items = list.value?.items ?? [];
    const sum = items.reduce((n, i) => n + i.size, 0);
    const exact = !!list.value && !list.value.folders.length && items.length <= MAX;
    return { size: sum || (exact ? 0 : null), atLeast: !exact };
});
const router = useRouter();
const title = ref(props.doc.name);
const level = computed(() => props.doc._accessLevel ?? 0);
// cancellata la cartella aperta si torna a quella che la conteneva
const leave = () => router.replace(props.type === 'collection' ? '/collections'
    : `/${props.doc.parentCollection}/${props.doc.parentId}`);

const draft = ref(null); // nome della cartella nuova, null = modulo chiuso
const createError = ref('');
async function create() {
    createError.value = '';
    try {
        await createFolder(props.type, props.doc._id, draft.value.trim());
        draft.value = null;
        await load();
    } catch (e) {
        createError.value = errorText(e);
    }
}
onMounted(load);
</script>

<template>
    <header class="ng-line mb-3">
        <h1>{{ title }}</h1>
        <span class="ng-badge">
            <v-icon :icon="isPublic ? mdiEarth : mdiLockOutline" size="14" />{{ isPublic ? 'Public' : 'Private' }}
        </span>
        <div class="ng-actions">
            <DownloadLink v-if="type !== 'user'" :href="type === 'folder' ? folderZip(doc._id) : resourceZip({ collection: [doc._id] })"
                          v-bind="total" label="Download all" />
            <AccessDialog v-if="doc._accessLevel >= 2" :type="type" :doc="doc" @saved="isPublic = $event" />
            <ManageActions v-if="type !== 'user'" :type="type" :doc="{ ...doc, name: title }" :level="level"
                           @renamed="title = $event" @deleted="leave" />
            <v-btn v-if="level >= 1 && draft === null" size="small" variant="outlined" @click="draft = ''">
                New folder</v-btn>
        </div>
    </header>
    <form v-if="draft !== null" class="ng-surface pa-3 mb-3 ng-buttons" @submit.prevent="create">
        <label class="ng-select">Folder name <input v-model="draft" class="ng-input" required autofocus></label>
        <v-btn size="small" color="primary" type="submit" :disabled="!draft.trim()">Create folder</v-btn>
        <v-btn size="small" variant="text" @click="draft = null">Cancel</v-btn>
        <v-alert v-if="createError" type="error" role="alert">{{ createError }}</v-alert>
    </form>
    <FileUpload v-if="type === 'folder' && doc._accessLevel >= 1" :folder-id="doc._id" @uploaded="load" />
    <template v-if="error">
        <v-alert type="error" class="mb-2" role="alert">{{ error }}</v-alert>
        <v-btn size="small" @click="load">Try again</v-btn>
    </template>
    <p v-else-if="!list" role="status">Loading…</p>
    <p v-else-if="!list.folders.length && !list.items.length" class="ng-surface pa-4">Empty {{ type }}.</p>
    <div v-else class="ng-surface">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Name</th>
                    <th scope="col" class="text-right">Size</th>
                    <th scope="col"><span class="d-sr-only">Actions</span></th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="f in list.folders.slice(0, MAX)" :key="f._id">
                    <td>
                        <router-link class="ng-name" :to="`/folder/${f._id}`">
                            <v-icon :icon="mdiFolderOutline" size="18" /><span>{{ f.name }}</span>
                        </router-link>
                    </td>
                    <td />
                    <td class="text-right text-no-wrap">
                        <a :href="folderZip(f._id)" download :aria-label="`Download ${f.name}`">
                            <v-icon :icon="mdiDownload" size="16" /></a>
                        <ManageActions type="folder" :doc="f" :level="f._accessLevel ?? 0" icons @renamed="load"
                                       @deleted="load" />
                    </td>
                </tr>
                <tr v-for="i in list.items.slice(0, MAX)" :key="i._id">
                    <td class="ng-id"><router-link :to="`/item/${i._id}`">{{ i.name }}</router-link></td>
                    <td class="text-right text-no-wrap">{{ size(i.size) }}</td>
                    <td class="text-right text-no-wrap">
                        <a :href="`${getApiRoot()}/item/${i._id}/download`" download :aria-label="`Download ${i.name}`">
                            <v-icon :icon="mdiDownload" size="16" /></a>
                        <ManageActions type="item" :doc="i" :level="level" icons @renamed="load" @deleted="load" />
                    </td>
                </tr>
            </tbody>
        </v-table>
        <p v-if="list.folders.length > MAX || list.items.length > MAX" class="pa-3">
            Only the first {{ MAX }} are listed.
        </p>
    </div>
</template>
