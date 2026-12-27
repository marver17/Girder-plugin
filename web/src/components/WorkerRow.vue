<script setup>
/** Un worker: campi, Test e Approve dei manifest (sulla configurazione salvata). Il secret non c'e'. */
import { onMounted, ref } from 'vue';

import { call, useTask } from '../api/task.js';
import ConfirmButton from './ConfirmButton.vue';
import TaskStatus from './TaskStatus.vue';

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
const state = (tool, m) => {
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
            <ul class="ng-saved">
                <li v-for="(m, tool) in result.manifests" :key="tool">
                    {{ tool }}: {{ state(tool, m) }}
                    <v-btn v-if="!m.current" size="small" color="primary" :aria-label="`Approve ${tool}`"
                           :disabled="task.busy" @click="approve(tool, m.digest)">Approve</v-btn>
                    <details>
                        <summary>details</summary>
                        <code class="ng-id">{{ (m.command ?? []).join(' ') }}</code><br>
                        <small>digest {{ String(m.digest ?? '').slice(0, 12) }}</small>
                    </details>
                </li>
            </ul>
            <p v-if="result.manifestError" class="ng-bad">Manifests not available: {{ result.manifestError }}</p>
        </template>
    </fieldset>
</template>
