<script setup>
/**
 * Lancio di un tool su una sessione: parametri dal manifest, dry-run, conferma nella pagina, annullamento e reset.
 * Il permesso e la validazione veri sono del server, di cui si mostra il messaggio.
 */
import { computed, reactive, ref } from 'vue';

import { confirmText, variantFormValues } from '../../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { ACTIVE_STATUSES } from '../../../bids_hive/girder_bids_hive/web_client/views/status.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { defaults, FILE_ROLES, formParams, nothingPicked, requestParams, roleDefault } from '../launch.js';

const props = defineProps({
    unitId: { type: String, required: true },
    tool: { type: Object, required: true },
    name: { type: String, required: true },
    status: { type: String, default: '' },
    jobId: { type: String, default: '' }, // il job che si vede: l'unico che si annulla
});
const emit = defineEmits(['changed', 'stale']);

const post = (url, data) => restRequest({ url, data, method: 'POST', error: null });
const base = () => `bids_hive/session/${props.unitId}`;
const active = computed(() => ACTIVE_STATUSES.includes(props.status));

const open = ref(false);
const form = reactive({});
const picked = reactive({});
const files = ref([]);
const label = ref('');
const note = ref(null); // { error } | { done }
const asking = ref(null); // { text, run }
const busy = ref(false);
let prefilled;
const empty = computed(() => nothingPicked(props.tool, open.value, picked));
const roles = computed(() => FILE_ROLES[props.tool.id] ?? []);
const hasLabel = computed(() => props.tool.params.some((p) => p.name === 'participantLabel'));

async function toggle() {
    open.value = !open.value;
    asking.value = null;
    note.value = null;
    if (!open.value) return;
    Object.assign(form, defaults(props.tool));
    prefilled = undefined;
    const get = (url) => restRequest({ url, error: null });
    try {
        const found = await get(`${base()}/files`);
        files.value = found.files ?? [];
        Object.assign(picked, props.tool.id === 'mriqc'
            ? { selected: files.value.map((f) => f.file_id) }
            : Object.fromEntries(roles.value.map((r) => [r.key, roleDefault(files.value, r.label)])));
        if (hasLabel.value) label.value = (await get(`${base()}/participant_label`)).label ?? '';
    } catch (e) {
        note.value = { error: errorText(e) };
    }
}

// nome di una variante che esiste gia': il modulo mostra i suoi parametri
async function variantChanged() {
    const variant = form.variant;
    prefilled = undefined;
    if (!variant) return;
    try {
        const plan = await post(`${base()}/run/${props.tool.id}`, { variant, dryRun: true });
        if (!plan.variantExists || form.variant !== variant) return;
        Object.assign(form, variantFormValues(props.tool, plan.parameters));
        prefilled = variant;
    } catch {
        // il nome non valido lo dira' il lancio
    }
}

async function attempt(action) {
    busy.value = true;
    note.value = null;
    try {
        await action();
    } catch (e) {
        note.value = { error: `${props.name}: ${errorText(e)}` };
    } finally {
        busy.value = false;
    }
}

// prima il dry-run: dice dove vanno i risultati e cosa verrebbe sovrascritto
const review = () => !empty.value && attempt(async () => {
    const values = open.value ? { ...form } : defaults(props.tool);
    if (!open.value) delete values.variant;
    const params = requestParams(props.tool, values, open.value ? picked : null, prefilled);
    const plan = await post(`${base()}/run/${props.tool.id}`, { ...params, dryRun: true });
    if (plan.existing || plan.legacy) params.replace = true;
    asking.value = { text: confirmText(plan, [plan], params.variant), action: 'Confirm run', run: async () => {
        const out = await post(`${base()}/run/${props.tool.id}`, params);
        note.value = { done: `${props.name} was queued. Results will go to ${out.folder}.` };
        open.value = false;
        emit('changed');
    } };
});
const stop = (kind) => {
    const { jobId } = props;
    asking.value = {
        text: kind === 'cancel' ? `Cancel the ${props.name} run on this session?`
            : `Force a reset of ${props.name}? The job will be marked as cancelled.`,
        action: kind === 'cancel' ? 'Cancel the run' : 'Force reset',
        run: async () => {
            try {
                await post(`${base()}/${kind}/${props.tool.id}`, kind === 'cancel' ? { jobId } : undefined);
            } catch (e) {
                emit('stale'); // forse il job e' cambiato: si rilegge quale
                throw e;
            }
            emit('changed');
        },
    };
};
function confirm() {
    const { run } = asking.value;
    asking.value = null;
    attempt(run);
}
</script>

