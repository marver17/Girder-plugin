<script setup>
import { mdiEarth, mdiFolderOutline, mdiLockOutline } from '@mdi/js';
import { onMounted, ref } from 'vue';

import { fetchCollections } from '../api/collections.js';
import { errorText } from '../api/errors.js';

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

function size(bytes) {
    if (bytes === undefined) return '';
    const units = ['B', 'kB', 'MB', 'GB', 'TB'];
    const i = bytes ? Math.min(Math.floor(Math.log10(bytes) / 3), units.length - 1) : 0;
    return `${(bytes / 1000 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
}
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { dateStyle: 'medium' }) : '');

onMounted(load);
</script>

<template>
    <h1>Collections</h1>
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
