<script setup>
/**
 * Lancio di una pipeline su piu' sessioni di UN dataset (matrice o coorte): parametri comuni dal manifest, dry-run,
 * conferma nella pagina, esito. Una sola POST batch/run con tutte le sessioni; permessi e validazione sono del server.
 */
import { computed, onMounted, reactive, ref, shallowRef, watch } from 'vue';

import { variantFormValues } from '../../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { batchParams, pickTargets, runCount, toPayload } from '../batch.js';
import { defaults, launchTools, planText, requestParams } from '../launch.js';
import { toolName } from '../matrix.js';
import { plural } from '../format.js';
import ParamFields from './ParamFields.vue';

const props = defineProps({
    rootId: { type: String, required: true },
    folderIds: { type: Array, required: true }, // cartelle delle sessioni scelte
    preset: { type: String, default: '' }, // id del tool gia' scelto (coorte)
});
const emit = defineEmits(['launched', 'close']);

const get = (url, data) => restRequest({ url, data, error: null });
const post = (id, body) => restRequest({ url: `bids_hive/batch/run/${id}`, method: 'POST', error: null,
    contentType: 'application/json', data: JSON.stringify(body) });
const asName = (t) => toolName({ id: t.id, title: t.label });

const tools = shallowRef(null); // null finche' non si conoscono
const toolId = ref('');
const tool = computed(() => tools.value?.find((t) => t.id === toolId.value));
const found = shallowRef(null); // risposta di batch/targets
const picked = computed(() => found.value && pickTargets(found.value.targets, props.folderIds));
const tooMany = computed(() => picked.value && picked.value.free.length > found.value.max_targets);
const summary = computed(() => [
    `${plural(picked.value.free.length, 'session')} to launch (limit ${found.value.max_targets} per batch).`,
    picked.value.active && `${picked.value.active} already queued or running, left out.`,
    picked.value.missing && `${picked.value.missing} without images you can process, left out.`,
].filter(Boolean).join(' '));
const form = reactive({});
const skipCompleted = ref(true);
const force = ref(false);
const error = ref('');
const asking = ref(null); // { text, count, toolId, body }: la POST usa solo questi, quelli del dry-run
const report = ref(null);
const launched = ref(''); // il riepilogo confermato, resta sotto l'esito
const busy = ref(false);
let prefilled;
let seq = 0;
let changes = 0; // cambi di tool, selezione o modulo: un dry-run partito prima si scarta

async function attempt(action) {
    busy.value = true;
    error.value = '';
    try {
        await action();
    } catch (e) {
        error.value = errorText(e);
    } finally {
        busy.value = false;
    }
}

onMounted(() => attempt(async () => {
    const manifests = await get('bids_hive/tools');
    tools.value = launchTools(manifests).filter((t) => !t.unavailable);
    toolId.value = tools.value.find((t) => t.id === props.preset)?.id ?? tools.value[0]?.id ?? '';
}));

watch(toolId, async (id) => {
    const mine = ++seq;
    Object.keys(form).forEach((k) => delete form[k]);
    if (tool.value) Object.assign(form, defaults(tool.value));
    prefilled = undefined;
    found.value = null;
    report.value = null;
    launched.value = '';
    error.value = '';
    if (!id) return;
    try {
        const out = await get('bids_hive/batch/targets', { folderId: props.rootId, toolId: id });
        if (mine === seq) found.value = out;
    } catch (e) {
        if (mine === seq) error.value = errorText(e);
    }
});
watch([toolId, () => props.folderIds.join(), () => JSON.stringify(form), force, skipCompleted], () => {
    changes++;
    asking.value = null;
});

const body = (params) => ({ rootFolderId: props.rootId, params, targets: picked.value.free.map(toPayload),
    force: force.value, skipCompleted: skipCompleted.value });

// nome di una variante che esiste gia': il modulo mostra i suoi parametri
async function variantChanged() {
    const { variant } = form;
    prefilled = undefined;
    if (!variant) return;
    try {
        const plan = await post(toolId.value, { ...body({ variant }), dryRun: true });
        if (!plan.variantExists || form.variant !== variant) return;
        Object.assign(form, variantFormValues(tool.value, plan.parameters));
        prefilled = variant;
    } catch {
        // il nome non valido lo dira' il lancio
    }
}

