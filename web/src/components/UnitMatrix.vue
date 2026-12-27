<script setup>
import { mdiArrowDown, mdiArrowUp, mdiChevronDown, mdiClose } from '@mdi/js';
import { computed, inject, reactive, ref, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { VDataTableVirtual } from 'vuetify/components';

import { collectLogs } from '../../../bids_hive/girder_bids_hive/web_client/views/logsHtml.js';
import { resourceZip } from '../api/download.js';
import { columnChoice, saveColumnChoice, usedColumns } from '../catalog.js';
import { restRequest } from '../api/rest.js';
import { errorLineOf } from '../api/session.js';
import {
    GROUPS, filterUnits, readFilters, sortUnits, suffixText, toTsv, toggle, toolName,
} from '../matrix.js';
import BatchLaunch from './BatchLaunch.vue';
import DownloadLink from './DownloadLink.vue';
import SessionPanel from './SessionPanel.vue';
import StatusBadge from './StatusBadge.vue';

const props = defineProps({ matrix: { type: Object, required: true } });
const emit = defineEmits(['changed', 'launched']);
const route = useRoute();
const router = useRouter();

// i filtri stanno nell'URL (nel frammento: non arriva ai log del server)
const filters = computed(() => readFilters(route.query));
const setQuery = (patch) => router.replace({ query: { ...route.query, ...patch } });
const sortedBy = computed(() => filters.value.sort.replace(/^-/, ''));
const sortDown = computed(() => filters.value.sort.startsWith('-'));
const sortBy = (key) => {
    const next = filters.value.sort === key ? `-${key}` : key;
    setQuery({ sort: next === 'subject' ? undefined : next });
};
const clearFilters = () => router.replace({ query: route.query.unit ? { unit: route.query.unit } : {} });
const filtering = computed(() => {
    const f = filters.value;
    return !!(f.q || f.mod || f.attention || Object.keys(f.status).length);
});

const found = computed(() => filterUnits(props.matrix.units, filters.value));
const rows = computed(() => sortUnits(found.value.units, filters.value.sort));
const ids = computed(() => rows.value.map((u) => u.id));

const selected = shallowRef(new Set());
const anchor = ref(null);
const visible = computed(() => ids.value.filter((id) => selected.value.has(id)).length);
const hidden = computed(() => selected.value.size - visible.value);
function select(id, event) {
    selected.value = toggle(selected.value, ids.value, id, anchor.value, event.shiftKey);
    anchor.value = id;
}
const selectAll = () => {
    selected.value = new Set([...selected.value, ...ids.value]);
};

const selection = computed(() => {
    const units = props.matrix.units.filter((u) => selected.value.has(u.id));
    return { href: resourceZip({ folder: units.map((u) => u.id) }),
        size: units.reduce((n, u) => n + (u.sizeBytes ?? 0), 0) };
});

const datatypes = computed(() => Object.keys(props.matrix.dataset.datatypes).sort());
// colonne: solo i tool con uno stato nel dataset, corretti dalla scelta dell'utente (ricordata)
const choice = shallowRef(columnChoice());
const columns = computed(() => usedColumns(props.matrix.tools, props.matrix.units, choice.value,
    [...Object.keys(filters.value.status), sortedBy.value]));
const showColumn = (id, on) => {
    choice.value = { ...choice.value, [id]: on };
    saveColumnChoice(choice.value);
};
const headers = computed(() => [
    { key: 'select', width: 44 },
    { key: 'subject', width: 128 },
    { key: 'session', width: 96 },
    ...datatypes.value.map((dt) => ({ key: `dt-${dt}`, title: dt, minWidth: 110 })),
    ...columns.value.map((t) => ({ key: `tool-${t.id}`, width: 190 })),
].map((h) => ({ ...h, sortable: false })));

const total = computed(() => props.matrix.units.length);
// senza sessioni le righe sono soggetti
const noun = computed(() => (props.matrix.units.some((u) => u.session) ? 'session' : 'subject'));

// batch: le sessioni scelte, o tutte quelle filtrate (un soggetto = filtro per soggetto); il permesso e' del server
const canBatch = ref(false);
restRequest({ url: 'bids_hive/widget_settings', error: null }).then((s) => {
    canBatch.value = s.can_launch !== false && s['diadema.panel_modes']?.dataset !== 'hidden';
}, () => {});
const batch = shallowRef(null); // cartelle del lancio in preparazione
const batchIds = computed(() => (selected.value.size ? [...selected.value] : ids.value));
const batchUnits = computed(() => {
    const wanted = new Set(batchIds.value);
    return props.matrix.units.filter((u) => wanted.has(u.id));
});
function launched(id) {
    emit('changed');
    emit('launched', id);
}

function exportTsv() {
    const units = selected.value.size
        ? sortUnits(props.matrix.units.filter((u) => selected.value.has(u.id)), filters.value.sort)
        : rows.value;
    const url = URL.createObjectURL(new Blob([toTsv(units, props.matrix.tools)],
        { type: 'text/tab-separated-values' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: 'sessions_status.tsv' });
    a.click();
    URL.revokeObjectURL(url);
}

// riga di errore del log: si legge solo quando ci si ferma su una cella fallita (puntatore o fuoco)
const session = inject('session');
const lines = reactive({});
const unitLogs = new Map();
// la chiave cambia con lo stato del job: un log letto prima non vale per il run di dopo
const lineKey = (unit, tool) => `${unit.id} ${tool} ${unit.status[tool]?.status} ${unit.status[tool]?.updated}`;
async function explain(unit, tool) {
    const key = lineKey(unit, tool);
    if (unit.status[tool]?.status !== 'error' || key in lines) return;
    lines[key] = '';
    try {
        if (!unitLogs.has(key)) {
            const user = session.user && { id: session.user._id, admin: session.user.admin };
            const get = (url, data) => restRequest({ url, data, error: null });
            unitLogs.set(key, collectLogs(get, 'folder', unit.id, user));
        }
        lines[key] = await errorLineOf((await unitLogs.get(key)).find((e) => e.tool === tool));
    } catch {
        // resta il messaggio del server; al prossimo passaggio si riprova
        delete lines[key];
        unitLogs.delete(key);
    }
}

const open = computed(() => route.query.unit);
const openUnit = computed(() => props.matrix.units.find((u) => u.id === open.value));
const unitLink = (id) => ({ query: { ...route.query, unit: id } });
const close = () => setQuery({ unit: undefined });
const rowClick = (event, { item }) => {
    if (!event.target.closest('a, input, button')) router.replace(unitLink(item.id));
};
const rowProps = ({ item }) => ({ class: { 'ng-open': item.id === open.value } });
</script>

<template>
    <div class="ng-matrix" @keydown.esc="open && close()">
        <div class="ng-filters">
            <v-textarea :model-value="filters.q" label="Filter by subject or session ID (paste a list)" rows="1" auto-grow
                        max-rows="3" hide-details class="ng-grow"
                        @update:model-value="setQuery({ q: $event || undefined })" />
            <label class="ng-select">
                Datatype
                <select :value="filters.mod" @change="setQuery({ mod: $event.target.value || undefined })">
                    <option value="">Any</option>
                    <option v-for="dt in datatypes" :key="dt" :value="dt">Has {{ dt }}</option>
                    <option v-for="dt in datatypes" :key="`-${dt}`" :value="`-${dt}`">Missing {{ dt }}</option>
                </select>
            </label>
            <label class="ng-check">
                <input type="checkbox" :checked="filters.attention"
                       @change="setQuery({ attention: $event.target.checked ? '1' : undefined })">
                Failed or waiting only
            </label>
            <v-btn v-if="filtering" size="small" variant="text" @click="clearFilters">Clear filters</v-btn>
        </div>

        <p v-if="found.missing.length" class="ng-note" role="status">
            Not in this dataset: {{ found.missing.slice(0, 20).join(', ') }}<template v-if="found.missing.length > 20">
                and {{ found.missing.length - 20 }} more</template>
        </p>

        <div class="ng-toolbar">
            <span role="status">{{ rows.length }} of {{ total }} {{ total === 1 ? noun : `${noun}s` }}</span>
            <span v-if="selected.size" role="status">
                {{ selected.size }} selected<template v-if="hidden"> ({{ hidden }} hidden by filters)</template>
            </span>
            <v-btn v-if="visible < rows.length" size="small" variant="text" color="primary" @click="selectAll">
                Select all filtered ({{ rows.length }})
            </v-btn>
            <v-btn v-if="selected.size" size="small" variant="text" @click="selected = new Set()">
                Clear selection
            </v-btn>
            <v-btn v-if="selected.size === 1" size="small" variant="text" color="primary"
                   :to="unitLink([...selected][0])" replace>Run a pipeline…</v-btn>
            <v-btn v-if="canBatch && selected.size !== 1 && batchIds.length" size="small" variant="text"
                   color="primary" @click="batch = true">
                Run a pipeline on {{ selected.size ? `${selected.size} selected` : `all ${rows.length}` }}…
            </v-btn>
            <DownloadLink v-if="selected.size" :href="selection.href" :size="selection.size"
                          label="Download selected" />
            <v-menu v-if="matrix.tools.length" :close-on-content-click="false">
                <template #activator="{ props: menu }">
                    <v-btn v-bind="menu" size="small" variant="text" class="ml-auto">
                        Tool columns ({{ columns.length }} of {{ matrix.tools.length }})
                    </v-btn>
                </template>
                <div class="ng-surface ng-columns">
                    <label v-for="t in matrix.tools" :key="t.id" class="ng-check">
                        <input type="checkbox" :checked="columns.some((c) => c.id === t.id)"
                               @change="showColumn(t.id, $event.target.checked)">
                        {{ toolName(t) }}
                    </label>
                </div>
            </v-menu>
            <v-btn size="small" variant="outlined" color="primary"
                   :disabled="!selected.size && !rows.length" @click="exportTsv">
                Export {{ selected.size ? `${selected.size} selected` : 'session table' }} (TSV)
            </v-btn>
        </div>

        <BatchLaunch v-if="batch" :root-id="matrix.dataset.id" :folder-ids="batchIds" :units="batchUnits" @launched="launched"
                     @close="batch = null" />

        <div class="ng-surface">
            <v-data-table-virtual class="ng-table ng-units" density="compact" fixed-header hover item-value="id"
                                  :headers="headers" :items="rows" :item-height="40" :row-props="rowProps"
                                  :height="rows.length > 12 ? 'max(360px, calc(100vh - 360px))' : undefined"
                                  @click:row="rowClick">
                <template #[`header.select`]><span class="d-sr-only">Select</span></template>
                <template #[`header.subject`]>
                    <button type="button" class="ng-head" @click="sortBy('subject')">
                        Subject
                        <v-icon v-if="sortedBy === 'subject'" :icon="sortDown ? mdiArrowDown : mdiArrowUp" size="14"
                                :aria-label="sortDown ? 'sorted descending' : 'sorted ascending'" />
                    </button>
                </template>
                <template #[`header.session`]>Session</template>
                <template v-for="t in columns" :key="t.id" #[`header.tool-${t.id}`]>
                    <v-menu>
                        <template #activator="{ props: menu }">
                            <button v-bind="menu" type="button" class="ng-head ng-head-tool" :title="toolName(t)">
                                <span class="ng-cut">{{ toolName(t) }}
                                    <v-icon :icon="sortedBy === t.id ? (sortDown ? mdiArrowDown : mdiArrowUp)
                                        : mdiChevronDown" size="14" /></span>
                                <span class="ng-totals">
                                    {{ matrix.totals[t.id].completed }}/{{ total }} completed<template
                                        v-if="matrix.totals[t.id].failed">,
                                        <b class="ng-bad">{{ matrix.totals[t.id].failed }} failed</b></template>
                                </span>
                                <span v-if="filters.status[t.id]" class="ng-filtered">
                                    Only {{ GROUPS[filters.status[t.id]].toLowerCase() }}
                                </span>
                            </button>
                        </template>
                        <v-list density="compact" :aria-label="`${toolName(t)} status`">
                            <v-list-item title="Any status" :active="!filters.status[t.id]"
                                         @click="setQuery({ [`s.${t.id}`]: undefined })" />
                            <v-list-item v-for="(label, key) in GROUPS" :key="key"
                                         :title="`${label} (${matrix.totals[t.id][key]})`"
                                         :active="filters.status[t.id] === key"
                                         @click="setQuery({ [`s.${t.id}`]: key })" />
                            <v-list-item title="Sort by status" @click="sortBy(t.id)" />
                        </v-list>
                    </v-menu>
                </template>

                <template #[`item.select`]="{ item }">
                    <input type="checkbox" class="ng-pick" :checked="selected.has(item.id)"
                           :aria-label="`Select ${item.subject} ${item.session ?? ''}`" @click="select(item.id, $event)">
                </template>
                <template #[`item.subject`]="{ item }">
                    <router-link class="ng-id" :to="unitLink(item.id)" :title="item.subject" replace>
                        {{ item.subject }}
                    </router-link>
                </template>
                <template #[`item.session`]="{ item }">
                    <span class="ng-id" :title="item.session ?? 'No session'">{{ item.session ?? '—' }}</span>
                </template>
                <template v-for="dt in datatypes" :key="dt" #[`item.dt-${dt}`]="{ item }">
                    <span class="ng-cut ng-data" :title="suffixText(item.datatypes[dt])">
                        {{ suffixText(item.datatypes[dt]) || '—' }}
                    </span>
                </template>
                <template v-for="t in columns" :key="t.id" #[`item.tool-${t.id}`]="{ item }">
                    <StatusBadge :state="item.status[t.id]" :tool="t" :detail="lines[lineKey(item, t.id)]"
                                 @pointerenter="explain(item, t.id)" @focus="explain(item, t.id)" />
                </template>
                <template #bottom />
            </v-data-table-virtual>
            <p v-if="!total" class="pa-4">
                No subjects or sessions found. A BIDS dataset needs sub-* folders with data.
            </p>
            <p v-else-if="!rows.length" class="pa-4">No {{ noun }} matches these filters.</p>
        </div>

        <aside v-if="open" class="ng-panel" aria-label="Session details">
            <div class="d-flex align-center">
                <h2 class="ng-id">
                    {{ openUnit ? [openUnit.subject, openUnit.session].filter(Boolean).join(' / ') : 'Not found' }}
                </h2>
                <v-btn :icon="mdiClose" variant="text" size="small" class="ml-auto" aria-label="Close details"
                       @click="close" />
            </div>
            <SessionPanel v-if="openUnit" :key="openUnit.id" :unit="openUnit" :root-id="matrix.dataset.id"
                          :tools="matrix.tools" @changed="emit('changed')" />
            <p v-else>This session is not in this dataset, or you can't read it.</p>
        </aside>
    </div>
</template>
