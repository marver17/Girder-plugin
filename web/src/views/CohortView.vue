<script setup>
/**
 * Tabella fra dataset (coorte): filtri, pagine e ordinamento del server, export, coorti salvate e lancio in batch.
 * I filtri stanno nell'URL (ricarica, segnalibro, indietro); le regole sono quelle di cohortHtml.js.
 */
import { mdiArrowDown, mdiArrowUp } from '@mdi/js';
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
    buildParams, columnLabel, exportUrl, formatValue, launchPlan, NUMERIC, parseRanges, parseStatus, RESEARCH,
    savedFiltersText, TEXT_FILTERS,
} from '../../../bids_hive/girder_bids_hive/web_client/views/cohortHtml.js';
import { errorText } from '../api/errors.js';
import { getApiRoot, restRequest } from '../api/rest.js';
import { COHORT_STATUSES, shownColumns } from '../batch.js';
import BatchLaunch from '../components/BatchLaunch.vue';
import BatchList from '../components/BatchList.vue';
import StatusBadge from '../components/StatusBadge.vue';
import { day, plural } from '../format.js';
import { launchTools } from '../launch.js';
import { toolName } from '../matrix.js';

const PAGE = 50;
const DATATYPES = ['anat', 'func', 'dwi', 'fmap', 'perf', 'pet'];
const TEXTS = [['sub', 'Subjects', '01,02'], ['ses', 'Sessions', '01'], ['suffix', 'Suffix', 'T1w,FLAIR'],
    ['sex', 'Sex', 'F,M'], ['group', 'Group', ''], ['handedness', 'Handedness', 'R,L']];
const BASE = '/bids_hive/cohort';

const route = useRoute();
const router = useRouter();
const get = (url, data) => restRequest({ url, data, error: null });

// --- filtri: il modulo e l'URL ---
function fromUrl() {
    const q = route.query;
    const status = parseStatus(q.status);
    const ranges = parseRanges(q.range);
    return {
        ...Object.fromEntries(TEXT_FILTERS.map((n) => [n, String(q[n] ?? '')])),
        rootId: String(route.params.rootId ?? ''),
        cohortId: String(q.cohortId ?? ''),
        datatype: String(q.datatype ?? ''),
        status,
        ranges: Object.fromEntries(NUMERIC.map((c) => [c, ranges[c] ?? ['', '']])),
    };
}
const draft = reactive(fromUrl());
const params = computed(() => buildParams(fromUrl()));
const key = computed(() => JSON.stringify(params.value));
function toUrl() {
    const { rootId, ...query } = buildParams(draft);
    router.replace({ path: rootId ? `${BASE}/${rootId}` : BASE,
        query: { ...query, ...(route.query.batch && { batch: route.query.batch }) } });
}
let timer = null;
watch(draft, () => {
    clearTimeout(timer);
    if (JSON.stringify(buildParams(draft)) !== key.value) timer = setTimeout(toUrl, 400);
});
onBeforeUnmount(() => clearTimeout(timer));

// --- ricerca ---
const offset = ref(0);
const sort = ref('sub');
const sortDir = ref(1);
const result = shallowRef(null);
const searching = ref(false);
const searchError = ref('');
let asked = 0;
async function search() {
    const mine = ++asked;
    searching.value = true;
    try {
        const out = await get('bids_hive/cohort',
            { ...params.value, limit: PAGE, offset: offset.value, sort: sort.value, sortdir: sortDir.value });
        if (mine !== asked) return;
        result.value = out;
        searchError.value = '';
    } catch (e) {
        if (mine !== asked) return;
        result.value = null;
        searchError.value = errorText(e);
    }
    searching.value = false;
}
watch(key, () => {
    // indietro, coorte riaperta, reset: il modulo segue l'URL
    if (route.path.startsWith(BASE) && JSON.stringify(buildParams(draft)) !== key.value) {
        Object.assign(draft, fromUrl());
    }
    offset.value = 0;
    launch.value = null;
    launchNote.value = null;
    prepared++;
});
watch([key, offset, sort, sortDir], () => route.path.startsWith(BASE) && search());

const sortBy = (column) => {
    sortDir.value = column === sort.value ? -sortDir.value : 1;
    sort.value = column;
    offset.value = 0;
};
const allColumns = ref(false);
const columns = computed(() => (result.value
    ? shownColumns(result.value.columns, result.value.rows, sort.value, allColumns.value) : []));
