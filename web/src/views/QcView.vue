<script setup>
/**
 * Insiemi di revisione QC (porting di bids_hive/views/QcSets.js): elenco, apertura della rassegna, creazione da regola
 * BIDS o da batch con anteprima, valutatori, chiusura e scrittura in derivatives/qc. Regole e testi vengono da
 * qcHtml.js, le chiamate da qcApi.js; permessi, casi e cieca sono del server.
 */
import { computed, inject, onMounted, reactive, ref, shallowRef, watch } from 'vue';

import {
    closeSet, createSet, getSet, listBatches, listCases, listDatasets, listSets, resolveLogins, setRaters,
    writeDerivatives,
} from '../../../bids_hive/girder_bids_hive/web_client/views/qcApi.js';
import {
    MAX_OVERLAYS, batchLabel, batchPreviewHtml, buildRule, derivativesText, exportHref, parseLogins, parseReasons,
    previewHtml, reviewHref,
} from '../../../bids_hive/girder_bids_hive/web_client/views/qcHtml.js';
import { pool } from '../api/datasets.js';
import { getApiRoot } from '../api/rest.js';
import { useTask } from '../api/task.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';

const session = inject('session');
const rows = shallowRef(null); // { set, cases, error }
const listing = useTask();
// qcApi rifiuta con {status, message}: qui nella forma che useTask mostra
const run = (task, action, done) => task.run(() => action().catch((e) => {
    throw { status: e.status, responseJSON: { message: e.responseJSON?.message ?? e.message } };
}), done);

const load = () => run(listing, async () => {
    const sets = await listSets();
    const out = sets.map((set) => ({ set, cases: [], error: '' }));
    await pool(out, async (row) => {
        try {
            const [set, cases] = await Promise.all([getSet(row.set.id), listCases(row.set.id)]);
            Object.assign(row, { set, cases });
        } catch (e) {
            row.error = e.message;
        }
    }, 4);
    rows.value = out;
});
onMounted(load);

