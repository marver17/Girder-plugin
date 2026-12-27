<script setup>
import { mdiEarth, mdiLockOutline } from '@mdi/js';
import { computed, onMounted, ref, shallowRef } from 'vue';
import { useRoute } from 'vue-router';

import {
    fetchDerivatives, fetchFolder, fetchIndex, fetchMatrix, fetchValidation, validationText,
} from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import CiteMenu from '../components/CiteMenu.vue';
import UploadDialog from '../components/UploadDialog.vue';
import UnitMatrix from '../components/UnitMatrix.vue';
import { day, plural, size } from '../format.js';

const route = useRoute();
const id = route.params.folderId ?? route.params.id;

const folder = ref(null);
const index = ref(null);
const matrix = shallowRef(null);
const validation = ref(null);
const loading = ref(true);
const error = ref(null); // { title, text }
const matrixError = ref('');
const upload = ref(null);
const derivatives = ref(null);
const derivativesError = ref('');

const description = computed(() => index.value?.description ?? {});
const derivative = computed(() => index.value?.isDerivative);
const name = computed(() => description.value.Name || folder.value?.name);
const RIGHTS = ['You can view', 'You can edit', 'You can manage'];

async function loadMatrix() {
    matrixError.value = '';
    try {
        matrix.value = await fetchMatrix(id);
    } catch (e) {
        matrixError.value = errorText(e);
    }
}

async function load() {
    loading.value = true;
    error.value = null;
    try {
        [folder.value, index.value] = await Promise.all([fetchFolder(id), fetchIndex(id)]);
    } catch (e) {
        const titles = { 403: 'You can’t open this folder', 400: 'Folder not found', 404: 'Folder not found' };
        error.value = { title: titles[e.status] ?? 'The dataset did not load', text: errorText(e) };
        loading.value = false;
        return;
    }
    if (index.value.present) {
        fetchValidation(id).then((v) => {
            validation.value = v;
        }, () => {});
        if (!derivative.value) {
            fetchDerivatives(id).then((list) => {
                derivatives.value = list;
            }, (e) => {
                derivativesError.value = errorText(e);
            });
            await loadMatrix();
        }
    }
    loading.value = false;
}

const facts = computed(() => {
    const d = matrix.value?.dataset;
    const out = d ? [plural(d.subjects, 'subject'), plural(d.sessions, 'session'),
        Object.entries(d.datatypes).sort().map(([k, n]) => `${k} ${n}`).join(', ') || 'no images',
        size(d.sizeBytes)] : [];
    if (validation.value) {
        const at = validation.value.results?.timestamp ?? validation.value.error?.timestamp;
        const date = at ? ` (${day(at)})` : '';
        out.push(`validation: ${validationText(validation.value)}${date}`);
    }
    out.push(`license: ${description.value.License || 'not specified'}`);
    return out;
});

onMounted(load);
</script>

<template>
    <v-skeleton-loader v-if="loading" type="heading, text, table-row@8" aria-label="Loading dataset" />
    <template v-else-if="error">
        <h1>{{ error.title }}</h1>
        <v-alert type="error" class="mb-3" role="alert">{{ error.text }}</v-alert>
        <p class="mb-3">Ask the owner for access, or go back to <router-link to="/datasets">Datasets</router-link>.</p>
        <v-btn @click="load">Try again</v-btn>
    </template>
    <template v-else-if="!index.present">
        <h1>{{ folder.name }}</h1>
        <p class="ng-surface pa-4">Coming soon. Browsing folders is not available yet.</p>
    </template>
    <template v-else>
        <header class="ng-dataset">
            <div class="ng-line">
                <h1>{{ name }}</h1>
                <span class="ng-badge">
                    <v-icon :icon="folder.public ? mdiEarth : mdiLockOutline" size="14" />
                    {{ folder.public ? 'Public' : 'Private' }}
                </span>
                <span class="ng-badge">{{ derivative ? 'derivative' : 'raw' }}</span>
                <span class="ng-secondary">{{ RIGHTS[folder._accessLevel] }}</span>
                <div class="ng-actions">
                    <!-- dentro un dataset si carica solo un derivato (uploadAllowed del client di oggi) -->
                    <v-btn v-if="!derivative && folder._accessLevel >= 1" size="small" variant="outlined"
                           color="primary" @click="upload.open()">Upload derivative</v-btn>
                    <v-btn size="small" variant="outlined" disabled>Download (in development)</v-btn>
                    <CiteMenu :description="description" />
                </div>
            </div>
            <UploadDialog ref="upload" :derivatives-of="folder._id" />
            <ul class="ng-facts">
                <li v-for="fact in facts" :key="fact">{{ fact }}</li>
            </ul>
        </header>

        <v-alert v-if="derivativesError" type="error" class="mb-3" role="alert">{{ derivativesError }}</v-alert>
        <details v-else-if="derivatives?.length" class="ng-surface ng-derivatives">
            <summary>Derivatives ({{ derivatives.length }})</summary>
            <v-table class="ng-table" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Name</th>
                        <th scope="col">Generated by</th>
                        <th scope="col" class="text-right">Subjects</th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="d in derivatives" :key="d.id">
                        <td><router-link :to="`/folder/${d.id}`">{{ d.name }}</router-link></td>
                        <td>{{ d.generatedBy || 'not specified' }}</td>
                        <td class="text-right">{{ d.subjects ?? '—' }}</td>
                    </tr>
                </tbody>
            </v-table>
        </details>

        <p v-if="derivative" class="ng-surface pa-4">
            This is a derivative dataset. The session table is shown on the raw dataset it belongs to.
        </p>
        <template v-else-if="matrixError">
            <v-alert type="error" class="mb-3" role="alert">{{ matrixError }}</v-alert>
            <v-btn @click="loadMatrix">Try again</v-btn>
        </template>
        <template v-else-if="matrix">
            <v-alert v-if="matrix.mixedSubjects.length" type="warning" class="mb-3">
                Some subjects have sessions and also data outside them. That data is not listed and tools do not
                process it:
                {{ matrix.mixedSubjects.slice(0, 5).map((m) => `${m.subject} (${m.folders.join(', ')})`).join('; ')
                }}<template v-if="matrix.mixedSubjects.length > 5">
                    and {{ matrix.mixedSubjects.length - 5 }} more subjects</template>.
                Move it into a session folder.
            </v-alert>
            <UnitMatrix :matrix="matrix" />
        </template>
    </template>
</template>
