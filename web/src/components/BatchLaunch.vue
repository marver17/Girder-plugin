<script setup>
/**
 * Lancio di una pipeline su piu' sessioni di UN dataset (matrice o coorte): parametri comuni dal manifest, dry-run,
 * conferma nella pagina, esito. Una sola POST batch/run con tutte le sessioni; permessi e validazione sono del server.
 */
import { computed, nextTick, onMounted, reactive, ref, shallowRef, watch } from 'vue';

import { variantFormValues } from '../../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { batchParams, pickTargets, runCount, toPayload } from '../batch.js';
import { cliCommand, defaults, inputLines, launchTools, planText, requestParams } from '../launch.js';
import { commandName, unitCounts } from '../catalog.js';
import { plural } from '../format.js';
import CliCommand from './CliCommand.vue';
import ParamFields from './ParamFields.vue';
import SelectionChoice from './SelectionChoice.vue';
import ToolCatalog from './ToolCatalog.vue';

const props = defineProps({
    rootId: { type: String, required: true },
    folderIds: { type: Array, required: true }, // cartelle delle sessioni scelte
    preset: { type: String, default: '' }, // id del tool gia' scelto (coorte)
    units: { type: Array, default: null }, // le unita' scelte (matrice), per dire cosa e' applicabile
});
const emit = defineEmits(['launched', 'close']);

const get = (url, data) => restRequest({ url, data, error: null });
const post = (id, body) => restRequest({ url: `bids_hive/batch/run/${id}`, method: 'POST', error: null,
    contentType: 'application/json', data: JSON.stringify(body) });

const tools = shallowRef(null); // null finche' non si conoscono
const toolId = ref('');
const tool = computed(() => tools.value?.find((t) => t.id === toolId.value));
const choosing = ref(false);
const counts = computed(() => props.units?.map(unitCounts) ?? null);
const found = shallowRef(null); // risposta di batch/targets
const picked = computed(() => found.value && pickTargets(found.value.targets, props.folderIds));
const tooMany = computed(() => picked.value && picked.value.free.length > found.value.max_targets);
const summary = computed(() => [
    // quante partono davvero lo dice il dry-run
    `${plural(picked.value.free.length, 'session')} selected (limit ${found.value.max_targets} per batch).`,
    picked.value.active && `${picked.value.active} already queued or running, left out.`,
    picked.value.missing && `${picked.value.missing} without images you can process, left out.`,
].filter(Boolean).join(' '));
const form = reactive({});
const skipCompleted = ref(true);
const force = ref(false);
const error = ref('');
const asking = ref(null); // { text, count, toolId, body }: la POST usa solo questi, quelli del dry-run
const report = ref(null);
const ambiguous = shallowRef([]); // sessioni con piu' immagini per lo stesso ingresso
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
    tools.value = launchTools(manifests);
    toolId.value = tools.value.find((t) => t.id === props.preset && !t.unavailable)?.id ?? '';
    choosing.value = !toolId.value;
}));