const research = computed(() => columns.value.some((c) => c.startsWith('lstai_research_')));
const LABELS = { dataset: 'Dataset', sub: 'Subject', ses: 'Session', datatype: 'Datatype', suffix: 'Suffix',
    age: 'Age (90 = 90+)', sex: 'Sex', group: 'Group', handedness: 'Handedness' };
const heading = (c) => (c.startsWith('status_')
    ? toolName({ id: c.slice(7), title: c.slice(7) }) : LABELS[c] ?? columnLabel(c));
const unitLink = (row) => (row.rootId ? `/folder/${row.rootId}?unit=${row.sessionFolderId}`
    : `/folder/${row.sessionFolderId}`);
// senza sessione la cartella e' quella del soggetto: il link sta li'
const linked = (row, c) => row.sessionFolderId && c === (row.ses ? 'ses' : 'sub');

// --- dataset, tool, permesso di lancio ---
const datasets = shallowRef([]);
const tools = shallowRef([]);
const canLaunch = ref(false);
const loadError = ref('');
(async () => {
    try {
        const [found, manifests, settings] = await Promise.all([
            get('bids_hive/cohort/datasets', { limit: 0 }), get('bids_hive/tools'), get('bids_hive/widget_settings')]);
        const list = found.datasets.map((d) => ({ id: d.id, name: d.parent ? `${d.name} (${d.parent})` : d.name }));
        const root = draft.rootId;
        // cartella sub-/ses- o dataset senza immagini
        if (root && !list.some((d) => d.id === root)) {
            const folder = await get(`folder/${encodeURIComponent(root)}`).catch(() => null);
            list.push({ id: root, name: folder ? `Folder ${folder.name}` : 'Selected folder' });
        }
        datasets.value = list;
        tools.value = launchTools(manifests).map((t) => ({ id: t.id, name: toolName({ id: t.id, title: t.label }),
            unavailable: t.unavailable }));
        toolId.value = tools.value.find((t) => !t.unavailable)?.id ?? '';
        canLaunch.value = settings.can_launch !== false;
    } catch (e) {
        loadError.value = errorText(e);
    }
})();
const names = computed(() => Object.fromEntries(datasets.value.map((d) => [d.id, d.name])));
search();

// --- coorti salvate ---
const saved = shallowRef([]);
const savedError = ref('');
const savedNote = ref('');
const cohortName = ref('');
const deleting = ref(null);
const current = computed(() => saved.value.find((c) => c._id === params.value.cohortId));
async function loadSaved() {
    try {
        saved.value = await get('bids_hive/cohort/saved', { limit: 0, sort: 'created', sortdir: -1 });
    } catch (e) {
        savedError.value = errorText(e);
    }
}
loadSaved();
async function save() {
    savedError.value = '';
    savedNote.value = '';
    try {
        const cohort = await restRequest({ url: 'bids_hive/cohort/saved', method: 'POST', error: null,
            data: { ...params.value, name: cohortName.value.trim() } });
        cohortName.value = '';
        savedNote.value = `Cohort saved (${plural(cohort.count, 'image')}).`;
        loadSaved();
    } catch (e) {
        savedError.value = errorText(e);
    }
}
const openSaved = (cohort) => router.replace({ path: BASE, query: { cohortId: cohort._id } });
const reset = () => router.replace({ path: BASE, query: {} });
async function remove(cohort) {
    deleting.value = null;
    savedError.value = '';
    try {
        await restRequest({ url: `bids_hive/cohort/saved/${cohort._id}`, method: 'DELETE', error: null });
        if (params.value.cohortId === cohort._id) reset();
        loadSaved();
    } catch (e) {
        savedError.value = errorText(e);
    }
}

