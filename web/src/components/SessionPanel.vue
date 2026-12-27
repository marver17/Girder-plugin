<script setup>
import { mdiAlertOutline, mdiDownload } from '@mdi/js';
import { computed, inject, onMounted, reactive, ref, shallowRef, watch } from 'vue';

import { ACTIVE_STATUSES } from '../../../bids_hive/girder_bids_hive/web_client/views/status.js';
import { collectLogs } from '../../../bids_hive/girder_bids_hive/web_client/views/logsHtml.js';
import { folderZip } from '../api/download.js';
import { errorText } from '../api/errors.js';
import { restRequest, getApiRoot } from '../api/rest.js';
import { errorLineOf, fetchItems, fetchResults, itemText, loadSession, logText } from '../api/session.js';
import { day, plural, size } from '../format.js';
import {
    cleanLog, imageMetadata, isImage, kindOf, parameters, problems, safeReport, shortVersion, volumesOf,
} from '../session.js';
import { failureText, GENERIC_ERROR, shortName, toolName } from '../matrix.js';
import { launchTools, resultsHtml } from '../launch.js';
import { nameCounts, suffixCounts } from '../catalog.js';
import { isVolume, viewerLink } from '../viewer.js';
import DownloadLink from './DownloadLink.vue';
import LaunchForm from './LaunchForm.vue';
import StatusBadge from './StatusBadge.vue';
import ToolCatalog from './ToolCatalog.vue';

const props = defineProps({
    unit: { type: Object, required: true },
    rootId: { type: String, required: true },
    tools: { type: Array, required: true },
});
const emit = defineEmits(['changed']);
const session = inject('session');

const groups = shallowRef(null);
// per l'applicabilita': i conteggi della tabella, e dai nomi dei file quali sono `ce-`
const counts = computed(() => ({ ...suffixCounts(props.unit.datatypes),
    ce: nameCounts((groups.value ?? []).flatMap((g) => g.images).map((i) => i.file.name)).ce }));
const filesError = ref('');
async function loadFiles() {
    filesError.value = '';
    try {
        groups.value = await loadSession(props.unit, props.rootId);
    } catch (e) {
        filesError.value = errorText(e);
    }
}

// il download lo fa il browser col cookie di Girder: in streaming e senza token nell'URL
const fileUrl = (id) => `${getApiRoot()}/file/${id}/download`;
const itemUrl = (id) => `${getApiRoot()}/item/${id}/download`;

const facts = ({ file }) => {
    const meta = file.nifti?.meta;
    const list = [];
    if (meta?.dimensions) {
        list.push(meta.dimensions.slice(0, 3).join(' × '));
        list.push(`${meta.pixelSpacing.slice(0, 3).map((v) => +v.toFixed(2)).join(' × ')} mm`);
        list.push(plural(volumesOf(meta), 'volume'));
    }
    list.push(size(file.size));
    return list;
};

// --- derivati e job: indipendenti dai file, un errore qui non nasconde le immagini ---
const results = shallowRef({});
const logs = shallowRef([]);
const derivativesError = ref('');
const listed = reactive({});
const reports = shallowRef([]);
const lines = reactive({}); // per tool fallito: riga di errore del log
// la versione dei risultati mostrati; in mancanza quella del run che li ha scritti
const versionOf = (tool) => {
    const run = logOf(tool);
    return shortVersion(results.value[tool]?.results?.[`${tool}_version`] ?? (run?.shown ?? run)?.tool_version);
};
// "FreeSurfer 8.1.0"; se il numero non si trova resta la stringa intera, che di solito ha gia' il nome
const versionText = (tool) => {
    const version = versionOf(tool.id);
    if (!version) return '';
    return version.toLowerCase().startsWith(shortName(tool).toLowerCase()) ? version : `${shortName(tool)} ${version}`;
};

const ran = computed(() => props.tools.filter((t) => props.unit.status[t.id]));

// --- lancio: regole dei pannelli della UI classica ---
const launch = shallowRef({ tools: [], settings: {} });
async function loadLaunch() {
    const get = (url) => restRequest({ url, error: null });
    const [manifests, settings] = await Promise.all([
        get('bids_hive/tools').catch(() => ({})), get('bids_hive/widget_settings').catch(() => ({}))]);
    launch.value = { tools: launchTools(manifests), settings };
}
const level = computed(() => (props.unit.session ? 'session' : 'subject'));
const hidden = computed(() => launch.value.settings['diadema.panel_modes']?.[level.value] === 'hidden');
const canLaunch = computed(() => launch.value.settings.can_launch !== false && !hidden.value);
const launchOf = (id) => launch.value.tools.find((t) => t.id === id);
// i tool gia' eseguiti, piu' quello appena scelto dal catalogo
const choosing = ref(false);
const chosen = ref('');
const picks = ref(0); // ogni scelta dal catalogo apre il modulo, anche se il tool e' lo stesso
const listedTools = computed(() => {
    const out = props.tools.filter((t) => props.unit.status[t.id] || t.id === chosen.value);
    const extra = launchOf(chosen.value);
    if (extra && !props.tools.some((t) => t.id === extra.id)) out.push({ id: extra.id, title: extra.label });
    return out;
});
function choose(id) {
    chosen.value = id;
    picks.value++;
    choosing.value = false;
}
const html = (tool, results) => resultsHtml(launchOf(tool) ?? { id: tool, label: tool, params: [] }, results,
    launch.value.settings);
