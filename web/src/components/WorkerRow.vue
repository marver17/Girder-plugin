<script setup>
/** Un worker: campi, Test e Approve dei manifest (sulla configurazione salvata). Il secret non c'e'. */
import { computed, onMounted, ref } from 'vue';

import { manifestFacts, toApprove } from '../admin.js';
import { call, useTask } from '../api/task.js';
import ConfirmButton from './ConfirmButton.vue';
import TaskStatus from './TaskStatus.vue';
import { errorText } from '../api/errors.js';
import { plural } from '../format.js';

const props = defineProps({
    worker: { type: Object, required: true }, // riga del modulo, compilata qui
    autotest: { type: Boolean, default: false },
});
const emit = defineEmits(['remove']);
const task = useTask();
const result = ref(null);
const test = () => task.run(async () => {
    result.value = await call('bids_hive/workers/test', { name: props.worker.saved }, 'POST');
});
const approve = (tool, digest) => task.run(async () => {
    await call('bids_hive/workers/manifest/approve', { name: props.worker.saved, tool, digest }, 'POST');
    result.value = await call('bids_hive/workers/test', { name: props.worker.saved }, 'POST');
}, `${tool} approved.`);
// tool offerti dal worker e non ancora assegnati: entrano nel campo Tools, poi Save e Test
const assigned = computed(() => props.worker.tools.split(/[\s,]+/).filter(Boolean));
const offered = computed(() => Object.entries(result.value?.available ?? {})
    .filter(([tool]) => !assigned.value.includes(tool)));
const assign = (tools) => {
    // la riga e' il modulo del padre, passato apposta per essere compilato
    // eslint-disable-next-line vue/no-mutating-props
    props.worker.tools = [...assigned.value, ...tools].join(', ');
};
// prima cio' che si puo' approvare, poi cio' che ancora non e' assegnato: di tutti si leggono i dettagli
const listed = computed(() => [
    ...Object.entries(result.value?.manifests ?? {}).map(([tool, m]) => ({ tool, m, mine: true })),
    ...offered.value.map(([tool, m]) => ({ tool, m, mine: false })),
]);
const pending = computed(() => toApprove(result.value?.manifests));
const approveAll = () => task.run(async () => {
    const list = pending.value;
    let done = 0;
    try {
        for (const [tool, m] of list) {
            await call('bids_hive/workers/manifest/approve', { name: props.worker.saved, tool, digest: m.digest },
                'POST');
            done++;
        }
    } catch (e) {
        e.responseJSON = { message: `${done} of ${list.length} approved, then ${list[done][0]} failed: ${
            errorText(e)}` };
        throw e;
    } finally {
        result.value = await call('bids_hive/workers/test', { name: props.worker.saved }, 'POST');
    }
    task.done = `${plural(done, 'manifest')} approved.`;
});
const state = (tool, m) => {
    if (m.error) return `manifest v${m.version} rejected: ${m.error}`;
    if (m.refresh) return `manifest v${m.version} approved, an updated description is offered`;
    if (m.current) return `manifest v${m.version} approved`;
    if (m.approved) {
        return `manifest v${m.version} changed since the approved v${m.approved}: ${tool} jobs are not sent to this `
            + 'worker until it is approved';
    }
    return `manifest v${m.version} not approved (${tool === 'mriqc' ? 'the worker runs its built-in task'
        : 'the tool cannot be launched'})`;
};
const summary = (r) => {
    if (!r.ok) return r.message;
    const seen = r.lastContact ? `last contact ${new Date(r.lastContact).toLocaleString('en-GB')}, `
        + `version ${r.version}` : r.status;
    return `${seen}, tools: ${(r.tools ?? []).join(', ')}`;
};
// come oggi: al caricamento si prova chi chiama Girder (ultimo contatto) e chi e' abilitato
onMounted(() => props.autotest && props.worker.saved && (props.worker.mode === 'pull' || props.worker.enabled)
    && test());
</script>

