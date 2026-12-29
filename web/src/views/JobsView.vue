<script setup>
import { computed, inject, reactive, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { pool } from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import CancelJob from '../components/CancelJob.vue';
import StatusBadge from '../components/StatusBadge.vue';
import { day } from '../format.js';
import {
    MASK_KEY, duration, giveUp, isActive, isSystem, jobState, placeOf, sessionLink, titleLabel, titleWithoutLabel, toolOfType,
} from '../jobs.js';
import { toolName } from '../matrix.js';
import { usePoll } from '../poll.js';

const route = useRoute();
const router = useRouter();
const session = inject('session');
const userId = route.params.id ?? session.user._id; // `#/jobs` = i propri
// job/all e' di ogni utente autenticato, filtrato dal server per permessi; il menu lo mostra agli amministratori
const everyone = route.name === 'allJobs';
const byWhom = everyone && session.user.admin;
// shortcut: i filtri agiscono sui job caricati (200 per volta); filtrare sul server se non basta
const PAGE = 200;
const limit = ref(PAGE);
const jobs = shallowRef(null);
const error = ref('');

let failures = 0;
const stopped = ref(false);
// chi ha lanciato: `userId` del job (Girder lo da' agli amministratori), i login letti una volta sola
const logins = shallowRef({});
if (byWhom) {
    restRequest({ url: 'user', data: { limit: 0 }, error: null }).then((users) => {
        logins.value = Object.fromEntries(users.map((u) => [u._id, u.login]));
    }, () => {}); // senza, resta il link
}

// dataset e sessione dalla cartella del job: una lettura per sessione, quelle non leggibili restano vuote
const places = reactive({}); // link della sessione -> { dataset, unit } | null
async function locate(list) {
    const wanted = [...new Set(list.map(sessionLink).filter((l) => l && !(l in places)))];
    wanted.forEach((link) => {
        places[link] = null;
    });
    await pool(wanted, async (link) => {
        const get = (url) => restRequest({ url, error: null });
        try {
            const [folder, path] = await Promise.all([get(link.slice(1)), get(`${link.slice(1)}/rootpath`)]);
            places[link] = placeOf([...path.map((p) => p.object), folder]);
        } catch (e) {
            // resta il titolo del job; se l'errore e' passeggero si ritenta al giro dopo
            // 400/404: la cartella non c'e' piu' (401/403: c'e', ma non si legge)
            if ([400, 404].includes(e.status)) places[link] = { gone: true };
            else if (![401, 403].includes(e.status)) delete places[link];
        }
    }, 4);
}

const refresh = usePoll(async () => {
    try {
        jobs.value = await restRequest({ url: everyone ? 'job/all' : 'job', error: null,
            data: { ...(!everyone && { userId }), limit: limit.value, sort: 'created', sortdir: -1 } });
        error.value = '';
        failures = 0;
        stopped.value = false;
        locate(jobs.value);
    } catch (e) {
        error.value = errorText(e);
        stopped.value = giveUp(e.status, ++failures);
        return !stopped.value;
    }
    return jobs.value.some(isActive);
});
const retry = () => {
    failures = 0;
    refresh();
};
const more = () => {
    limit.value += PAGE;
    refresh();
};

// filtri nell'URL (solo id e stati); la maschera delle etichette resta nel browser
const query = (name) => computed({
    get: () => route.query[name] ?? '',
    set: (v) => router.replace({ query: { ...route.query, [name]: v || undefined } }),
});
const dataset = query('dataset');
const tool = query('tool');
const status = query('status');
const system = query('system');
const masked = ref(localStorage.getItem(MASK_KEY) === '1');
watch(masked, (on) => localStorage.setItem(MASK_KEY, on ? '1' : '0'));

const rows = computed(() => (jobs.value ?? []).map((job) => {
    const link = sessionLink(job);
    const place = link ? places[link] : null;
    return { job, link, system: isSystem(job), tool: isSystem(job) ? '' : toolOfType(job.type).id,
        dataset: place?.dataset, gone: place?.gone, unit: place?.unit ?? titleLabel(job), state: jobState(job) };
}));
const listed = computed(() => rows.value.filter((r) => system.value || !r.system));
const shown = computed(() => listed.value.filter((r) => (!dataset.value || r.dataset?._id === dataset.value)
    && (!tool.value || r.tool === tool.value) && (!status.value || r.state.status === status.value)));
const options = (pick) => [...new Map(listed.value.map(pick).filter(Boolean))].sort((a, b) => a[1].localeCompare(b[1]));
const datasets = computed(() => options((r) => r.dataset && [r.dataset._id, r.dataset.name]));
const tools = computed(() => options((r) => r.tool && [r.tool, toolName(toolOfType(r.job.type))]));
const STATES = { queued: 'Queued', running: 'Running', cancelling: 'Cancelling', completed: 'Completed',
    error: 'Failed', cancelled: 'Cancelled' };
const hidden = computed(() => rows.value.length - listed.value.length);
const title = (job) => (masked.value ? titleWithoutLabel(job) : job.title);
</script>

<template>
    <h1 class="mb-3">{{ everyone ? 'All jobs' : userId === session.user._id ? 'Your jobs' : 'Jobs' }}</h1>
    <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
    <v-btn v-if="stopped" size="small" class="mb-3" @click="retry">Try again</v-btn>
    <p v-if="!jobs && !error" role="status">Loading jobs…</p>
    <template v-else-if="jobs">
        <div class="ng-filters">
            <label class="ng-select">Dataset
                <select v-model="dataset">
                    <option value="">All datasets</option>
                    <option v-for="[id, name] in datasets" :key="id" :value="id">{{ name }}</option>
                </select>
            </label>
            <label class="ng-select">Pipeline
                <select v-model="tool">
                    <option value="">All pipelines</option>
                    <option v-for="[id, name] in tools" :key="id" :value="id">{{ name }}</option>
                </select>
            </label>
            <label class="ng-select">Status
                <select v-model="status">
                    <option value="">Any status</option>
                    <option v-for="(name, key) in STATES" :key="key" :value="key">{{ name }}</option>
                </select>
            </label>
            <label class="ng-check">
                <input type="checkbox" :checked="!!system" @change="system = $event.target.checked ? '1' : ''">
                Show system jobs
            </label>
            <label class="ng-check"><input v-model="masked" type="checkbox"> Mask subject and session</label>
        </div>
        <p class="ng-secondary mb-2" role="status">
            {{ shown.length }} of {{ listed.length }} jobs<template v-if="hidden">, {{ hidden }} system jobs hidden</template>
        </p>
        <p v-if="!jobs.length" class="ng-surface pa-4">
            No jobs yet. Run a pipeline from a session of a dataset.
        </p>
        <p v-else-if="!shown.length" class="ng-surface pa-4">No job matches these filters.</p>
        <div v-else class="ng-surface">
            <v-table class="ng-table" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Job</th>
                        <th scope="col">Dataset</th>
                        <th scope="col">Session</th>
                        <th v-if="byWhom" scope="col">Launched by</th>
                        <th scope="col">Pipeline</th>
                        <th scope="col">Status</th>
                        <th scope="col">Created</th>
                        <th scope="col">Duration</th>
                        <th scope="col"><span class="d-sr-only">Actions</span></th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="{ job: j, ...r } in shown" :key="j._id">
                        <td><router-link :to="`/job/${j._id}`">{{ title(j) }}</router-link></td>
                        <td>
                            <router-link v-if="r.dataset" :to="`/folder/${r.dataset._id}`">{{ r.dataset.name
                            }}</router-link>
                            <template v-else>{{ r.gone ? 'Deleted dataset or session' : '—' }}</template>
                        </td>
                        <td class="ng-id">
                            <router-link v-if="r.link && !r.gone" :to="r.link">{{
                                masked ? 'Session folder' : r.unit || 'Session folder' }}</router-link>
                            <template v-else>{{ (masked ? '' : r.unit) || (r.gone ? 'Deleted session' : '—') }}</template>
                        </td>
                        <td v-if="byWhom">
                            <router-link v-if="j.userId" :to="`/user/${j.userId}`">{{
                                logins[j.userId] ?? 'User' }}</router-link>
                        </td>
                        <td>{{ r.tool ? toolName(toolOfType(j.type)) : j.type }}</td>
                        <td>
                            <StatusBadge :state="r.state" />
                            <div v-if="r.state.message" class="ng-secondary">{{ r.state.message }}</div>
                        </td>
                        <td class="text-no-wrap">{{ day(j.created) }}</td>
                        <td class="text-no-wrap">{{ duration(j) || '—' }}</td>
                        <td><CancelJob v-if="isActive(j)" :job="{ ...j, title: masked ? `${title(j)} (job ${j._id.slice(-6)})` : j.title }" @done="refresh" /></td>
                    </tr>
                </tbody>
            </v-table>
        </div>
    </template>
    <v-btn v-if="jobs?.length === limit" class="mt-3" @click="more">Show more</v-btn>
</template>