const done = (cases) => cases.filter((c) => c.myOutcome && !c.myOutcome.stale).length;
const review = (row) => reviewHref(row.set.id, row.cases).replace(/^#/, '/');

// --- gestione (solo il creatore) ---
const managing = ref('');
const managed = computed(() => rows.value?.find((r) => r.set.id === managing.value)?.set);
const logins = ref('');
const manage = useTask();
function open(id) {
    managing.value = id;
    logins.value = '';
    Object.assign(manage, { error: '', done: '' });
}
const saveRaters = () => run(manage, async () => {
    const list = parseLogins(logins.value);
    if (!list.length) throw { message: 'Write at least one login.' };
    const out = await setRaters(managing.value, await resolveLogins(list));
    manage.done = `Raters saved: ${out.raters.length}.`;
});
const close = () => run(manage, async () => {
    await closeSet(managing.value);
    await load();
    manage.done = 'QC review set closed.';
});
const write = () => run(manage, async () => {
    manage.done = derivativesText(await writeDerivatives(managing.value));
});

// --- creazione ---
const creating = ref(false);
const form = reactive({ source: 'rule', batchId: '', rootId: '', base: '', name: '', reasonsText: '', overlays: [] });
let overlayN = 0;
const addOverlay = () => form.overlays.push({ n: ++overlayN, suffix: '', entity: '', pipeline: '', role: 'overlay' });
addOverlay();
const datasets = shallowRef([]);
const batches = shallowRef(null);
const create = useTask();
const preview = shallowRef(null); // { request, html, cases }
let changes = 0; // un'anteprima partita prima di una modifica non vale piu'
watch(() => JSON.stringify({ ...form, name: '' }), () => {
    changes++;
    preview.value = null;
});
function toggleCreate() {
    creating.value = !creating.value;
    if (!creating.value || batches.value) return;
    run(create, async () => {
        [datasets.value, batches.value] = await Promise.all([listDatasets(), listBatches()]);
    });
}

function request() {
    const reasons = parseReasons(form.reasonsText);
    if (form.source === 'batch') {
        if (!form.batchId) return { error: 'Choose a batch.' };
        return reasons.error ? reasons : { batchId: form.batchId, reasons: reasons.reasons };
    }
    if (!form.rootId) return { error: 'Choose a dataset.' };
    const built = buildRule(form);
    if (built.error) return built;
    return reasons.error ? reasons : { rootId: form.rootId, rule: built.rule, reasons: reasons.reasons };
}
const runPreview = () => run(create, async () => {
    const body = request();
    if (body.error) throw { message: body.error };
    const mine = changes;
    const data = await createSet({ ...body, dryRun: true });
    if (mine !== changes) return;
    const html = body.batchId ? batchPreviewHtml(data) : previewHtml(data, form.overlays);
    preview.value = { request: body, html, cases: data.cases.length };
});
const submit = () => run(create, async () => {
    const name = form.name.trim();
    if (!name) throw { message: 'Name: 1 to 100 characters. Do not use patient data.' };
    const out = await createSet({ ...preview.value.request, name, dryRun: false });
    preview.value = null;
    create.done = `QC review set created with ${out.cases} cases.`;
    await load();
});
</script>

<template>
    <div class="ng-line mb-3">
        <h1>Visual QC (alpha)</h1>
        <v-btn size="small" color="primary" class="ml-auto" :aria-expanded="creating" @click="toggleCreate">
            New review set</v-btn>
    </div>
    <p class="ng-secondary mb-3">
        Sets of images to judge one by one. Alpha: the QC features may change.
    </p>
    <TaskStatus :task="listing" />
    <p v-if="!rows && !listing.error" role="status">Loading review sets…</p>
    <p v-else-if="rows && !rows.length" class="ng-surface pa-4 mb-3">
        No review sets yet. Use "New review set" above, then choose a BIDS dataset or one of your batches.
    </p>
    <div v-else-if="rows" class="ng-surface mb-3">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Set</th><th scope="col">Status</th>
                    <th scope="col" class="text-right">Cases</th>
                    <th scope="col" class="text-right" title="Cases you cannot read or that no longer exist">
                        Not visible</th>
                    <th scope="col" class="text-right">My outcomes</th>
                    <th scope="col"><span class="d-sr-only">Actions</span></th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="r in rows" :key="r.set.id">
                    <td>{{ r.set.name }}</td>
                    <td>{{ r.set.status === 'open' ? 'Open' : 'Closed' }}</td>
                    <td v-if="r.error" colspan="4" class="ng-bad">{{ r.error }}</td>
                    <template v-else>
                        <td class="text-right">{{ r.cases.length }}</td>
                        <td class="text-right">{{ r.set.hidden ?? 0 }}</td>
                        <td class="text-right">{{ done(r.cases) }} / {{ r.cases.length }}</td>
                        <td class="text-right text-no-wrap">
                            <v-btn v-if="r.cases.length" size="small" color="primary" :to="review(r)"
                                   :aria-label="`Start review of ${r.set.name}`">Start review</v-btn>
                            <span v-else class="ng-secondary">No readable cases</span>
                            <a class="ml-3" :href="exportHref(getApiRoot(), r.set.id)" download
                               :aria-label="`Export CSV of ${r.set.name}`">Export CSV</a>
                            <v-btn v-if="r.set.creatorId === session.user._id" size="small" variant="text"
                                   :aria-label="`Manage ${r.set.name}`" @click="open(r.set.id)">Manage</v-btn>
                        </td>
                    </template>
                </tr>
            </tbody>
        </v-table>
    </div>

    <section v-if="managed" class="ng-surface pa-4 mb-3" aria-label="Manage review set">
        <div class="ng-line">
            <h2 class="ng-h2">{{ managed.name }}</h2>
            <v-btn size="small" variant="text" class="ml-auto" @click="managing = ''">Close panel</v-btn>
        </div>
        <template v-if="managed.status === 'open'">
            <p>Open: raters can record outcomes, and you see all of them.</p>
            <label class="ng-field ng-narrowform">Raters (logins, one per line)
                <textarea v-model="logins" rows="4" class="ng-input ng-area" />
                <small class="ng-secondary">Replaces the whole list of raters. The server does not return the current
                    list yet.</small>
            </label>
            <div class="ng-buttons">
                <v-btn size="small" variant="outlined" :disabled="manage.busy" @click="saveRaters">Save raters</v-btn>
                <ConfirmButton label="Close set…" confirm="Close set now" :disabled="manage.busy"
                               question="Closing is final: raters can no longer record outcomes and the set cannot be
                                   reopened." @confirmed="close" />
            </div>
        </template>
        <template v-else>
            <p>Closed: outcomes can no longer be recorded.</p>
            <ConfirmButton label="Write to derivatives/qc…" confirm="Write now" :disabled="manage.busy"
                           :question="`This writes qc-${managed.key}_outcomes.tsv and .json to derivatives/qc of the
                               dataset (replaced if present). Whoever can read derivatives/ will see subject labels,
                               sessions and outcomes.`" @confirmed="write" />
        </template>
        <TaskStatus :task="manage" />
    </section>

    <form v-if="creating" class="ng-surface pa-4 ng-form" aria-label="New review set" @submit.prevent="submit">
        <label class="ng-field ng-narrowform">Source
            <select v-model="form.source">
                <option value="rule">From a BIDS rule</option>
                <option value="batch">From a batch</option>
            </select>
        </label>
        <label v-if="form.source === 'batch'" class="ng-field ng-narrowform">Batch
            <select v-model="form.batchId">
                <option value="">Choose a batch…</option>
                <option v-for="b in batches ?? []" :key="b.batch_id" :value="b.batch_id">{{ batchLabel(b) }}</option>
            </select>
            <small class="ng-secondary">{{ batches?.length === 0 ? 'You have no batches yet: run a pipeline on several '
                + 'sessions first.' : 'Layers and reasons come from the approved manifest of the tool.' }}</small>
        </label>
        <template v-else>
            <label class="ng-field ng-narrowform">Dataset
                <select v-model="form.rootId">
                    <option value="">Choose a dataset…</option>
                    <option v-for="d in datasets" :key="d.id" :value="d.id">
                        {{ d.parent ? `${d.name} (${d.parent})` : d.name }}</option>
                </select>
            </label>
            <label class="ng-field ng-narrowform">Base image suffix
                <input v-model="form.base" class="ng-input" maxlength="32" placeholder="T1w">
                <small class="ng-secondary">One base image per session. Overlays are looked up in the same
                    session.</small>
            </label>
            <fieldset>
                <legend>Overlays</legend>
                <div v-for="(o, i) in form.overlays" :key="o.n" class="ng-buttons mb-2">
                    <input v-model="o.suffix" class="ng-input" :aria-label="`Overlay ${o.n} suffix`"
                           placeholder="suffix, e.g. T2w">
                    <input v-model="o.entity" class="ng-input" :aria-label="`Overlay ${o.n} entity`"
                           placeholder="entity, e.g. space=T1w">
                    <input v-model="o.pipeline" class="ng-input" :aria-label="`Overlay ${o.n} pipeline`"
                           placeholder="pipeline, e.g. lstai">
                    <select v-model="o.role" :aria-label="`Overlay ${o.n} role`">
                        <option value="overlay">overlay</option>
                        <option value="labels">labels</option>
                    </select>
                    <v-btn size="small" variant="text" :aria-label="`Remove overlay ${o.n}`"
                           @click="form.overlays.splice(i, 1)">Remove</v-btn>
                </div>
                <v-btn size="small" variant="outlined" :disabled="form.overlays.length >= MAX_OVERLAYS"
                       @click="addOverlay">Add overlay</v-btn>
                <small class="ng-secondary ml-2">Pipeline empty: raw data.</small>
            </fieldset>
        </template>
        <label class="ng-field ng-narrowform">Name
            <input v-model="form.name" class="ng-input" maxlength="100" placeholder="Do not use patient data">
        </label>
        <label class="ng-field ng-narrowform">Extra reasons (one per line, as id: Label)
            <textarea v-model="form.reasonsText" rows="3" class="ng-input ng-area" placeholder="ghosting: Ghosting" />
        </label>
        <div class="ng-buttons">
            <v-btn size="small" variant="outlined" :disabled="create.busy" @click="runPreview">Preview</v-btn>
            <v-btn size="small" color="primary" type="submit" :disabled="create.busy || !preview?.cases">
                Create set</v-btn>
            <span class="ng-secondary">Create is enabled after a preview of the same form.</span>
        </div>
        <!-- markup dei web client: ogni valore del server passa da esc() -->
        <!-- eslint-disable-next-line vue/no-v-html -->
        <div v-if="preview" class="ng-results" v-html="preview.html" />
        <TaskStatus :task="create" />
    </form>
</template>
