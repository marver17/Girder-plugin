<script setup>
/** Chi puo' leggere, scrivere e amministrare una cartella o una collezione. A decidere e' sempre il server. */
import { inject, reactive, ref } from 'vue';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';

const props = defineProps({
    type: { type: String, required: true }, // folder | collection
    doc: { type: Object, required: true },
});
const emit = defineEmits(['saved']);
const session = inject('session');
const LEVELS = ['Read', 'Write', 'Admin'];
const get = (url, data) => restRequest({ url, data, error: null });

const dialog = ref(null);
const shown = ref(false);
const form = reactive({ users: [], groups: [], public: false, recurse: false, loaded: false, error: '', saving: false });
const search = reactive({ kind: 'user', text: '', found: null });
// com'era al momento dell'apertura, riletto dal server: `doc` di chi chiama puo' essere vecchio
let before = { public: false, ids: new Set() };
const ids = () => [...form.users, ...form.groups].map((x) => x.id);
const hidden = () => before.public && !form.public;
const added = () => ids().some((id) => !before.ids.has(id));
// rendere privata la sola cartella lascerebbe pubblico il contenuto
function publicChanged() {
    if (before.public) form.recurse = !form.public;
}

async function open() {
    Object.assign(form, { loaded: false, error: '', recurse: false });
    Object.assign(search, { text: '', found: null });
    shown.value = true;
    dialog.value.showModal();
    try {
        const url = `${props.type}/${props.doc._id}`;
        const [doc, access] = await Promise.all([get(url), get(`${url}/access`)]);
        Object.assign(form, { users: access.users, groups: access.groups, public: !!doc.public });
        before = { public: form.public, ids: new Set(ids()) };
        form.loaded = true;
    } catch (e) {
        form.error = errorText(e);
    }
}

async function find() {
    if (!search.text.trim()) return;
    form.error = '';
    try {
        const list = await get(search.kind, { text: search.text, limit: 10 });
        const taken = new Set(form[`${search.kind}s`].map((x) => x.id));
        search.found = list.filter((x) => !taken.has(x._id));
    } catch (e) {
        form.error = errorText(e);
    }
}
function add(found) {
    const name = search.kind === 'user' ? [found.firstName, found.lastName].filter(Boolean).join(' ') : found.name;
    form[`${search.kind}s`].push({ id: found._id, login: found.login, name, level: 0, flags: [] });
    search.found = null;
    search.text = '';
}

const losesAdmin = () => !session.user.admin
    && !form.users.some((u) => u.id === session.user._id && u.level === 2)
    && !form.groups.some((g) => g.level === 2 && session.user.groups?.includes(g.id));

async function save() {
    form.saving = true;
    form.error = '';
    try {
        await restRequest({ url: `${props.type}/${props.doc._id}/access`, method: 'PUT', error: null, data: {
            access: JSON.stringify({ users: form.users, groups: form.groups }),
            public: form.public, recurse: form.recurse } });
        emit('saved', form.public);
        dialog.value.close();
    } catch (e) {
        form.error = errorText(e);
    } finally {
        form.saving = false;
    }
}
</script>

<template>
    <v-btn size="small" variant="outlined" color="primary" aria-haspopup="dialog" @click="open">Access</v-btn>
    <dialog ref="dialog" class="ng-issues" :aria-label="`Access to ${doc.name}`" @close="shown = false">
        <template v-if="shown">
            <h2>Access to {{ doc.name }}</h2>
            <p v-if="!form.loaded && !form.error" role="status">Loading…</p>
            <template v-if="form.loaded">
                <label class="ng-check">
                    <input v-model="form.public" type="checkbox" @change="publicChanged"> Public: anyone can read it, without signing in
                </label>
                <template v-for="kind in ['users', 'groups']" :key="kind">
                    <h3>{{ kind === 'users' ? 'Users' : 'Groups' }}</h3>
                    <p v-if="!form[kind].length" class="ng-secondary">None.</p>
                    <div v-for="(row, i) in form[kind]" :key="row.id" class="ng-row">
                        <span>{{ row.name || row.login }} <span class="ng-secondary">{{ row.login }}</span></span>
                        <span class="ng-buttons">
                            <select v-model.number="row.level" :aria-label="`Level of ${row.login || row.name}`">
                                <option v-for="(text, value) in LEVELS" :key="value" :value="value">{{ text }}</option>
                            </select>
                            <v-btn size="small" variant="text" :aria-label="`Remove ${row.login || row.name}`"
                                   @click="form[kind].splice(i, 1)">Remove</v-btn>
                        </span>
                    </div>
                </template>
                <form class="ng-buttons mt-3" @submit.prevent="find">
                    <select v-model="search.kind" aria-label="Add a user or a group" @change="search.found = null">
                        <option value="user">User</option>
                        <option value="group">Group</option>
                    </select>
                    <input v-model="search.text" class="ng-input" aria-label="Name to search" placeholder="Name">
                    <v-btn size="small" type="submit">Search</v-btn>
                </form>
                <ul v-if="search.found" class="ng-warnings">
                    <li v-if="!search.found.length">No one else found.</li>
                    <li v-for="f in search.found" :key="f._id">
                        <button type="button" class="ng-link" @click="add(f)">
                            Add {{ f.login ?? f.name }}
                        </button>
                    </li>
                </ul>
                <label class="ng-check">
                    <input v-model="form.recurse" type="checkbox">
                    Apply to all subfolders too (replaces their access)
                </label>
                <v-alert v-if="hidden() && !form.recurse" type="warning" class="my-2" role="alert">
                    Subfolders stay public: anyone can still open what is inside.
                </v-alert>
                <p v-else-if="added() && !form.recurse" class="ng-secondary">They will not see inside: the subfolders
                    keep their own access.</p>
                <v-alert v-if="losesAdmin()" type="warning" class="my-2" role="alert">
                    After saving you will no longer be able to change access here.
                </v-alert>
            </template>
            <v-alert v-if="form.error" type="error" class="my-2" role="alert">{{ form.error }}</v-alert>
            <div class="ng-buttons mt-3">
                <v-btn size="small" color="primary" :disabled="!form.loaded || form.saving" @click="save">
                    Save access
                </v-btn>
                <v-btn size="small" variant="text" @click="dialog.close()">Cancel</v-btn>
            </div>
        </template>
    </dialog>
</template>
