<script setup>
/**
 * Assetstore: elenco e stato, in sola lettura. Crearli, cambiarli o toglierli puo' rendere irraggiungibili i file:
 * si fa nel deploy (bootstrap) o dall'API. La risposta del server contiene il secret S3: si tiene solo il resto.
 */
import { shallowRef } from 'vue';

import { assetstoreRow } from '../admin.js';
import { call, useTask } from '../api/task.js';
import TaskStatus from '../components/TaskStatus.vue';
import { size } from '../format.js';

const stores = shallowRef(null);
const task = useTask();
task.run(async () => {
    stores.value = (await call('assetstore', { limit: 0 })).map(assetstoreRow);
});
</script>

<template>
    <h1 class="mb-1">Assetstores</h1>
    <p class="ng-secondary mb-3">Where Girder keeps the files. Read only here: they are set up at deployment.</p>
    <TaskStatus :task="task" />
    <p v-if="stores && !stores.length" class="ng-bad">No assetstore: uploads do not work.</p>
    <div v-else-if="stores" class="ng-surface">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Name</th><th scope="col">Type</th><th scope="col">Location</th>
                    <th scope="col">Status</th><th scope="col" class="text-right">Free space</th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="a in stores" :key="a._id">
                    <td>{{ a.name }}</td>
                    <td>{{ a.type }}</td>
                    <td class="ng-id">{{ a.where }}</td>
                    <td>{{ a.current ? 'Current' : 'Not current' }}{{ a.readOnly ? ', read only' : '' }}</td>
                    <td class="text-right">
                        {{ a.free === null ? '—' : `${size(a.free)} of ${size(a.total)}` }}
                    </td>
                </tr>
            </tbody>
        </v-table>
    </div>
</template>