watch(toolId, async (id) => {
    const mine = ++seq;
    Object.keys(form).forEach((k) => delete form[k]);
    if (tool.value) Object.assign(form, defaults(tool.value));
    prefilled = undefined;
    found.value = null;
    report.value = null;
    ambiguous.value = [];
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

const formElement = ref(null);
async function choose(id) {
    toolId.value = id;
    choosing.value = false;
    await nextTick();
    formElement.value?.focus();
}
// altre sessioni: la regola scelta per quelle di prima non vale piu'
watch(() => props.folderIds.join(), () => {
    form.selection = '';
    ambiguous.value = [];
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
    const several = plan.targets.filter((t) => t.code === 'ambiguous')
        .flatMap((t) => t.ambiguous.map((a) => ({ ...a, session: t.path || t.folderId })));
    // risolte tutte con una regola: il riquadro resta, per poterla togliere
    if (several.length || !params.selection) ambiguous.value = several;
    // un motivo uguale per tutte: i nomi dei file stanno nel riquadro della scelta
    const targets = plan.targets.map((t) => (t.code === 'ambiguous'
        ? { ...t, message: 'several images fit one input' } : t));
    const starting = plan.targets.filter((t) => t.dispatch === 'would_queue' || t.code === 'results_exist');
    // le sessioni che partono le elenca gia' confirmText; qui le immagini di ciascuna
    const inputs = starting.map((t) => `  ${t.path || t.folderId}: ${inputLines(tool.value, t).join('; ')}`)
        .filter((line) => !line.endsWith(': '));
    const rows = inputs.length > 10 ? [...inputs.slice(0, 10), `  +${inputs.length - 10} more`] : inputs;
    // tutto il dataset in un comando solo, altrimenti uno per sessione
    const whole = starting.length === found.value.targets.length;
    asking.value = { text: [`${plural(count, 'session')} to launch.`,
        rows.length ? `Inputs:\n${rows.join('\n')}` : '',
        planText(tool.value, plan, targets, params.variant, params.selection)].filter(Boolean).join('\n'),
    command: count ? cliCommand(tool.value, whole ? [props.rootId] : starting.map((t) => t.folderId),
        { ...params, ...(request.replace && { replace: true }) },
        { force: request.force, skipCompleted: whole ? request.skipCompleted : true }) : '',
    count, toolId: id, body: request };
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
const OUTCOMES = { queued: 'Queued', failed: 'Failed to start', skipped: 'Skipped' };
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
            <v-table v-if="report.targets.length" class="ng-table" density="compact">
                <thead><tr><th scope="col">Session</th><th scope="col">Outcome</th><th scope="col">Reason</th></tr></thead>
                <tbody>
                    <tr v-for="t in report.targets" :key="t.folderId">
                        <td class="ng-id">{{ t.path || t.folderId }}</td>
                        <td>{{ OUTCOMES[t.dispatch] ?? 'Skipped' }}</td>
                        <td>{{ t.message }}</td>
                    </tr>
                </tbody>
            </v-table>
        </template>

        <form v-else ref="formElement" class="ng-form" tabindex="-1" aria-label="Batch parameters"
              @submit.prevent="review">
            <div class="ng-line">
                <span v-if="tool">Tool: <b class="ng-id">{{ commandName(tool) }}</b></span>
                <v-btn size="small" variant="outlined" color="primary" :disabled="!tools" @click="choosing = true">
                    {{ tool ? 'Change tool…' : 'Choose a tool…' }}
                </v-btn>
            </div>
            <ToolCatalog v-if="choosing && tools" :tools="tools" :units="counts" scope="these sessions"
                         only-applicable @pick="choose" @close="choosing = false" />
            <p v-if="toolId && !found && !error" role="status">Looking for sessions…</p>
            <template v-else-if="found">
                <v-alert v-if="found.warnings.length" type="warning" class="mb-1">
                    <div v-for="w in found.warnings" :key="w">{{ w }}</div>
                </v-alert>
                <p role="status">{{ summary }}</p>
                <p v-if="tooMany" class="ng-bad" role="alert">
                    At most {{ found.max_targets }} sessions per batch. Narrow the selection or the filters.
                </p>
                <ParamFields v-if="tool" :params="batchParams(tool)" :form="form" @variant="variantChanged" />
                <SelectionChoice v-if="ambiguous.length || form.selection" v-model="form.selection"
                                 :ambiguous="ambiguous" :note="form.selection
                                     ? 'This rule applies to the launch. Review again after changing it.'
                                     : 'These sessions are left out until you choose a rule and review again.'" />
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
            <CliCommand v-if="asking.command" :command="asking.command" />
            <div class="ng-buttons">
                <v-btn size="small" color="primary" :disabled="!asking.count" @click="confirm">Confirm run</v-btn>
                <v-btn size="small" variant="text" @click="asking = null">Back</v-btn>
            </div>
        </div>
    </section>
</template>