const imageResults = (image) => Object.entries(image.file.results ?? {})
    .map(([tool, state]) => [tool, html(tool, state.results)]).filter(([, text]) => text);

// --- job in corso: avanzamento, motivo dell'attesa e log si rileggono a ogni aggiornamento della tabella ---
const progress = reactive({});
async function followJobs() {
    for (const t of props.tools) {
        const state = props.unit.status[t.id];
        const jobId = results.value[t.id]?.job_id;
        // in annullamento l'ultimo "running · 20%" del job non vale piu'
        if (!ACTIVE_STATUSES.includes(state?.status) || state.status === 'cancelling' || !jobId) {
            delete progress[t.id];
            continue;
        }
        // il job lo legge solo chi l'ha lanciato o un admin
        const job = await restRequest({ url: `job/${jobId}`, error: null }).catch(() => null);
        const p = job?.progress;
        progress[t.id] = p ? [p.message, p.total ? `${Math.round((100 * p.current) / p.total)}%` : '']
            .filter(Boolean).join(' · ') : '';
        if (log[t.id] && job) log[t.id] = { text: cleanLog((job.log ?? []).join('')) || 'Nothing logged yet.' };
    }
}
const statuses = computed(() => JSON.stringify(Object.entries(props.unit.status).map(([k, v]) => [k, v.status])));
async function refresh(changed) {
    if (changed) {
        // gli elenchi aperti sono del run di prima
        Object.keys(listed).forEach((tool) => delete listed[tool]);
        await loadDerivatives();
        loadFiles().then(loadReports);
    }
    followJobs();
}
let seen = null;
watch(() => props.unit, () => {
    const changed = statuses.value !== seen;
    seen = statuses.value;
    refresh(changed);
});
const derivativeIds = (tool) => results.value[tool]?.results?.derivative_item_ids ?? [];
const logOf = (tool) => logs.value.find((e) => e.tool === tool);

async function loadDerivatives() {
    derivativesError.value = '';
    const get = (url, data) => restRequest({ url, data, error: null });
    const user = session.user && { id: session.user._id, admin: session.user.admin };
    try {
        const [found, entries] = await Promise.all([
            fetchResults(props.unit.id), collectLogs(get, 'folder', props.unit.id, user)]);
        results.value = found.diadema;
        logs.value = entries;
        for (const entry of entries) {
            if (props.unit.status[entry.tool]?.status !== 'error') continue;
            errorLineOf(entry).then((line) => {
                lines[entry.tool] = line;
            }, () => {});
        }
    } catch (e) {
        derivativesError.value = errorText(e);
    }
}

// il report di MRIQC e' il primo derivato di ogni immagine (hive_worker/mriqc.py)
async function loadReports() {
    const ids = (groups.value ?? []).flatMap((g) => g.images)
        .map((i) => i.file.results?.mriqc?.derivative_item_ids?.[0]).filter(Boolean);
    reports.value = (await fetchItems(ids)).filter((i) => i.name.endsWith('.html'));
}

async function showFiles(tool) {
    listed[tool] = await fetchItems(derivativeIds(tool));
}

const report = ref(null); // { name, html, error }
const dialog = ref(null);
async function openReport(item) {
    report.value = { name: item.name, html: '' };
    dialog.value.showModal();
    try {
        report.value = { name: item.name, html: safeReport(await itemText(item.id)) };
    } catch (e) {
        report.value = { name: item.name, error: errorText(e) };
    }
}

const log = reactive({}); // per tool: { text } | { error } | { loading }
async function toggleLog(tool) {
    if (log[tool]) {
        delete log[tool];
        return;
    }
    log[tool] = { loading: true };
    const entry = logOf(tool);
    try {
        const text = cleanLog(await logText(entry));
        const running = ACTIVE_STATUSES.includes(props.unit.status[tool]?.status);
        log[tool] = { text: text || (running ? 'Nothing logged yet.'
            : 'No log was saved for this run, or you can’t read it.') };
    } catch (e) {
        log[tool] = { error: errorText(e) };
    }
}

