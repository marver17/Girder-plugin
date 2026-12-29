<script setup>
/**
 * I batch lanciati dall'utente (di un dataset o tutti) e il monitor di quello scelto. La scelta sta nell'URL
 * (`?batch=`): dopo una ricarica si riaggancia.
 */
import { computed, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { day } from '../format.js';
import { toolName } from '../matrix.js';
import BatchMonitor from './BatchMonitor.vue';

const props = defineProps({ rootId: { type: String, default: '' } });
const emit = defineEmits(['done']); // il batch seguito e' finito
const route = useRoute();
const router = useRouter();
const batches = shallowRef(null);
const error = ref('');
const open = computed(() => route.query.batch);
const show = (id) => router.replace({ query: { ...route.query, batch: id } });

async function load() {
    try {
        batches.value = await restRequest({ url: 'bids_hive/batch', error: null,
            data: { ...(props.rootId && { rootFolderId: props.rootId }), limit: 20 } });
        error.value = '';
    } catch (e) {
        error.value = errorText(e);
    }
}
// un batch appena lanciato non e' ancora nell'elenco
watch(open, load, { immediate: true });
</script>

<template>
    <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
    <p v-else-if="!batches" role="status">Loading batches…</p>
    <p v-else-if="!batches.length" class="ng-surface pa-4 mb-3">
        You have not launched any batch yet. Select sessions and choose "Run a pipeline".
    </p>
    <div v-else class="ng-surface mb-3">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Pipeline</th>
                    <th v-if="!rootId" scope="col">Dataset</th>
                    <th scope="col">Launched</th>
                    <th scope="col" class="text-right">Sessions</th>
                    <th scope="col"><span class="d-sr-only">Actions</span></th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="b in batches" :key="b.batch_id" :aria-current="b.batch_id === open || undefined">
                    <td>{{ toolName({ id: b.tool, title: b.tool }) }}</td>
                    <td v-if="!rootId">{{ b.root_folder_name || 'Deleted or unreadable dataset' }}</td>
                    <td>{{ day(b.created) }}</td>
                    <td class="text-right">{{ b.targets_count }}</td>
                    <td class="text-right">
                        <v-btn size="small" variant="text" :disabled="b.batch_id === open"
                               :aria-label="`Follow ${toolName({ id: b.tool, title: b.tool })} batch of ${day(b.created)}`"
                               @click="show(b.batch_id)">{{ b.batch_id === open ? 'Shown below' : 'Follow' }}</v-btn>
                    </td>
                </tr>
            </tbody>
        </v-table>
    </div>
    <BatchMonitor v-if="open" :key="open" :batch-id="open" @done="emit('done')" />
</template>
