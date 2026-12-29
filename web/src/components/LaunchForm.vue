<script setup>
/**
 * Lancio di un tool su una sessione: parametri dal manifest, dry-run, conferma nella pagina, annullamento e reset.
 * Il permesso e la validazione veri sono del server, di cui si mostra il messaggio.
 */
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue';

import { variantFormValues } from '../../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { ACTIVE_STATUSES } from '../../../bids_hive/girder_bids_hive/web_client/views/status.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import {
    canLeaveEmpty, cliCommand, defaults, inputLines, fieldParams, fileRefusal, NO_FILE, nothingPicked, picksImages, planText, refusal, requestParams, rolePicks,
    rolesOf, setPick, severalFit, unfilled,
} from '../launch.js';
import CliCommand from './CliCommand.vue';
import ParamFields from './ParamFields.vue';
import SelectionChoice from './SelectionChoice.vue';

const props = defineProps({
    unitId: { type: String, required: true },
    tool: { type: Object, required: true },
    name: { type: String, required: true },
    status: { type: String, default: '' },
    jobId: { type: String, default: '' }, // il job che si vede: l'unico che si annulla
    openRequest: { type: Number, default: 0 }, // cambia quando il tool e' scelto dal catalogo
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
const roles = computed(() => rolesOf(props.tool));
const lacking = computed(() => (open.value && files.value.length ? unfilled(props.tool, picked) : []));
const empty = computed(() => nothingPicked(props.tool, open.value, picked) || lacking.value.length > 0);
const cleared = ref('');
const ambiguous = ref([]); // dal dry-run: ingressi con piu' immagini candidate
const picks = (role) => picked[role.key] ?? [];
function pickRole(role, ids) {
    const removed = setPick(props.tool, picked, role, ids);
    cleared.value = removed.length ? `${removed.join(', ')} cleared: only one of these images can be used with ${
        role.label}.` : '';
}
const whyNotFile = (role, file) => fileRefusal(props.tool, role, file, picked);
const hasLabel = computed(() => props.tool.params.some((p) => p.name === 'participantLabel'));

async function toggle() {
    open.value = !open.value;
    asking.value = null;
    note.value = null;
    if (!open.value) return;
    Object.assign(form, defaults(props.tool));
    Object.keys(picked).forEach((k) => delete picked[k]);
    cleared.value = '';
    ambiguous.value = [];
    prefilled = undefined;
    const get = (url) => restRequest({ url, error: null });
    try {
        const found = await get(`${base()}/files`);
        files.value = found.files ?? [];
        Object.assign(picked, picksImages(props.tool)
            ? { selected: files.value.filter((f) => !refusal(props.tool, f)).map((f) => f.file_id) }
            : rolePicks(props.tool, files.value));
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
        const params = requestParams(props.tool, { variant, selection: form.selection }, picked);
        const plan = await post(`${base()}/run/${props.tool.id}`, { ...params, dryRun: true });
        if (plan.code === 'ambiguous') ambiguous.value = plan.ambiguous;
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
    if (plan.code === 'ambiguous') {
        if (!open.value) await toggle();
        ambiguous.value = plan.ambiguous;
        return;
    }
    if (!params.selection) ambiguous.value = []; // con una regola il riquadro resta, per poterla togliere
    if (plan.existing || plan.legacy) params.replace = true;
    // le immagini spuntate a modulo aperto: se non sono tutte, il comando non sa dirlo
    const shown = open.value ? picked : null;
    const inputs = inputLines(props.tool, plan);
    const subset = picksImages(props.tool) && shown?.selected
        && shown.selected.length < files.value.filter((f) => !refusal(props.tool, f)).length;
    asking.value = { text: planText(props.tool, plan, [plan], params.variant, params.selection, inputs),
        command: cliCommand(props.tool, [props.unitId], params),
        note: subset ? 'The command line cannot restrict images: it runs on every accepted image.' : '',
        action: 'Confirm run', run: async () => {
        let out;
        try {
            out = await post(`${base()}/run/${props.tool.id}`, params);
        } catch (e) {
            // le immagini sono cambiate dopo il dry-run: 400 con la stessa lista
            const extra = e.responseJSON?.extra;
            if (extra?.code === 'ambiguous') {
                if (!open.value) await toggle();
                ambiguous.value = extra.ambiguous;
            }
            throw e;
        }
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
// dal catalogo: si apre il modulo (se si puo') e il fuoco va li'
const root = ref(null);
async function reveal() {
    if (!props.openRequest) return;
    if (!open.value && !active.value) await toggle();
    await nextTick();
    root.value?.focus();
}
onMounted(reveal);
watch(() => props.openRequest, reveal);
function confirm() {
    const { run } = asking.value;
    asking.value = null;
    attempt(run);
}
</script>

<template>
    <div ref="root" class="ng-launch" tabindex="-1" role="group" :aria-label="`${name} launch`">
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
            <fieldset v-if="picksImages(tool)">
                <legend>Images to process</legend>
                <label v-for="f in files" :key="f.file_id" class="ng-check">
                    <input v-model="picked.selected" type="checkbox" :value="f.file_id" :disabled="!!refusal(tool, f)">
                    <span class="ng-id">{{ f.name }}</span> <span class="ng-secondary">{{ f.modality || '?' }}</span>
                    <small v-if="refusal(tool, f)" class="ng-secondary">{{ refusal(tool, f) }}</small>
                </label>
            </fieldset>
            <template v-for="r in roles" :key="r.key">
                <fieldset v-if="r.max > 1">
                    <legend>{{ r.label }} images<code class="ng-flag">{{ r.flag }}</code>
                        {{ r.min ? '(required)' : '(optional)' }}, up to {{ r.max }}</legend>
                    <label v-for="f in files" :key="f.file_id" class="ng-check">
                        <input type="checkbox" :checked="picks(r).includes(f.file_id)" :disabled="!!whyNotFile(r, f)"
                               @change="pickRole(r, $event.target.checked
                                   ? [...picks(r).filter((id) => id !== NO_FILE), f.file_id]
                                   : picks(r).filter((id) => id !== f.file_id))">
                        <span class="ng-id">{{ f.name }}</span>
                        <small v-if="whyNotFile(r, f)" class="ng-secondary">{{ whyNotFile(r, f) }}</small>
                    </label>
                    <label v-if="canLeaveEmpty(r)" class="ng-check">
                        <input type="checkbox" :checked="picks(r)[0] === NO_FILE"
                               @change="pickRole(r, $event.target.checked ? [NO_FILE] : [])">
                        None: leave this input empty
                    </label>
                    <small v-if="r.auto && !picks(r).length" class="ng-secondary">{{ severalFit(r, files)
                        ? 'Several images fit: none is chosen for you.' : 'Nothing ticked: chosen automatically.' }}
                    </small>
                </fieldset>
                <label v-else class="ng-field">
                    <span>{{ r.label }} image{{ r.min ? ' (required)' : '' }} <code class="ng-flag">{{ r.flag }}</code>
                    </span>
                    <select :value="picks(r)[0] ?? ''"
                            @change="pickRole(r, $event.target.value ? [$event.target.value] : [])">
                        <option value="">{{ severalFit(r, files) ? 'Not chosen' : r.auto ? 'Automatic' : 'None' }}
                        </option>
                        <option v-if="canLeaveEmpty(r)" :value="NO_FILE">None</option>
                        <option v-for="f in files" :key="f.file_id" :value="f.file_id" :disabled="!!whyNotFile(r, f)">
                            {{ f.name }}{{ whyNotFile(r, f) ? ` (${whyNotFile(r, f)})` : '' }}
                        </option>
                    </select>
                </label>
            </template>
            <p v-if="cleared" class="ng-secondary" role="status">{{ cleared }}</p>
            <SelectionChoice v-if="ambiguous.length || form.selection" v-model="form.selection" :ambiguous="ambiguous"
                             @update:model-value="asking = null"
                             :note="form.selection ? 'This rule applies to the run. Review again after changing it.'
                                 : 'Choose a rule, or pick the files above, then review again.'" />
            <ParamFields :params="fieldParams(tool)" :form="form" :label="label" @variant="variantChanged" />
            <p v-if="lacking.length" class="ng-bad" role="status">
                No {{ lacking.map((r) => r.label).join(', ') }} image selected: this tool needs it.</p>
            <p v-else-if="empty" class="ng-bad" role="status">Select at least one image.</p>
            <v-btn size="small" color="primary" type="submit" :disabled="busy || empty">Review and run</v-btn>
        </form>

        <div v-if="asking" class="ng-surface pa-3 my-2" role="alertdialog" aria-label="Confirm">
            <pre class="ng-plan">{{ asking.text }}</pre>
            <CliCommand v-if="asking.command" :command="asking.command" :note="asking.note" />
            <div class="ng-buttons">
                <v-btn size="small" color="primary" @click="confirm">{{ asking.action }}</v-btn>
                <v-btn size="small" variant="text" @click="asking = null">Back</v-btn>
            </div>
        </div>
        <v-alert v-if="note?.error" type="error" class="my-2" role="alert">{{ note.error }}</v-alert>
        <p v-else-if="note?.done" role="status">{{ note.done }}</p>
    </div>
</template>
