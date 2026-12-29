<script setup>
/**
 * Avanzamento di un batch: stato aggregato dal server (letto dalle sessioni), errori con il link alla sessione e
 * annullamento. Rilettura ogni 6 s, fino a 30 s dopo un errore; si ferma a batch concluso o se non c'e' piu'.
 */
import { computed, ref, shallowRef } from 'vue';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { cancelText, hasFailed, progressOf, progressText } from '../batch.js';
import { day, plural } from '../format.js';
import { giveUp } from '../jobs.js';
import { launchTools, paramList } from '../launch.js';
import { toolName } from '../matrix.js';
import { usePoll } from '../poll.js';
import StatusBadge from './StatusBadge.vue';

const props = defineProps({ batchId: { type: String, required: true } });
const emit = defineEmits(['done']);

const data = shallowRef(null);
const error = ref('');
const note = ref('');
const asking = ref(false);
let failures = 0;
let wait = 6000;
const url = () => `bids_hive/batch/${encodeURIComponent(props.batchId)}`;
const refresh = usePoll(async () => {
    try {
        const out = await restRequest({ url: `${url()}/status`, error: null });
        const finished = out.done && data.value && !data.value.done;
        data.value = out;
        error.value = '';
        failures = 0;
        wait = 6000;
        if (finished) emit('done');
        return !out.done;
    } catch (e) {
        error.value = errorText(e);
        // 403 e 404 non passano da soli; gli altri errori si ritentano, sempre piu' radi
        if (giveUp(e.status, 0)) return false;
        wait = Math.min(30000, 6000 * 2 ** ++failures);
        return wait;
    }
}, 6000);

const pipeline = computed(() => toolName({ id: data.value.tool, title: data.value.tool }));
const progress = computed(() => progressOf(data.value?.summary));
// i parametri chiesti al lancio, con le etichette del manifest di oggi
const manifests = shallowRef({});
restRequest({ url: 'bids_hive/tools', error: null }).then((m) => {
    manifests.value = m;
}, () => {});
const chosen = computed(() => paramList(launchTools(manifests.value).find((t) => t.id === data.value.tool),
    data.value.params).map(([name, value]) => `${name}: ${value}`).join(' · '));
const failed = computed(() => data.value?.targets.filter(hasFailed) ?? []);
const link = (t) => `/folder/${data.value.root_folder_id}?unit=${t.folderId}`;
const label = (t) => t.path || t.folderId;
const state = (t) => ({ status: t.status === 'failed' ? 'error' : t.status,
    message: t.status === 'queued' && t.progress?.message?.startsWith('Waiting') ? t.progress.message : null });

async function cancel() {
    asking.value = false;
    note.value = '';
    try {
        const out = await restRequest({ url: `${url()}/cancel`, method: 'POST', error: null });
        note.value = `${cancelText(out)}.`;
        refresh();
    } catch (e) {
        error.value = errorText(e);
    }
}
</script>

<template>
    <section class="ng-surface pa-4 mb-3" aria-label="Batch progress">
        <v-alert v-if="error" type="error" class="mb-2" role="alert">{{ error }}</v-alert>
        <p v-if="!data && !error" role="status">Loading batch status…</p>
        <template v-if="data">
            <div class="ng-line">
                <h2 class="ng-h2">{{ pipeline }} batch</h2>
                <span class="ng-secondary">{{ data.root_folder_name || 'Deleted or unreadable dataset' }} · {{ day(data.created) }}</span>
                <span class="ng-buttons ml-auto">
                    <v-btn size="small" variant="text" @click="refresh">Refresh</v-btn>
                    <v-btn v-if="!data.done && !asking" size="small" variant="outlined" @click="asking = true">
                        Cancel batch…
                    </v-btn>
                </span>
            </div>
            <div v-if="asking" class="ng-buttons" role="alertdialog" aria-label="Confirm">
                <span>Cancel every job of this batch that is still active?</span>
                <v-btn size="small" color="primary" @click="cancel">Cancel the jobs</v-btn>
                <v-btn size="small" variant="text" @click="asking = false">Back</v-btn>
            </div>
            <progress class="ng-progress" :value="progress.finished" :max="progress.total || 1"
                      :aria-label="`${progress.finished} of ${progress.total} finished`" />
            <p role="status">{{ progress.finished }} of {{ progress.total }} finished. {{ progress.text }}</p>
            <p class="ng-secondary">{{ plural(data.summary.total ?? 0, 'session') }}. Parameters set at launch:
                {{ chosen || 'none (tool defaults)' }}</p>
            <p v-if="note" role="status">{{ note }}</p>
            <p v-if="data.notAccessible" class="ng-secondary">
                {{ plural(data.notAccessible, 'session') }} not shown: not accessible.
            </p>
            <template v-if="failed.length">
                <h3 class="ng-bad">Failed ({{ failed.length }})</h3>
                <ul class="ng-failed">
                    <li v-for="t in failed" :key="t.folderId">
                        <router-link class="ng-id" :to="link(t)">{{ label(t) }}</router-link>
                        <span v-if="t.message">: {{ t.message }}</span>
                        <router-link v-if="t.jobId" class="ml-2" :to="`/job/${t.jobId}`">job log</router-link>
                    </li>
                </ul>
            </template>
            <v-table class="ng-table" density="compact">
                <thead>
                    <tr><th scope="col">Session</th><th scope="col">Status</th><th scope="col">Progress</th></tr>
                </thead>
                <tbody>
                    <tr v-for="t in data.targets" :key="t.folderId">
                        <td><router-link class="ng-id" :to="link(t)">{{ label(t) }}</router-link></td>
                        <td>
                            <span v-if="t.status === 'skipped'">Skipped</span>
                            <StatusBadge v-else :state="state(t)" />
                        </td>
                        <td class="ng-secondary">{{ progressText(t) || '—' }}</td>
                    </tr>
                </tbody>
            </v-table>
        </template>
    </section>
</template>