<template>
    <div class="ng-launch">
        <div class="ng-buttons">
            <template v-if="!active">
                <v-btn size="small" color="primary" :disabled="busy || tool.unavailable || empty" :aria-label="`Run ${name}`"
                       @click="review">Run</v-btn>
                <v-btn v-if="!tool.unavailable" size="small" variant="text" :aria-expanded="open"
                       :aria-label="`Parameters of ${name}`" @click="toggle">Parameters</v-btn>
            </template>
            <v-btn v-else-if="status === 'cancelling'" size="small" variant="outlined" :disabled="busy"
                   @click="stop('reset')">Force reset…</v-btn>
            <v-btn v-else size="small" variant="outlined" :disabled="busy || !jobId" :aria-label="`Cancel ${name}`"
                   @click="stop('cancel')">Cancel run…</v-btn>
        </div>

        <form v-if="open && !active" class="ng-form" @submit.prevent="review">
            <fieldset v-if="tool.id === 'mriqc'">
                <legend>Images to process</legend>
                <label v-for="f in files" :key="f.file_id" class="ng-check">
                    <input v-model="picked.selected" type="checkbox" :value="f.file_id">
                    <span class="ng-id">{{ f.name }}</span> <span class="ng-secondary">{{ f.modality || '?' }}</span>
                </label>
            </fieldset>
            <label v-for="r in roles" :key="r.key" class="ng-field">
                {{ r.label }} image{{ r.required ? ' (required)' : '' }}
                <select v-model="picked[r.key]">
                    <option value="">None</option>
                    <option v-for="f in files" :key="f.file_id" :value="f.file_id">{{ f.name }}</option>
                </select>
            </label>
            <template v-for="p in formParams(tool)" :key="p.name">
                <label v-if="p.type === 'checkbox'" class="ng-check">
                    <input v-model="form[p.name]" type="checkbox"> {{ p.label }}
                    <small v-if="p.hint" class="ng-secondary">{{ p.hint }}</small>
                </label>
                <label v-else class="ng-field">
                    {{ p.label }}
                    <select v-if="p.type === 'select'" v-model="form[p.name]">
                        <option v-for="o in p.options" :key="o.value" :value="o.value">{{ o.label }}</option>
                    </select>
                    <!-- lista in JSON, come la manda la UI classica -->
                    <select v-else-if="p.type === 'flags'" multiple size="6"
                            :value="form[p.name] ? JSON.parse(form[p.name]) : []"
                            @change="form[p.name] = $event.target.selectedOptions.length
                                ? JSON.stringify([...$event.target.selectedOptions].map((o) => o.value)) : ''">
                        <option v-for="o in p.options" :key="o" :value="o"
                                :selected="!!form[p.name] && JSON.parse(form[p.name]).includes(o)">{{ o }}</option>
                    </select>
                    <input v-else v-model="form[p.name]" :type="p.type" class="ng-input" :min="p.min" :max="p.max"
                           :step="p.step" :placeholder="p.name === 'participantLabel' && label ? label : p.placeholder"
                           @change="p.name === 'variant' && variantChanged()">
                    <small v-if="p.hint" class="ng-secondary">{{ p.hint }}</small>
                </label>
            </template>
            <p v-if="empty" class="ng-bad" role="status">Select at least one image.</p>
            <v-btn size="small" color="primary" type="submit" :disabled="busy || empty">Review and run</v-btn>
        </form>

        <div v-if="asking" class="ng-surface pa-3 my-2" role="alertdialog" aria-label="Confirm">
            <pre class="ng-plan">{{ asking.text }}</pre>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" @click="confirm">{{ asking.action }}</v-btn>
                <v-btn size="small" variant="text" @click="asking = null">Back</v-btn>
            </div>
        </div>
        <v-alert v-if="note?.error" type="error" class="my-2" role="alert">{{ note.error }}</v-alert>
        <p v-else-if="note?.done" role="status">{{ note.done }}</p>
    </div>
</template>
