<script setup>
/**
 * Assetstore: elenco, creazione (filesystem) e modifica (filesystem e S3), con conferma: un percorso o un bucket
 * sbagliato rende irraggiungibili i file. La risposta del server contiene il secret S3: non entra nello stato.
 */
import { computed, reactive, ref, shallowRef } from 'vue';

import { assetstoreForm, assetstorePayload, assetstoreRow } from '../admin.js';
import { call, useTask } from '../api/task.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';
import { size } from '../format.js';

const stores = shallowRef(null);
const task = useTask();
const action = useTask();
const load = async () => {
    const found = await call('assetstore', { limit: 0 });
    stores.value = found.map((a) => ({ ...assetstoreRow(a), raw: assetstoreForm(a) }));
};
task.run(load);

const editing = ref(null); // null chiuso, '' nuovo, id in modifica
const form = reactive({});
const row = computed(() => stores.value?.find((s) => s._id === editing.value));
function edit(store) {
    editing.value = store?._id ?? '';
    Object.assign(form, store ? { ...store.raw } : assetstoreForm());
    Object.assign(action, { error: '', done: '' });
}
// GridFS non ha campi modificabili da qui
const editable = (s) => s.type !== 'GridFS';

async function put(id, values, current) {
    // il secret si rilegge solo per rimandarlo com'e' (il PUT di Girder lo riscriverebbe vuoto)
    const stored = values.type === 2 && !values.secret ? (await call(`assetstore/${id}`)).secret ?? '' : '';
    await call(`assetstore/${id}`, assetstorePayload(values, current, stored), 'PUT');
}
function cancel() {
    form.secret = '';
    editing.value = null;
}
const save = () => action.run(async () => {
    try {
        if (editing.value === '') await call('assetstore', assetstorePayload(form), 'POST');
        else await put(editing.value, { ...form }, row.value.current);
    } finally {
        form.secret = ''; // anche se il salvataggio fallisce
    }
    editing.value = null;
    await load();
}, 'Saved.');
const makeCurrent = (s) => action.run(async () => {
    await put(s._id, { ...s.raw }, true);
    await load();
}, `New uploads now go to ${s.name}.`);
</script>

<template>
    <div class="ng-line">
        <h1 class="mb-1">Assetstores</h1>
        <v-btn size="small" color="primary" class="ml-auto" @click="edit()">New assetstore</v-btn>
    </div>
    <p class="ng-secondary mb-3">Where Girder keeps the files. New uploads go to the current one.</p>
    <TaskStatus :task="task" />
    <p v-if="stores && !stores.length" class="ng-bad">No assetstore: uploads do not work.</p>
    <div v-else-if="stores" class="ng-surface mb-3">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Name</th><th scope="col">Type</th><th scope="col">Location</th>
                    <th scope="col">Status</th><th scope="col" class="text-right">Free space</th>
                    <th scope="col"><span class="d-sr-only">Actions</span></th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="a in stores" :key="a._id">
                    <td>{{ a.name }}</td>
                    <td>{{ a.type }}</td>
                    <td class="ng-id">{{ a.where }}</td>
                    <td>{{ a.current ? 'Current' : 'Not current' }}{{ a.readOnly ? ', read only' : '' }}</td>
                    <td class="text-right">
                        {{ a.free === null ? '—' : `${size(a.free)} of ${size(a.total)}` }}
                    </td>
                    <td class="text-right text-no-wrap">
                        <v-btn v-if="editable(a)" size="small" variant="text" :aria-label="`Edit ${a.name}`"
                               @click="edit(a)">Edit</v-btn>
                        <ConfirmButton v-if="!a.current && editable(a)" label="Make current…" confirm="Make current"
                                       :name="`Make ${a.name} current`" :disabled="action.busy"
                                       :question="`Send all new uploads to ${a.name}?`" @confirmed="makeCurrent(a)" />
                    </td>
                </tr>
            </tbody>
        </v-table>
    </div>

    <form v-if="editing !== null" class="ng-surface pa-4 ng-form ng-narrowform" aria-label="Assetstore"
          @submit.prevent>
        <h2 class="ng-h2">{{ editing ? `Edit ${row?.name}` : 'New assetstore' }}</h2>
        <label v-if="!editing" class="ng-field">Type
            <select v-model.number="form.type">
                <option :value="0">Filesystem</option>
                <option :value="2">S3</option>
            </select>
        </label>
        <label class="ng-field">Name <input v-model="form.name" class="ng-input" required></label>
        <template v-if="form.type === 0">
            <label class="ng-field">Root folder on the Girder server
                <input v-model="form.root" class="ng-input" required>
            </label>
            <label class="ng-field">File permissions (octal, empty: default)
                <input v-model="form.perms" class="ng-input" placeholder="600" pattern="[0-7]{3,4}">
            </label>
        </template>
        <template v-else>
            <label class="ng-field">Bucket <input v-model="form.bucket" class="ng-input" required></label>
            <label class="ng-field">Prefix <input v-model="form.prefix" class="ng-input"></label>
            <label class="ng-field">Access key ID <input v-model="form.accessKeyId" class="ng-input"
                                                         autocomplete="off"></label>
            <label class="ng-field">Secret access key
                <input v-model="form.secret" type="password" class="ng-input" autocomplete="new-password"
                       :placeholder="editing ? 'Leave empty to keep the stored secret' : ''">
            </label>
            <label class="ng-field">Service (empty: AWS) <input v-model="form.service" class="ng-input"></label>
            <label class="ng-field">Region <input v-model="form.region" class="ng-input"></label>
            <label class="ng-check"><input v-model="form.inferCredentials" type="checkbox">
                Take the credentials from the server environment</label>
            <label class="ng-check"><input v-model="form.serverSideEncryption" type="checkbox">
                Server-side encryption</label>
            <label class="ng-check"><input v-model="form.allowS3AcceleratedTransfer" type="checkbox">
                Allow accelerated transfer</label>
            <label class="ng-check"><input v-model="form.readOnly" type="checkbox"> Read only</label>
        </template>
        <div class="ng-buttons">
            <ConfirmButton :label="editing ? 'Save changes…' : 'Create assetstore…'"
                           :confirm="editing ? 'Save changes' : 'Create assetstore'"
                           :disabled="action.busy || !form.name.trim() || !(form.type === 0 ? form.root : form.bucket)"
                           :question="editing ? 'Files stored here become unreachable if the location is wrong. Save?'
                               : 'Girder will write to this location. Create it?'" @confirmed="save" />
            <v-btn size="small" variant="text" @click="cancel">Cancel</v-btn>
        </div>
    </form>
    <TaskStatus :task="action" />
</template>
