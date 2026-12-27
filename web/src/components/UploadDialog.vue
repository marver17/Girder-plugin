<script setup>
import { computed, inject, ref, shallowRef, watch } from 'vue';

import {
    collectEntries, datasetName, preview,
} from '../../../bids_import/girder_bids_import/web_client/views/upload.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { day, plural, size } from '../format.js';
import { DATASET_NAME, findStaging } from '../upload.js';
import { start, store } from '../uploadStore.js';

// `derivativesOf`: il dataset in cui si carica un derivato; senza, si sceglie la destinazione
const props = defineProps({ derivativesOf: { type: String, default: null } });
const session = inject('session');

const dialog = ref(null);
const shown = ref(false); // chiusa, non lascia campi nella pagina
const picked = shallowRef(null); // { entries, skipped, summary }
const name = ref('');
const destinations = ref([]);
const destination = ref('');
const staging = shallowRef(null);
const resume = ref(true);
const looking = ref(false);
const error = ref('');

const busy = computed(() => !!store.job);
const nameOk = computed(() => DATASET_NAME.test(name.value));
const canStart = computed(() => picked.value?.entries.length && nameOk.value && !looking.value && !busy.value
    && (props.derivativesOf || destination.value));
const target = () => {
    const [type, id] = props.derivativesOf ? ['folder', null] : destination.value.split(':');
    return { destinationType: type, destinationId: id };
};

async function open() {
    error.value = '';
    picked.value = null;
    shown.value = true;
    dialog.value.showModal();
    if (props.derivativesOf) return;
    const get = (url, data) => restRequest({ url, data, error: null });
    try {
        const [collections, folders] = await Promise.all([
            get('collection', { limit: 0, sort: 'name' }),
            get('folder', { parentType: 'user', parentId: session.user._id, limit: 0 })]);
        // solo dove si puo' scrivere, e non dentro un altro dataset
        destinations.value = [
            ...collections.filter((c) => c._accessLevel >= 1)
                .map((c) => ({ value: `collection:${c._id}`, label: `Collection: ${c.name}` })),
            ...folders.filter((f) => f._accessLevel >= 1 && !f.bids && f.name !== 'BIDS staging')
                .map((f) => ({ value: `folder:${f._id}`, label: `My folder: ${f.name}` })),
        ];
    } catch (e) {
        error.value = errorText(e);
    }
}
defineExpose({ open });

function choose(event) {
    const { top, entries, skipped } = collectEntries(Array.from(event.target.files || []));
    event.target.value = '';
    picked.value = { entries, skipped, summary: preview(entries) };
    name.value = datasetName(top);
}

// uno staging non pubblicato dello stesso dataset da continuare
let asked = 0;
watch([name, destination, picked], async () => {
    const turn = ++asked;
    staging.value = null;
    resume.value = true;
    looking.value = true; // gia' prima dell'attesa: niente Upload finche' non si sa se c'e' da riprendere
    const id = props.derivativesOf ? await derivativesFolder() : target().destinationId;
    if (turn !== asked) return;
    if (!picked.value || !nameOk.value || !id) {
        looking.value = false;
        return;
    }
    const found = await findStaging(session.user._id, name.value, id).catch(() => null);
    if (turn !== asked) return;
    staging.value = found;
    looking.value = false;
});

async function derivativesFolder() {
    const list = await restRequest({ url: 'folder', error: null,
        data: { parentType: 'folder', parentId: props.derivativesOf, name: 'derivatives' } }).catch(() => []);
    return list[0]?._id ?? null;
}

function submit() {
    const again = resume.value ? staging.value : null;
    start({ entries: picked.value.entries, name: name.value, ...target(), derivativesOf: props.derivativesOf,
        staging: again, destinationId: again?.bidsImport.destinationId ?? target().destinationId });
    dialog.value.close();
}
</script>

<template>
    <dialog ref="dialog" class="ng-upload-dialog" aria-labelledby="ng-upload-title" @close="shown = false">
        <template v-if="shown">
        <h2 id="ng-upload-title">{{ derivativesOf ? 'Upload a derivative dataset' : 'Upload a BIDS dataset' }}</h2>
        <p v-if="busy" class="ng-note">An upload is already open. Finish or close it first.</p>
        <label v-if="!derivativesOf" class="ng-field">
            Destination
            <select v-model="destination">
                <option value="" disabled>Choose where the dataset goes</option>
                <option v-for="d in destinations" :key="d.value" :value="d.value">{{ d.label }}</option>
            </select>
        </label>
        <label class="ng-field">
            Dataset folder (the one that contains dataset_description.json)
            <input type="file" webkitdirectory multiple @change="choose">
        </label>
        <template v-if="picked && !picked.entries.length"><p class="ng-note">The folder is empty.</p></template>
        <template v-else-if="picked">
            <p>
                {{ plural(picked.summary.subjects.length, 'subject') }}, {{ plural(picked.summary.sessions, 'session') }},
                {{ plural(picked.summary.files, 'file') }}, {{ size(picked.summary.size) }}<template
                    v-if="picked.summary.datatypes.length"> ({{ picked.summary.datatypes.join(', ') }})</template>.
                <template v-if="picked.skipped">{{ plural(picked.skipped, 'system or hidden file') }} left out.</template>
            </p>
            <p v-if="!picked.summary.hasDescription" class="ng-note">
                No dataset_description.json at the top of the folder: is this the dataset root?
            </p>
            <p v-if="!picked.summary.subjects.length" class="ng-note">No sub-* folders found.</p>
            <label class="ng-field">
                Dataset name at the destination
                <input v-model="name" type="text" maxlength="100" :aria-invalid="!nameOk">
                <span :class="{ 'ng-note': !nameOk }">Letters, digits, ".", "_" or "-".</span>
            </label>
            <div v-if="staging" class="ng-field">
                <label class="ng-check">
                    <input v-model="resume" type="checkbox">
                    Continue the unfinished upload started on {{ day(staging.bidsImport.created) }}
                </label>
                <span class="ng-secondary">
                    Files already uploaded are skipped: same path, same size, and saved after your file was last
                    changed (sidecars, .tsv, .bval and .bvec are always sent again). A changed file replaces the old copy. Files you removed from your folder are
                    listed before you finish, so you can remove them from the upload.
                </span>
            </div>
        </template>
        <v-alert v-if="error" type="error" class="mb-2" role="alert">{{ error }}</v-alert>
        <p class="ng-secondary">Files stay private until you finish the upload.</p>
        <div class="ng-buttons">
            <v-btn color="primary" :disabled="!canStart" @click="submit">Upload</v-btn>
            <v-btn variant="text" @click="dialog.close()">Cancel</v-btn>
        </div>
        </template>
    </dialog>
</template>
