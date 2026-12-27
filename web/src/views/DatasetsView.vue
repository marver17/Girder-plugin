<script setup>
import { mdiDatabaseOutline, mdiEarth, mdiLockOutline, mdiMagnify } from '@mdi/js';
import { computed, onMounted, ref, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { fetchDatasets, places, validationText } from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import UploadDialog from '../components/UploadDialog.vue';
import ValidationDetails from '../components/ValidationDetails.vue';
import { day, plural, size } from '../format.js';
import { natural } from '../matrix.js';

const route = useRoute();
const router = useRouter();

const rows = ref([]);
const nested = shallowRef(new Set());
const where = shallowRef(new Map());
const loading = ref(true);
const upload = ref(null);
const error = ref('');

const kind = (d) => (d.bids.description?.DatasetType === 'derivative' ? 'derivative' : 'raw');
const title = (d) => d.bids.description?.Name || d.name;

const q = computed({ get: () => route.query.q ?? '', set: (v) => setQuery({ q: v || undefined }) });
const type = computed({ get: () => route.query.type ?? '', set: (v) => setQuery({ type: v || undefined }) });
const showNested = computed({ get: () => route.query.nested === '1',
    set: (v) => setQuery({ nested: v ? '1' : undefined }) });
const setQuery = (patch) => router.replace({ query: { ...route.query, ...patch } });

// i derivati annidati stanno nella pagina del loro dataset: qui solo a richiesta
const listed = computed(() => (showNested.value ? rows.value : rows.value.filter((d) => !nested.value.has(d._id))));
const shown = computed(() => {
    const text = q.value.trim().toLowerCase();
    return listed.value.filter((d) => (!type.value || kind(d) === type.value)
        && (!text || `${title(d)} ${d.name}`.toLowerCase().includes(text)));
});

async function load() {
    loading.value = true;
    error.value = '';
    try {
        const found = await fetchDatasets();
        ({ nested: nested.value, where: where.value } = await places(found));
        rows.value = found.sort((a, b) => natural(title(a), title(b)));
    } catch (e) {
        error.value = errorText(e);
    } finally {
        loading.value = false;
    }
}

const info = ({ summary = {} }) => ({
    subjects: summary.subjects ?? '—',
    sessions: summary.sessions ?? '—',
    datatypes: summary.datatypes ? Object.keys(summary.datatypes).sort().join(', ') || 'none' : '—',
    size: size(summary.sizeBytes) || '—',
    validation: validationText(summary.validation),
    errors: summary.validation?.errors > 0,
    completed: summary.validation?.status === 'completed',
});

onMounted(load);
</script>

<template>
    <div class="ng-line">
        <h1>Datasets</h1>
        <v-btn color="primary" size="small" class="ml-auto" @click="upload.open()">Upload BIDS dataset</v-btn>
    </div>
    <UploadDialog ref="upload" />
    <div class="ng-filters">
        <v-text-field v-model="q" label="Search by name" hide-details :prepend-inner-icon="mdiMagnify"
                      class="ng-grow" />
        <label class="ng-select">
            Type
            <select v-model="type">
                <option value="">All types</option>
                <option value="raw">Raw</option>
                <option value="derivative">Derivative</option>
            </select>
        </label>
        <label class="ng-check">
            <input v-model="showNested" type="checkbox">
            Show nested derivatives
        </label>
        <router-link to="/collections">Browse collections</router-link>
    </div>

    <v-skeleton-loader v-if="loading" type="table-row@6" class="ng-surface" aria-label="Loading datasets" />
    <template v-else-if="error">
        <v-alert type="error" class="my-3" role="alert">{{ error }}</v-alert>
        <v-btn @click="load">Try again</v-btn>
    </template>
    <p v-else-if="!rows.length" class="ng-surface pa-4">
        No BIDS datasets you can read. Ask the owner of a dataset for access, or browse the collections.
    </p>
    <p v-else-if="!shown.length" class="ng-surface pa-4">No dataset matches these filters.</p>
    <template v-else>
        <p class="ng-secondary mb-2" role="status">{{ shown.length }} of {{ listed.length }} datasets<template v-if="rows.length > listed.length">,
            {{ plural(rows.length - listed.length, 'nested derivative') }} hidden</template></p>
        <div class="ng-surface">
            <v-table class="ng-table ng-datasets" density="compact">
                <thead>
                    <tr>
                        <th scope="col" class="ng-col-name">Name</th>
                        <th scope="col" class="text-right">Subjects</th>
                        <th scope="col" class="text-right">Sessions</th>
                        <th scope="col">Datatypes</th>
                        <th scope="col">Type</th>
                        <th scope="col" class="text-right">Size</th>
                        <th scope="col">Access</th>
                        <th scope="col">Updated</th>
                        <th scope="col">BIDS Validator</th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="d in shown" :key="d._id">
                        <td class="ng-col-name">
                            <router-link class="ng-name" :to="`/folder/${d._id}`" :title="title(d)">
                                <v-icon :icon="mdiDatabaseOutline" size="20" /><span>{{ title(d) }}</span>
                            </router-link>
                            <div v-if="where.get(d._id)" class="ng-where" :title="where.get(d._id)">
                                {{ where.get(d._id) }}
                            </div>
                        </td>
                        <td class="text-right">{{ info(d).subjects }}</td>
                        <td class="text-right">{{ info(d).sessions }}</td>
                        <td>{{ info(d).datatypes }}</td>
                        <td>{{ kind(d) }}</td>
                        <td class="text-right">{{ info(d).size }}</td>
                        <td>
                            <span class="ng-badge">
                                <v-icon :icon="d.public ? mdiEarth : mdiLockOutline" size="14" />
                                {{ d.public ? 'Public' : 'Private' }}
                            </span>
                        </td>
                        <td class="ng-secondary">{{ day(d.updated) }}</td>
                        <td :class="{ 'ng-bad': info(d).errors }">
                            <ValidationDetails v-if="info(d).completed" :dataset-id="d._id" :label="info(d).validation"
                                               :name="title(d)" />
                            <template v-else>{{ info(d).validation }}</template>
                        </td>
                    </tr>
                </tbody>
            </v-table>
        </div>
    </template>
</template>