const review = () => attempt(async () => {
    const mine = changes;
    const id = toolId.value;
    const params = requestParams(tool.value, { ...form }, null, prefilled);
    delete params.participantLabel;
    const request = body(params);
    let plan;
    try {
        plan = await post(id, { ...request, dryRun: true });
    } catch (e) {
        if (mine === changes) throw e;
    }
    if (mine !== changes) return;
    if (plan.targets.some((t) => t.code === 'results_exist')) request.replace = true;
    const count = runCount(plan);
    asking.value = { text: `${plural(count, 'session')} to launch.\n${
        planText(tool.value, plan, plan.targets, params.variant)}`, count, toolId: id, body: request };
});
const confirm = () => {
    const { toolId: id, body: request, text } = asking.value;
    launched.value = text.replace(/\n\n(Run\?|Run anyway\?|Overwrite them\?)$/, '');
    asking.value = null;
    attempt(async () => {
        report.value = await post(id, request);
        emit('launched', report.value.batch_id);
    });
};
const outcomes = computed(() => report.value?.targets.filter((t) => t.dispatch !== 'queued') ?? []);
</script>

<template>
    <section class="ng-surface pa-4 mb-3" aria-label="Run a pipeline on several sessions">
        <div class="ng-line">
            <h2 class="ng-h2">Run a pipeline on {{ plural(folderIds.length, 'session') }}</h2>
            <v-btn size="small" variant="text" class="ml-auto" @click="emit('close')">Close</v-btn>
        </div>
        <v-alert v-if="error" type="error" class="my-2" role="alert">{{ error }}</v-alert>

        <template v-if="report">
            <p role="status">
                <b>{{ report.queued }}</b> {{ report.queued === 1 ? 'job' : 'jobs' }} queued<template
                    v-if="report.skipped">, {{ report.skipped }} skipped</template><template
                    v-if="report.failed">, {{ report.failed }} failed to start</template>.
            </p>
            <pre class="ng-plan" aria-label="What was launched">{{ launched }}</pre>
            <v-table v-if="outcomes.length" class="ng-table" density="compact">
                <thead><tr><th scope="col">Session</th><th scope="col">Outcome</th><th scope="col">Reason</th></tr></thead>
                <tbody>
                    <tr v-for="t in outcomes" :key="t.folderId">
                        <td class="ng-id">{{ t.path || t.folderId }}</td>
                        <td>{{ t.dispatch === 'failed' ? 'Failed to start' : 'Skipped' }}</td>
                        <td>{{ t.message }}</td>
                    </tr>
                </tbody>
            </v-table>
        </template>

        <form v-else class="ng-form" @submit.prevent="review">
            <label class="ng-field">
                Pipeline
                <select v-model="toolId">
                    <option v-for="t in tools ?? []" :key="t.id" :value="t.id">{{ asName(t) }}</option>
                </select>
            </label>
            <p v-if="tools && !tools.length" role="status">No pipeline available.</p>
            <p v-else-if="!found && !error" role="status">Looking for sessions…</p>
            <template v-else-if="found">
                <v-alert v-if="found.warnings.length" type="warning" class="mb-1">
                    <div v-for="w in found.warnings" :key="w">{{ w }}</div>
                </v-alert>
                <p role="status">{{ summary }}</p>
                <p v-if="tooMany" class="ng-bad" role="alert">
                    At most {{ found.max_targets }} sessions per batch. Narrow the selection or the filters.
                </p>
                <ParamFields v-if="tool" :params="batchParams(tool)" :form="form" @variant="variantChanged" />
                <label class="ng-check"><input v-model="skipCompleted" type="checkbox">
                    Skip sessions already completed</label>
                <label class="ng-check"><input v-model="force" type="checkbox">
                    Force a re-run (ignore existing jobs)</label>
                <div class="ng-buttons">
                    <v-btn size="small" color="primary" type="submit"
                           :disabled="busy || tooMany || !picked.free.length">Review and run</v-btn>
                </div>
            </template>
        </form>

        <div v-if="asking" class="ng-surface pa-3 my-2" role="alertdialog" aria-label="Confirm">
            <pre class="ng-plan">{{ asking.text }}</pre>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" :disabled="!asking.count" @click="confirm">Confirm run</v-btn>
                <v-btn size="small" variant="text" @click="asking = null">Back</v-btn>
            </div>
        </div>
    </section>
</template>
