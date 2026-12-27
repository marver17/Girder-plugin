<script setup>
import { mdiEarth, mdiFolderOutline, mdiLockOutline } from '@mdi/js';
import { onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { fetchCollections } from '../api/collections.js';
import { errorText } from '../api/errors.js';
import { createCollection } from '../api/manage.js';
import { day, size } from '../format.js';

const rows = ref([]);
const more = ref(false);
const loading = ref(true);
const error = ref('');

async function load() {
    loading.value = true;
    error.value = '';
    try {
        const page = await fetchCollections(rows.value.length);
        rows.value.push(...page.items);
        more.value = page.more;
    } catch (e) {
        error.value = errorText(e);
    } finally {
        loading.value = false;
    }
}

// chi puo' creare lo dice la policy di Girder, che un utente non amministratore non legge: il rifiuto e' del server
const router = useRouter();
const draft = reactive({ open: false, name: '', description: '', public: false, error: '' });
async function create() {
    draft.error = '';
    try {
        const out = await createCollection({ name: draft.name.trim(), description: draft.description,
            public: draft.public });
        router.push(`/collection/${out._id}`);
    } catch (e) {
        draft.error = errorText(e);
    }
}
onMounted(load);
</script>

<template>
    <div class="ng-line">
        <h1>Collections</h1>
        <v-btn size="small" color="primary" class="ml-auto" :aria-expanded="draft.open"
               @click="draft.open = !draft.open">New collection</v-btn>
    </div>
    <form v-if="draft.open" class="ng-surface pa-4 mb-3 ng-form ng-narrowform" @submit.prevent="create">
        <label class="ng-field">Name <input v-model="draft.name" class="ng-input" required></label>
        <label class="ng-field">Description <input v-model="draft.description" class="ng-input"></label>
        <label class="ng-check"><input v-model="draft.public" type="checkbox"> Visible to everyone</label>
        <v-alert v-if="draft.error" type="error" role="alert">{{ draft.error }}</v-alert>
        <div class="ng-buttons">
            <v-btn size="small" color="primary" type="submit" :disabled="!draft.name.trim()">Create collection</v-btn>
        </div>
    </form>
    <p v-if="rows.length" class="ng-secondary mb-4">
        {{ rows.length }}{{ more ? '+' : '' }} {{ rows.length === 1 && !more ? 'collection' : 'collections' }}
    </p>
    <div v-if="rows.length" class="ng-surface">
        <v-table class="ng-table ng-collections" density="compact">
            <thead>
                <tr>
                    <th scope="col" class="ng-col-name">Name</th>
                    <th scope="col" class="d-none d-md-table-cell">Description</th>
                    <th scope="col" class="ng-col-access d-none d-md-table-cell">Access</th>
                    <th scope="col" class="ng-col-size d-none d-md-table-cell text-right">Size</th>
                    <th scope="col" class="ng-col-date d-none d-md-table-cell">Updated</th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="c in rows" :key="c._id">
                    <td>
                        <router-link class="ng-name" :to="`/collection/${c._id}`" :title="c.name">
                            <v-icon :icon="mdiFolderOutline" size="20" /><span>{{ c.name }}</span>
                        </router-link>
                        <!-- sotto i 960 px le altre colonne diventano una seconda riga -->
                        <div class="ng-meta d-md-none">
                            <span v-if="c.public !== undefined" class="ng-badge">
                                <v-icon :icon="c.public ? mdiEarth : mdiLockOutline" size="14" />
                                {{ c.public ? 'Public' : 'Private' }}
                            </span>
                            <span>{{ size(c.size) }}</span>
                            <span>{{ day(c.updated) }}</span>
                        </div>
                    </td>
                    <td class="d-none d-md-table-cell ng-secondary ng-cut" :title="c.description">
                        {{ c.description }}
                    </td>
                    <td class="d-none d-md-table-cell">
                        <span v-if="c.public !== undefined" class="ng-badge">
                            <v-icon :icon="c.public ? mdiEarth : mdiLockOutline" size="14" />
                            {{ c.public ? 'Public' : 'Private' }}
                        </span>
                    </td>
                    <td class="d-none d-md-table-cell text-right text-no-wrap">{{ size(c.size) }}</td>
                    <td class="d-none d-md-table-cell text-no-wrap ng-secondary">{{ day(c.updated) }}</td>
                </tr>
            </tbody>
        </v-table>
    </div>
    <p v-if="loading" role="status">Loading collections…</p>
    <template v-else-if="error">
        <v-alert type="error" class="my-3" role="alert">{{ error }}</v-alert>
        <v-btn @click="load">Try again</v-btn>
    </template>
    <p v-else-if="!rows.length">
        No collections you can read. Ask an administrator for access.
    </p>
    <v-btn v-else-if="more" class="mt-3" @click="load">Show more</v-btn>
</template>