onMounted(() => {
    seen = statuses.value;
    loadLaunch();
    loadFiles().then(loadReports);
    loadDerivatives().then(followJobs);
});
</script>

<template>
    <p class="ng-buttons">
        <span class="ng-secondary">{{ size(unit.sizeBytes) }}</span>
        <DownloadLink :href="folderZip(unit.id)" :size="unit.sizeBytes ?? null"
                      :label="unit.session ? 'Download session' : 'Download subject'" />
    </p>

    <template v-if="filesError">
        <v-alert type="error" class="mb-2" role="alert">{{ filesError }}</v-alert>
        <v-btn size="small" @click="loadFiles">Try again</v-btn>
    </template>
    <v-skeleton-loader v-else-if="!groups" type="list-item-two-line@4" aria-label="Loading files" />
    <p v-else-if="!groups.length">No files you can read in this session.</p>
    <section v-for="g in groups ?? []" :key="g.datatype" class="ng-group-files">
        <h3>{{ g.datatype }}</h3>
        <article v-for="image in g.images" :key="image.file.id" class="ng-image">
            <p class="ng-id ng-file"><router-link :to="`/item/${image.file.itemId}`">{{ image.file.name }}</router-link></p>
            <ul class="ng-facts">
                <li v-for="fact in facts(image)" :key="fact">{{ fact }}</li>
            </ul>
            <dl v-if="image.datatype !== 'other'" class="ng-params">
                <template v-for="[label, value] in parameters(image, image.content)" :key="label">
                    <dt>{{ label }}</dt>
                    <dd>{{ value }}</dd>
                </template>
            </dl>
            <details class="ng-meta">
                <summary>Image metadata</summary>
                <template v-for="[title, rows] in imageMetadata(image, image.content?.sidecar)" :key="title">
                    <h4>{{ title }}</h4>
                    <dl class="ng-params">
                        <template v-for="[label, value] in rows" :key="label">
                            <dt>{{ label }}</dt>
                            <dd>{{ value }}</dd>
                        </template>
                    </dl>
                </template>
            </details>
            <ul v-if="problems(image, image.content).length" class="ng-problems">
                <li v-for="text in problems(image, image.content)" :key="text">
                    <v-icon :icon="mdiAlertOutline" size="16" />{{ text }}
                </li>
            </ul>
            <!-- markup della UI classica: ogni valore dei risultati passa da esc() -->
            <!-- eslint-disable-next-line vue/no-v-html -->
            <div v-for="[tool, text] in imageResults(image)" :key="tool" class="ng-results" v-html="text" />
            <div class="ng-buttons">
                <v-btn size="small" variant="outlined" :to="viewerLink(image.file.itemId)"
                       :aria-label="`Open ${image.file.name} in viewer`">Open in viewer</v-btn>
                <a class="ng-download" :href="fileUrl(image.file.id)" download
                   :aria-label="`Download ${image.file.name}`">
                    <v-icon :icon="mdiDownload" size="16" />Download</a>
            </div>
            <ul class="ng-sidecars">
                <li v-for="s in image.sidecars" :key="s.id">
                    <span class="ng-id">{{ s.name }}</span>
                    <a :href="fileUrl(s.id)" download :aria-label="`Download ${s.name}`">
                        <v-icon :icon="mdiDownload" size="16" /></a>
                </li>
                <li v-for="s in image.inherited" :key="s.id">
                    <span><span class="ng-id">{{ s.name }}</span> (inherited {{ kindOf(s.name) }})</span>
                    <a :href="fileUrl(s.id)" download :aria-label="`Download ${s.name}`">
                        <v-icon :icon="mdiDownload" size="16" /></a>
                </li>
            </ul>
        </article>
        <ul v-if="g.others.length" class="ng-sidecars">
            <li v-for="f in g.others" :key="f.id">
                <span class="ng-id">{{ f.name }}</span>
                <span v-if="!isImage(f.name)" class="ng-secondary">{{ size(f.size) }}</span>
                <a :href="fileUrl(f.id)" download :aria-label="`Download ${f.name}`">
                    <v-icon :icon="mdiDownload" size="16" /></a>
            </li>
        </ul>
    </section>

    <section class="ng-group-files">
        <h3>Processing (pipelines)</h3>
        <v-alert v-if="derivativesError" type="error" class="mb-2" role="alert">{{ derivativesError }}</v-alert>
        <p v-if="!ran.length">No pipeline has run on this session.</p>
        <p v-if="canLaunch">
            <v-btn size="small" variant="outlined" color="primary" @click="choosing = true">Run a tool</v-btn>
        </p>
        <ToolCatalog v-if="choosing" :tools="launch.tools" :units="[counts]" only-applicable
                     @pick="choose" @close="choosing = false" />
        <p v-if="launch.settings.can_launch === false" class="ng-secondary">
            Running tools is restricted to users enabled by the administrator.
        </p>
        <article v-for="t in listedTools" :key="t.id" class="ng-image" :aria-label="toolName(t)">
            <p class="ng-tool"><b>{{ toolName(t) }}</b><StatusBadge :state="unit.status[t.id]" />
                <template v-if="unit.status[t.id]">
                    <span class="ng-secondary">{{ day(unit.status[t.id].updated) }}</span>
                    <span v-if="versionOf(t.id)" class="ng-secondary">{{ versionText(t) }}</span>
                </template></p>
            <p v-if="progress[t.id]" role="status">{{ progress[t.id] }}</p>
            <LaunchForm v-if="canLaunch && launchOf(t.id)" :unit-id="unit.id" :tool="launchOf(t.id)"
                        :name="toolName(t)" :status="unit.status[t.id]?.status ?? ''" :job-id="results[t.id]?.job_id ?? ''"
                        :open-request="t.id === chosen ? picks : 0"
                        @changed="emit('changed')" @stale="loadDerivatives" />
            <p v-if="unit.status[t.id]?.status === 'error'" class="ng-bad ng-errline">
                {{ failureText(t, unit.status[t.id].message, lines[t.id]) }}</p>
            <p v-else-if="unit.status[t.id]?.message && unit.status[t.id].message !== GENERIC_ERROR" class="ng-bad">
                {{ unit.status[t.id].message }}</p>
            <p v-if="unit.status[t.id]?.status === 'cancelled' && (derivativeIds(t.id).length || logOf(t.id))"
               class="ng-note">
                This run was cancelled. Any output files of this pipeline are not validated results of this run: they may be
                partial, or left from an earlier run.
            </p>
            <ul v-if="t.id === 'mriqc' && reports.length" class="ng-sidecars">
                <li v-for="r in reports" :key="r.id">
                    <span class="ng-id">{{ r.path }}</span>
                    <button type="button" class="ng-link" :aria-label="`Open report ${r.name}`"
                            @click="openReport(r)">Open report</button>
                    <a :href="itemUrl(r.id)" download :aria-label="`Download ${r.name}`">
                        <v-icon :icon="mdiDownload" size="16" /></a>
                </li>
            </ul>
            <div class="ng-buttons">
                <v-btn v-if="derivativeIds(t.id).length && !listed[t.id]" size="small" variant="text"
                       color="primary" @click="showFiles(t.id)">
                    Show output files ({{ derivativeIds(t.id).length }})
                </v-btn>
                <v-btn v-if="logOf(t.id)" size="small" variant="text" color="primary"
                       :aria-expanded="!!log[t.id]" @click="toggleLog(t.id)">
                    {{ log[t.id] ? 'Hide log' : 'Show log' }}
                </v-btn>
            </div>
            <ul v-if="listed[t.id]" class="ng-sidecars">
                <li v-for="f in listed[t.id]" :key="f.id">
                    <span class="ng-id">{{ f.path }}</span>
                    <router-link v-if="isVolume(f.name)" :to="viewerLink(f.id)"
                                 :aria-label="`Open ${f.name} in viewer`">Open in viewer</router-link>
                    <a :href="itemUrl(f.id)" download :aria-label="`Download ${f.name}`">
                        <v-icon :icon="mdiDownload" size="16" /></a>
                </li>
                <li v-if="derivativeIds(t.id).length > 50">Only the first 50 output files are listed.</li>
            </ul>
            <template v-if="log[t.id]">
                <p v-if="log[t.id].loading" role="status">Loading the log…</p>
                <v-alert v-else-if="log[t.id].error" type="error" role="alert">{{ log[t.id].error }}</v-alert>
                <pre v-else class="ng-log" tabindex="0" :aria-label="`${toolName(t)} log`">{{ log[t.id].text }}</pre>
            </template>
        </article>
    </section>

    <dialog ref="dialog" class="ng-report" :aria-label="report?.name" @keydown.esc.stop @close="report = null">
        <div class="ng-buttons">
            <span class="ng-id">{{ report?.name }}</span>
            <v-btn size="small" variant="outlined" class="ml-auto" @click="dialog.close()">Close report</v-btn>
        </div>
        <v-alert v-if="report?.error" type="error" role="alert">{{ report.error }}</v-alert>
        <p v-else-if="!report?.html" role="status">Loading the report…</p>
        <!-- nessuno script e origine separata: il report e' un file caricato, non e' codice nostro -->
        <iframe v-else :srcdoc="report.html" sandbox="" title="MRIQC report" />
    </dialog>
</template>