// --- lancio in batch ---
const toolId = ref('');
const launch = shallowRef(null); // { rootId, folderIds, toolId }
const launchNote = ref(null); // { text, bad }
const collecting = ref(false);
let prepared = 0;
async function prepare() {
    const mine = ++prepared;
    launch.value = null;
    collecting.value = true;
    launchNote.value = { text: 'Collecting the sessions…' };
    try {
        // shortcut: scarica tutte le righe (fino a 20000) per ricavare le sessioni; route di soli id se pesa
        const all = await get('bids_hive/cohort', { ...params.value, limit: 0 });
        if (mine !== prepared) return;
        const { sessions, rootId, error, notes } = launchPlan(all.rows, params.value.rootId ?? '');
        launchNote.value = { text: `${error} ${notes}`.trim(), bad: !!error };
        if (!error) launch.value = { rootId, folderIds: [...sessions], toolId: toolId.value };
    } catch (e) {
        if (mine === prepared) launchNote.value = { text: errorText(e), bad: true };
    } finally {
        collecting.value = false;
    }
}
function launched(batch) {
    router.replace({ query: { ...route.query, batch } });
    search();
}
</script>

<template>
    <h1 class="mb-1">Cross-dataset table</h1>
    <p class="ng-secondary mb-3">Images of every BIDS dataset you can read.</p>
    <v-alert v-if="loadError" type="error" class="mb-3" role="alert">{{ loadError }}</v-alert>

    <p v-if="params.cohortId" class="ng-surface pa-3 mb-3">
        <template v-if="current">
            Saved cohort <b>{{ current.name }}</b> ({{ plural(current.count, 'image') }} when saved).
            <span class="ng-secondary">{{ savedFiltersText(current, names) }}</span>
        </template>
        <template v-else>Saved cohort not available.</template>
        <v-btn size="small" variant="text" @click="reset">Close cohort</v-btn>
    </p>

    <form class="ng-filters" aria-label="Filters" @submit.prevent="toUrl">
        <label class="ng-field">
            Dataset
            <select v-model="draft.rootId">
                <option value="">All readable datasets</option>
                <option v-for="d in datasets" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
        </label>
        <label v-for="[name, text, hint] in TEXTS" :key="name" class="ng-field ng-narrow">
            {{ text }}
            <input v-model="draft[name]" type="text" class="ng-input" :placeholder="hint"
                   :title="hint ? 'Comma separated' : undefined">
        </label>
        <label class="ng-field">
            Datatype
            <select v-model="draft.datatype">
                <option value="">Any</option>
                <option v-for="d in DATATYPES" :key="d" :value="d">{{ d }}</option>
            </select>
        </label>
        <label v-for="t in tools" :key="t.id" class="ng-field">
            {{ t.name }} status
            <select :value="draft.status[t.id] ?? ''" @change="draft.status[t.id] = $event.target.value">
                <option value="">Any</option>
                <option v-for="(text, value) in COHORT_STATUSES" :key="value" :value="value">{{ text }}</option>
            </select>
        </label>
    </form>
    <details class="mb-3" :open="!!params.range || undefined">
        <summary>Numeric ranges</summary>
        <p class="ng-note">LST-AI: {{ RESEARCH }}.</p>
        <div class="ng-filters">
            <fieldset v-for="c in NUMERIC" :key="c" class="ng-range">
                <legend>{{ columnLabel(c) }}</legend>
                <input v-model="draft.ranges[c][0]" type="number" step="any" class="ng-input" placeholder="min"
                       :aria-label="`${columnLabel(c)} min`">
                <input v-model="draft.ranges[c][1]" type="number" step="any" class="ng-input" placeholder="max"
                       :aria-label="`${columnLabel(c)} max`">
            </fieldset>
        </div>
    </details>

    <v-alert v-if="searchError" type="error" class="mb-3" role="alert">{{ searchError }}</v-alert>
    <div class="ng-toolbar">
        <span role="status">
            <template v-if="searching">Searching…</template>
            <template v-else-if="result">{{ plural(result.total, 'image') }} · {{ result.sessions }} sessions or
                subjects</template>
        </span>
        <v-btn size="small" variant="text" @click="reset">Reset filters</v-btn>
        <label class="ng-check"><input v-model="allColumns" type="checkbox"> Show all columns</label>
        <v-btn size="small" variant="outlined" color="primary" class="ml-auto"
               :href="exportUrl(getApiRoot(), params, 'csv')" download>Export CSV</v-btn>
        <v-btn size="small" variant="outlined" color="primary" :href="exportUrl(getApiRoot(), params, 'tsv')"
               download>Export TSV</v-btn>
    </div>
    <div v-if="canLaunch" class="ng-toolbar">
        <label class="ng-select">
            Pipeline
            <select v-model="toolId">
                <option v-for="t in tools" :key="t.id" :value="t.id" :disabled="t.unavailable">
                    {{ t.name }}{{ t.unavailable ? ' (not enabled by the administrator)' : '' }}
                </option>
            </select>
        </label>
        <v-btn size="small" color="primary" :disabled="!toolId || !result?.total || collecting" @click="prepare">
            Review launch…
        </v-btn>
        <span class="ng-secondary">Whole sessions or subjects without sessions, one dataset at a time.</span>
    </div>
    <p v-if="launchNote?.text" :class="launchNote.bad ? 'ng-bad' : 'ng-note'" role="status">{{ launchNote.text }}</p>
    <BatchLaunch v-if="launch" :key="launch.toolId" :root-id="launch.rootId" :folder-ids="launch.folderIds"
                 :preset="launch.toolId" @launched="launched" @close="launch = null" />

    <template v-if="result">
        <p v-if="research" class="ng-bad">{{ RESEARCH }} (LST-AI columns).</p>
        <p v-if="!result.total" class="ng-surface pa-4">No image matches these filters.</p>
        <div v-else class="ng-surface">
            <v-table class="ng-table ng-cohort" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Image</th>
                        <th v-for="c in columns" :key="c" scope="col"
                            :aria-sort="c !== sort ? 'none' : sortDir > 0 ? 'ascending' : 'descending'">
                            <button type="button" class="ng-head" @click="sortBy(c)">
                                {{ heading(c) }}
                                <v-icon v-if="c === sort" :icon="sortDir > 0 ? mdiArrowUp : mdiArrowDown" size="14" />
                            </button>
                        </th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="row in result.rows" :key="row.itemId">
                        <td><router-link :to="`/item/${row.itemId}`">Open</router-link></td>
                        <td v-for="c in columns" :key="c">
                            <StatusBadge v-if="c.startsWith('status_')"
                                         :state="row[c] === 'none' ? null : { status: row[c] }" />
                            <router-link v-else-if="linked(row, c)" class="ng-id" :to="unitLink(row)">
                                {{ formatValue(c, row[c]) }}
                            </router-link>
                            <template v-else>{{ formatValue(c, row[c]) }}</template>
                        </td>
                    </tr>
                </tbody>
            </v-table>
        </div>
        <div v-if="result.total > PAGE" class="ng-buttons">
            <v-btn size="small" variant="outlined" :disabled="!offset" @click="offset = Math.max(0, offset - PAGE)">
                Previous
            </v-btn>
            <span>{{ offset + 1 }}–{{ offset + result.rows.length }} of {{ result.total }}</span>
            <v-btn size="small" variant="outlined" :disabled="offset + PAGE >= result.total" @click="offset += PAGE">
                Next
            </v-btn>
        </div>
    </template>

    <details class="ng-surface pa-3 my-3">
        <summary>Saved cohorts ({{ saved.length }})</summary>
        <form class="ng-buttons" @submit.prevent="save">
            <input v-model="cohortName" class="ng-input" maxlength="100" required aria-label="Cohort name"
                   placeholder="Cohort name">
            <v-btn size="small" variant="outlined" color="primary" type="submit">Save cohort</v-btn>
            <span class="ng-secondary">Saves the images that match the filters. Do not use patient data in the
                name.</span>
        </form>
        <p v-if="savedNote" role="status">{{ savedNote }}</p>
        <v-alert v-if="savedError" type="error" class="my-2" role="alert">{{ savedError }}</v-alert>
        <ul class="ng-saved">
            <li v-for="c in saved" :key="c._id" class="ng-buttons">
                <button type="button" class="ng-link" @click="openSaved(c)">{{ c.name }}</button>
                <span class="ng-secondary">{{ plural(c.count, 'image') }} · {{ day(c.created) }}</span>
                <template v-if="deleting === c._id">
                    <span>Delete this cohort? The images are not touched.</span>
                    <v-btn size="small" color="primary" @click="remove(c)">Delete</v-btn>
                    <v-btn size="small" variant="text" @click="deleting = null">Back</v-btn>
                </template>
                <v-btn v-else size="small" variant="text" :aria-label="`Delete cohort ${c.name}`"
                       @click="deleting = c._id">Delete…</v-btn>
            </li>
        </ul>
    </details>
    <details class="my-3" :open="!!route.query.batch || undefined">
        <summary>Your batches</summary>
        <BatchList @done="search" />
    </details>
</template>
