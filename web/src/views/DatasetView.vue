<script setup>
import { mdiEarth, mdiLockOutline } from '@mdi/js';
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { ACTIVE_STATUSES } from '../../../bids_hive/girder_bids_hive/web_client/views/status.js';

import {
    fetchDerivatives, fetchFolder, fetchIndex, fetchMatrix, fetchValidation, validationText,
} from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import AccessDialog from '../components/AccessDialog.vue';
import BatchList from '../components/BatchList.vue';
import CiteMenu from '../components/CiteMenu.vue';
import DatasetInfo from '../components/DatasetInfo.vue';
import DownloadMenu from '../components/DownloadMenu.vue';
import FolderBrowser from '../components/FolderBrowser.vue';
import FolderFiles from '../components/FolderFiles.vue';
import ManageActions from '../components/ManageActions.vue';
import UploadDialog from '../components/UploadDialog.vue';
import UnitMatrix from '../components/UnitMatrix.vue';
import ValidationDetails from '../components/ValidationDetails.vue';
import { day, plural, size } from '../format.js';
import { poller } from '../poll.js';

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
const router = useRouter();
const tab = ref(route.query.batch ? 'batches' : 'sessions');
// dopo il lancio il batch nell'URL: la scheda Batches lo segue, l'esito del lancio resta nella scheda Sessions
const launched = (batch) => router.replace({ query: { ...route.query, batch } });
const source = ref(null); // il dataset grezzo di un derivato in <raw>/derivatives/

const description = computed(() => index.value?.description ?? {});
const derivative = computed(() => index.value?.isDerivative);
const name = computed(() => description.value.Name || folder.value?.name);
const RIGHTS = ['Your access: view', 'Your access: edit', 'Your access: manage'];

async function loadMatrix() {
    matrixError.value = '';
    try {
        matrix.value = await fetchMatrix(id);
        if (active()) poll.later();
    } catch (e) {
        matrixError.value = errorText(e);
    }
}

// finche' qualcosa e' in coda o gira la tabella si rilegge; un errore lascia quella di prima e si riprova
const active = () => !!matrix.value?.units.some((u) => Object.values(u.status)
    .some((s) => ACTIVE_STATUSES.includes(s.status)));
const poll = poller(async () => {
    try {
        matrix.value = await fetchMatrix(id);
    } catch {
        // si riprova al prossimo giro
    }
    return active();
});
onBeforeUnmount(poll.stop);

// un antenato non leggibile: niente link
async function loadSource() {
    if (folder.value.parentCollection !== 'folder') return;
    const parent = await fetchFolder(folder.value.parentId);
    if (parent.name !== 'derivatives' || parent.parentCollection !== 'folder') return;
    const raw = await fetchFolder(parent.parentId);
    if (raw.bids) source.value = raw;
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
        if (derivative.value) {
            loadSource().catch(() => {});
        } else {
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
        Object.entries(d.datatypes).sort().map(([k, n]) => plural(n, `${k} image`)).join(', ') || 'no images',
        size(d.sizeBytes)] : [];
    out.push(`license: ${description.value.License || 'not specified'}`);
    return out;
});
const validated = computed(() => {
    const v = validation.value;
    if (!v) return null;
    const at = v.results?.timestamp ?? v.error?.timestamp;
    return { text: validationText(v), date: at ? ` (${day(at)})` : '', completed: v.status === 'completed',
        label: v.status === 'error' ? 'BIDS Validator' : 'BIDS Validator:' };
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
        <FolderBrowser type="folder" :doc="folder" />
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
                    <DownloadMenu :folder-id="folder._id" :size="matrix?.dataset.sizeBytes ?? null" />
                    <AccessDialog v-if="folder._accessLevel >= 2" type="folder" :doc="folder"
                                  @saved="folder = { ...folder, public: $event }" />
                    <CiteMenu :description="description" />
                    <ManageActions type="folder" :doc="folder" :level="folder._accessLevel"
                                   @renamed="folder = { ...folder, name: $event }"
                                   @deleted="router.replace('/datasets')" />
                </div>
            </div>
            <UploadDialog ref="upload" :derivatives-of="folder._id" />
            <ul class="ng-facts">
                <li v-for="fact in facts" :key="fact">{{ fact }}</li>
                <li v-if="validated">
                    {{ validated.label }}
                    <ValidationDetails v-if="validated.completed" :dataset-id="folder._id" :label="validated.text"
                                       :name="name" />
                    <template v-else>{{ validated.text }}</template>{{ validated.date }}
                </li>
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

        <template v-if="derivative">
            <p class="ng-surface pa-4 mb-3">
                <template v-if="source">Derived from <router-link :to="`/folder/${source._id}`">{{
                    source.bids.description?.Name || source.name }}</router-link>. </template>
                This is a derivative dataset. The session table is shown on the raw dataset it belongs to.
            </p>
            <DatasetInfo v-model:index="index" v-model:validation="validation" :folder="folder" />
            <section class="ng-surface ng-tree" aria-label="Files">
                <h2>Files</h2>
                <FolderFiles :folder-id="folder._id" />
            </section>
        </template>
        <template v-else>
        <v-tabs v-model="tab" density="compact" color="primary" class="mb-3">
            <v-tab value="sessions">Sessions</v-tab>
            <v-tab value="about">About this dataset</v-tab>
            <v-tab value="batches">Batches</v-tab>
        </v-tabs>
        <DatasetInfo v-if="tab === 'about'" v-model:index="index" v-model:validation="validation" :folder="folder" />
        <BatchList v-if="tab === 'batches'" :root-id="folder._id" />
        <!-- v-show: tornando qui filtri e selezione della tabella restano -->
        <div v-show="tab === 'sessions'">
        <template v-if="matrixError">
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
            <UnitMatrix :matrix="matrix" @changed="poll.run" @launched="launched" />
        </template>
        </div>
        </template>
    </template>
</template>
