<script setup>
/**
 * La scheda del dataset di bids_import: descrizione, partecipanti (solo aggregati), README e CHANGES, validatore.
 * `linkHtml` e `participantsHtml` sono quelli della UI classica: fanno l'escape di ogni valore del dataset e
 * ammettono solo link http(s) e DOI, per questo stanno in v-html.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue';

import {
    linkHtml, participantsHtml, VALIDATION_ACTIVE, VALIDATOR,
} from '../../../bids_import/girder_bids_import/web_client/views/card.js';
import { fetchTextFiles, fetchValidation, reindex, runValidation, validationText } from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { day } from '../format.js';
import ValidationDetails from './ValidationDetails.vue';

const props = defineProps({ folder: { type: Object, required: true } });
const index = defineModel('index', { type: Object, required: true });
const validation = defineModel('validation', { type: Object, default: null });

const canWrite = props.folder._accessLevel >= 1;
const desc = computed(() => index.value.description ?? {});
const list = (v) => (Array.isArray(v) ? v : (v ? [v] : [])).map(String);
// [etichetta, valori, sono link]
const fields = computed(() => {
    const d = desc.value;
    return [
        ['Name', list(d.Name)], ['BIDS version', list(d.BIDSVersion)], ['Dataset type', list(d.DatasetType || 'raw')],
        ['License', list(d.License)], ['Authors', [list(d.Authors).join(', ')].filter(Boolean)],
        ['Acknowledgements', list(d.Acknowledgements)], ['How to acknowledge', list(d.HowToAcknowledge)],
        ['Funding', list(d.Funding)], ['Ethics approvals', list(d.EthicsApprovals)],
        ['References and links', list(d.ReferencesAndLinks), true], ['DOI', list(d.DatasetDOI), true],
        ['HED version', [list(d.HEDVersion).join(', ')].filter(Boolean)],
    ].filter(([, values]) => values.length);
});
const generated = computed(() => [desc.value.GeneratedBy ?? []].flat().filter(Boolean));
const sources = computed(() => [desc.value.SourceDatasets ?? []].flat().filter(Boolean));
const indexed = computed(() => (index.value.indexed ? day(index.value.indexed.$date ?? index.value.indexed) : ''));

const textFiles = ref([]);
const textError = ref('');
async function loadTexts() {
    textError.value = '';
    try {
        textFiles.value = await fetchTextFiles(props.folder._id);
    } catch (e) {
        textError.value = errorText(e);
    }
}

const reading = ref(false);
const readError = ref('');
async function reread() {
    reading.value = true;
    readError.value = '';
    try {
        index.value = await reindex(props.folder._id);
        await loadTexts();
    } catch (e) {
        readError.value = errorText(e);
    } finally {
        reading.value = false;
    }
}

// --- BIDS Validator ---
const approved = ref(false);
const busy = ref(false);
const validatorError = ref('');
const active = computed(() => VALIDATION_ACTIVE.includes(validation.value?.status));
const state = computed(() => {
    const v = validation.value;
    if (v?.status === 'completed') return '';
    if (v?.status === 'error') return v.error?.message || 'BIDS Validator crashed.';
    if (v?.status === 'cancelled') return 'Cancelled.';
    if (v?.status === 'queued') return 'Queued.';
    if (v?.status === 'cancelling') return 'Cancelling.';
    if (!v && validatorError.value) return ''; // stato sconosciuto: basta l'errore
    return active.value ? 'Running.' : 'Not run.';
});

let timer = null;
let alive = true;
async function refresh() {
    clearTimeout(timer);
    try {
        validation.value = await fetchValidation(props.folder._id);
        validatorError.value = '';
    } catch (e) {
        validatorError.value = errorText(e);
    }
    clearTimeout(timer);
    if (alive && active.value) timer = setTimeout(refresh, 5000);
}
async function launch(cancel) {
    busy.value = true;
    let failed = '';
    try {
        await runValidation(props.folder._id, cancel);
    } catch (e) {
        failed = errorText(e);
    }
    await refresh();
    // dopo refresh, che azzera l'errore a ogni lettura riuscita
    if (failed) validatorError.value = failed;
    busy.value = false;
}

onMounted(async () => {
    loadTexts();
    refresh();
    if (!canWrite) return;
    const tools = await restRequest({ url: 'bids_hive/tools', error: null }).catch(() => null);
    approved.value = !!tools?.[VALIDATOR];
});
onUnmounted(() => {
    alive = false;
    clearTimeout(timer);
});
</script>

<template>
    <div class="ng-surface ng-info">
        <v-alert v-if="index.readable === false" type="error" class="mb-2">
            dataset_description.json is unreadable.
        </v-alert>
        <v-alert v-else-if="index.valid === false" type="warning" class="mb-2">The description is incomplete.</v-alert>
        <section aria-label="Description">
            <h2>Description</h2>
            <dl class="ng-desc">
                <template v-for="[label, values, links] in fields" :key="label">
                    <dt>{{ label }}</dt>
                    <dd>
                        <template v-for="(value, i) in values" :key="i">
                            <!-- eslint-disable-next-line vue/no-v-html -->
                            <div v-if="links" v-html="linkHtml(value)" />
                            <div v-else>{{ value }}</div>
                        </template>
                    </dd>
                </template>
            </dl>
        </section>

        <section v-if="generated.length" aria-label="Generated by">
            <h2>Generated by</h2>
            <ul>
                <li v-for="(g, i) in generated" :key="i">
                    <b>{{ g.Name }}</b> <span class="ng-secondary">{{ g.Version }}</span>
                    <div v-if="g.Description">{{ g.Description }}</div>
                    <!-- eslint-disable-next-line vue/no-v-html -->
                    <div v-if="g.CodeURL" v-html="linkHtml(g.CodeURL)" />
                    <div v-if="g.Container" class="ng-secondary">
                        {{ [g.Container.Type, g.Container.Tag || g.Container.URI].filter(Boolean).join(' · ') }}
                    </div>
                </li>
            </ul>
        </section>
        <section v-if="sources.length" aria-label="Source datasets">
            <h2>Source datasets</h2>
            <ul>
                <li v-for="(s, i) in sources" :key="i">
                    <!-- eslint-disable-next-line vue/no-v-html -->
                    <span v-if="s.DOI || s.URL" v-html="linkHtml(s.DOI || s.URL)" />
                    <span v-else>No DOI or URL</span>
                    <span class="ng-secondary"> {{ s.Version }}</span>
                </li>
            </ul>
        </section>

        <section aria-label="BIDS Validator">
            <h2>BIDS Validator</h2>
            <p v-if="state" role="status">{{ state }}</p>
            <p v-else>
                <b :class="{ 'ng-bad': !validation.results?.valid }">
                    {{ validation.results?.valid ? 'Valid' : 'Not valid' }}</b>:
                <ValidationDetails :dataset-id="folder._id" :label="validationText(validation)"
                                   :name="desc.Name || folder.name" />
                <span class="ng-secondary"> {{ validation.results?.validator_version }}</span>
            </p>
            <v-alert v-if="validatorError" type="error" class="mb-2" role="alert">{{ validatorError }}</v-alert>
            <template v-if="canWrite && approved">
                <v-btn v-if="active" size="small" variant="outlined"
                       :disabled="busy || validation.status === 'cancelling'" @click="launch(true)">Cancel</v-btn>
                <v-btn v-else size="small" variant="outlined" color="primary" :disabled="busy" @click="launch(false)">
                    {{ validation?.status ? 'Run BIDS Validator again' : 'Run BIDS Validator' }}
                </v-btn>
            </template>
        </section>

        <!-- eslint-disable-next-line vue/no-v-html -->
        <section v-if="index.participants" aria-label="Participants" v-html="participantsHtml(index.participants)" />

        <v-alert v-if="textError" type="error" role="alert">{{ textError }}</v-alert>
        <details v-for="f in textFiles" :key="f.url" :open="/^README/i.test(f.name)">
            <summary>{{ f.name }}</summary>
            <pre v-if="typeof f.text === 'string'" class="ng-log" tabindex="0" :aria-label="f.name">{{ f.text }}</pre>
            <p v-else>{{ f.missing }}: <a :href="f.url">download {{ f.name }}</a></p>
        </details>

        <p class="ng-buttons">
            <span v-if="indexed" class="ng-secondary">Files read on {{ indexed }}</span>
            <v-btn v-if="canWrite" size="small" variant="text" color="primary" :disabled="reading" @click="reread">
                {{ reading ? 'Reading…' : 'Re-read files' }}
            </v-btn>
        </p>
        <v-alert v-if="readError" type="error" role="alert">{{ readError }}</v-alert>
    </div>
</template>
