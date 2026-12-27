<script setup>
/**
 * Pagina di un item: file, download, "Open in viewer"; per le immagini nome BIDS, header NIfTI e sidecar (solo i
 * campi ammessi di session.js); il link alla sessione e al dataset.
 */
import { mdiDownload } from '@mdi/js';
import { onMounted, ref, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { itemContext } from '../../../nifti_viewer/girder_nifti_viewer/web_client/models/layerSources.js';
import {
    bidsEntities, findDataset, relPath,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';
import { errorText } from '../api/errors.js';
import { getApiRoot, restRequest } from '../api/rest.js';
import { loadImage } from '../api/session.js';
import ManageActions from '../components/ManageActions.vue';
import { size } from '../format.js';
import { imageMetadata, isImage } from '../session.js';
import { isVolume, viewerLink } from '../viewer.js';

const { id } = useRoute().params;
const item = shallowRef(null);
const files = shallowRef([]);
const image = shallowRef(null);
const where = shallowRef(null); // {path, folder, derived, dataset, unit?, label?}
const error = ref('');
const note = ref('');

const get = (url, data) => restRequest({ url, data, error: null });
const childFolders = (parent, name) => get('folder', { parentType: parent.type || 'folder', parentId: parent._id, name });

/** Cartella, dataset e sessione (o soggetto) dell'item, se sta in un dataset BIDS. */
async function place({ item: doc, chain, isDerivative }) {
    const dataset = await findDataset(chain, childFolders);
    const { sub, ses } = bidsEntities([doc.name, ...chain.map((c) => c.name)]);
    const out = { path: relPath(chain, dataset), folder: chain[0], derived: isDerivative, dataset: dataset.root };
    if (dataset.root && sub) {
        let [unit] = await childFolders(dataset.root, sub);
        if (unit && ses) [unit] = await childFolders(unit, ses);
        if (unit) Object.assign(out, { unit, label: [sub, ses].filter(Boolean).join(' ') });
    }
    return { out, dataset };
}

async function load() {
    let context;
    try {
        context = await itemContext(encodeURIComponent(id));
        files.value = await get(`item/${context.item._id}/files`, { limit: 0 });
    } catch (e) {
        error.value = errorText(e);
        return;
    }
    item.value = context.item;
    try {
        const { out, dataset } = await place(context);
        where.value = out;
        if (isImage(context.item.name)) {
            const end = context.chain.findIndex((c) => c._id === dataset.root?._id);
            image.value = await loadImage(context.item, context.chain.slice(0, end < 0 ? 1 : end + 1));
            if (image.value?.content.unread.length) note.value = `Could not read ${image.value.content.unread.join(', ')}.`;
        }
    } catch (e) {
        note.value = `Could not read all the details of this item. ${errorText(e)}`;
    }
}
const router = useRouter();
const leave = () => router.replace(`/folder/${item.value.folderId}`);
const renamed = (name) => {
    item.value = { ...item.value, name };
};
// l'accesso di un item e' quello della sua cartella
const level = shallowRef(0);
const parsing = ref('');
async function parseNifti() {
    parsing.value = 'Reading the NIfTI header…';
    try {
        await restRequest({ url: `item/${item.value._id}/parseNifti`, method: 'POST', error: null });
        parsing.value = '';
        await load();
    } catch (e) {
        parsing.value = errorText(e);
    }
}
onMounted(async () => {
    await load();
    if (item.value) {
        get(`folder/${item.value.folderId}`).then((f) => {
            level.value = f._accessLevel ?? 0;
        }, () => {});
    }
});
</script>

<template>
    <template v-if="error">
        <h1>This item did not open</h1>
        <v-alert type="error" class="mb-3" role="alert">{{ error }}</v-alert>
        <p>Ask the owner for access, or go back to <router-link to="/datasets">Datasets</router-link>.</p>
    </template>
    <p v-else-if="!item" role="status">Loading…</p>
    <template v-else>
        <header class="ng-line mb-3">
            <h1 class="ng-id ng-item-name">{{ item.name }}</h1>
            <div class="ng-actions">
                <v-btn v-if="isVolume(item.name)" color="primary" size="small" :to="viewerLink(item._id)">
                    Open in viewer</v-btn>
                <v-btn size="small" variant="outlined" :href="`${getApiRoot()}/item/${item._id}/download`" download
                       :prepend-icon="mdiDownload">Download ({{ size(item.size ?? 0) }})</v-btn>
                <v-btn v-if="level >= 1 && isImage(item.name)" size="small" variant="text" @click="parseNifti">
                    Read NIfTI header again</v-btn>
                <ManageActions type="item" :doc="item" :level="level" @renamed="renamed" @deleted="leave" />
            </div>
        </header>
        <p v-if="where?.folder" class="mb-3">
            In <router-link :to="`/folder/${where.folder._id}`">{{ where.path || where.folder.name }}</router-link>
            <template v-if="where.dataset">
                · <router-link :to="`/folder/${where.dataset._id}`">Dataset {{ where.dataset.name }}</router-link>
            </template>
            <template v-if="where.unit">
                · <router-link :to="`/folder/${where.dataset._id}?unit=${where.unit._id}`">{{
                    where.label.includes(' ') ? 'Session' : 'Subject' }} {{ where.label }}</router-link>
            </template>
            <span v-if="where.derived" class="ng-secondary"> · derived file</span>
        </p>
        <p v-if="parsing" role="status" class="mb-2">{{ parsing }}</p>
        <p v-if="note" role="status" class="mb-2">{{ note }}</p>
        <section v-if="image" class="ng-surface pa-4 mb-3" aria-label="Image metadata">
            <template v-for="[title, rows] in imageMetadata(image, image.content.sidecar)" :key="title">
                <h2 class="ng-meta-title">{{ title }}</h2>
                <dl class="ng-meta">
                    <template v-for="[key, value] in rows" :key="key"><dt>{{ key }}</dt><dd>{{ value }}</dd></template>
                </dl>
            </template>
            <p class="ng-secondary">Research data, not for diagnosis.</p>
        </section>
        <section class="ng-surface pa-4" aria-label="Files">
            <h2 class="ng-meta-title">Files</h2>
            <p v-if="!files.length">This item has no file.</p>
            <ul class="ng-item-files">
                <li v-for="f in files" :key="f._id">
                    <a :href="`${getApiRoot()}/file/${f._id}/download`" download class="ng-id">{{ f.name }}</a>
                    <span class="ng-secondary">{{ size(f.size) }}</span>
                </li>
            </ul>
        </section>
    </template>
</template>

<style>
.ng-item-name {
    overflow-wrap: anywhere;
}

.ng-meta-title {
    margin: 8px 0 4px;
    font-size: 14px;
}

.ng-meta {
    display: grid;
    grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
    gap: 2px 16px;
    font-size: 13px;
    overflow-wrap: anywhere;
}

.ng-item-files {
    list-style: none;
    padding: 0;
}

.ng-item-files li {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 8px;
    padding: 2px 0;
}
</style>