<template>
    <!-- eslint-disable vue/no-mutating-props -->
    <fieldset class="ng-worker">
        <legend class="d-sr-only">Worker {{ worker.saved || '(new)' }}</legend>
        <div class="ng-filters">
            <label class="ng-field">Name <input v-model="worker.name" class="ng-input" placeholder="mriqc-1"></label>
            <label class="ng-field">Mode
                <select v-model="worker.mode">
                    <option value="push">Girder delivers</option>
                    <option value="pull">Worker asks</option>
                </select>
            </label>
            <label v-if="worker.mode === 'push'" class="ng-field">URL
                <input v-model="worker.url" class="ng-input" placeholder="http://host:8000">
            </label>
            <label class="ng-field">Tools (comma separated)
                <input v-model="worker.tools" class="ng-input" placeholder="mriqc">
            </label>
            <label class="ng-check"><input v-model="worker.enabled" type="checkbox"> Enabled</label>
        </div>
        <div class="ng-buttons">
            <v-btn size="small" variant="outlined" :disabled="!worker.saved || task.busy"
                   :aria-label="`Test ${worker.saved || 'worker'}`" @click="test">
                {{ worker.mode === 'pull' ? 'Last contact' : 'Test' }}
            </v-btn>
            <span v-if="worker.regenerate" class="ng-secondary">A new secret is generated when you save.</span>
            <template v-else-if="worker.saved">
                <span v-if="worker.hasSecret" class="ng-secondary">Secret set. Changing name, mode or URL generates a new one.</span>
                <ConfirmButton label="New secret…" :name="`New secret for ${worker.saved}`"
                               question="The current secret stops working when you save." confirm="Regenerate"
                               @confirmed="worker.regenerate = true" />
            </template>
            <v-btn size="small" variant="text" :aria-label="`Remove ${worker.name || 'worker'}`" @click="emit('remove')">
                Remove
            </v-btn>
        </div>
        <TaskStatus :task="task" />
        <template v-if="result">
            <p :class="result.ok ? undefined : 'ng-bad'" role="status">{{ summary(result) }}</p>
            <p v-if="offered.length">
                The worker also offers {{ plural(offered.length, 'tool') }} not assigned to it.
                <v-btn size="small" variant="outlined" @click="assign(offered.map(([t]) => t))">Assign all</v-btn>
            </p>
            <p v-if="result.available && Object.keys(result.available).length && !offered.length" role="status">
                Added to Tools. Save the configuration, then test again to review and approve.</p>
            <div v-if="pending.length > 1" class="ng-buttons">
                <ConfirmButton label="Approve all new or changed…" confirm="Approve all" :disabled="task.busy"
                               :question="`Approve ${plural(pending.length, 'manifest')}: ${pending
                                   .map(([t, m]) => `${t} v${m.version} (${(m.command ?? []).join(' ')})`).join('; ')}?`"
                               @confirmed="approveAll" />
            </div>
            <ul class="ng-saved">
                <li v-for="{ tool, m, mine } in listed" :key="tool">
                    {{ tool }}: {{ mine ? state(tool, m) : `offered, not assigned (manifest v${m.version})` }}
                    <v-btn v-if="mine && (!m.current || m.refresh) && !m.error" size="small" color="primary"
                           :aria-label="`${m.refresh ? 'Update' : 'Approve'} ${tool}`" :disabled="task.busy"
                           @click="approve(tool, m.digest)">
                        {{ m.refresh ? 'Update' : 'Approve' }}</v-btn>
                    <v-btn v-if="!mine" size="small" variant="text" :aria-label="`Assign ${tool}`"
                           @click="assign([tool])">Assign</v-btn>
                    <details>
                        <summary>Review manifest of {{ tool }}</summary>
                        <p v-if="m.title">{{ m.title }}<template v-if="m.description">: {{ m.description }}</template>
                        </p>
                        <dl class="ng-params">
                            <template v-for="[label, lines] in manifestFacts(m)" :key="label">
                                <dt>{{ label }}</dt>
                                <dd><div v-for="line in lines" :key="line" class="ng-id">{{ line }}</div></dd>
                            </template>
                        </dl>
                    </details>
                </li>
            </ul>
            <p v-if="result.manifestError" class="ng-bad">Manifests not available: {{ result.manifestError }}</p>
        </template>
    </fieldset>
</template>
