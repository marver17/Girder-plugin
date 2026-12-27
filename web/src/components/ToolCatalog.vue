<script setup>
/** Il catalogo dei comandi a pagina intera: cerca, filtra, scegli. Non lancia niente: restituisce l'id. */
import { computed, onMounted, ref } from 'vue';

import { catalogRows, groupLabel, recentTools, rememberTool, searchRows } from '../catalog.js';
import { plural } from '../format.js';

const props = defineProps({
    tools: { type: Array, required: true }, // da launchTools
    units: { type: Array, default: null }, // conteggi per sessione; null = applicabilita' sconosciuta
    scope: { type: String, default: 'this session' },
    onlyApplicable: { type: Boolean, default: false },
});
const emit = defineEmits(['pick', 'close']);

const recent = recentTools();
const rows = computed(() => catalogRows(props.tools, props.units, props.scope));
const q = ref('');
const group = ref('');
const suite = ref('');
const applicable = ref(props.onlyApplicable);
const shown = computed(() => searchRows(rows.value,
    { q: q.value, group: group.value, suite: suite.value, applicable: applicable.value }, recent));
const hidden = computed(() => (applicable.value ? rows.value.filter((r) => r.reason).length : 0));
const options = (key) => [...new Set(rows.value.map((r) => r[key]).filter(Boolean))].sort();

const dialog = ref(null);
const search = ref(null);
onMounted(() => {
    dialog.value.showModal();
    search.value.focus();
});
function pick(row) {
    if (row.reason) return;
    rememberTool(row.id);
    dialog.value.close(); // chiuso davvero prima che il modulo prenda il fuoco
    emit('pick', row.id);
}
const first = () => {
    const row = shown.value.find((r) => !r.reason);
    if (row) pick(row);
};
</script>

<template>
    <dialog ref="dialog" class="ng-catalog" aria-label="Choose a tool" @keydown.esc.stop @close="emit('close')">
        <div class="ng-line">
            <h2 class="ng-h2">Choose a tool</h2>
            <v-btn size="small" variant="outlined" class="ml-auto" @click="dialog.close()">Close</v-btn>
        </div>
        <form class="ng-filters" role="search" @submit.prevent="first">
            <label class="ng-field ng-grow">Command name or what it does
                <input ref="search" v-model="q" type="search" class="ng-input" autocomplete="off">
            </label>
            <label class="ng-field">Task
                <select v-model="group">
                    <option value="">Any task</option>
                    <option v-for="g in options('group')" :key="g" :value="g">{{ groupLabel(g) }}</option>
                </select>
            </label>
            <label class="ng-field">Suite
                <select v-model="suite">
                    <option value="">Any suite</option>
                    <option v-for="s in options('suite')" :key="s">{{ s }}</option>
                </select>
            </label>
            <label v-if="units" class="ng-check">
                <input v-model="applicable" type="checkbox"> Applicable to {{ scope }}
            </label>
        </form>
        <p role="status" class="ng-secondary">{{ plural(shown.length, 'tool') }}<template v-if="hidden">,
            {{ hidden }} not applicable hidden</template></p>
        <div class="ng-surface">
            <v-table v-if="shown.length" class="ng-table ng-tools" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Command</th><th scope="col">What it does</th><th scope="col">Needs</th>
                        <th scope="col">Writes</th><th scope="col">Version</th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="r in shown" :key="r.id" :class="{ 'ng-off': r.reason }" @click="pick(r)">
                        <td>
                            <button type="button" class="ng-link ng-id" :aria-disabled="!!r.reason"
                                    :aria-describedby="r.reason ? `why-${r.id}` : undefined">{{ r.name }}</button>
                            <div class="ng-secondary">{{ r.suite || r.title }}</div>
                            <div v-if="!q && recent.includes(r.id)" class="ng-secondary">Recently used</div>
                        </td>
                        <td>
                            {{ r.description || r.title }}
                            <div v-if="r.reason" :id="`why-${r.id}`" class="ng-bad">{{ r.reason }}</div>
                        </td>
                        <td><div v-for="i in r.inputs" :key="i">{{ i }}</div></td>
                        <td class="ng-id"><div v-for="o in r.outputs" :key="o">{{ o }}</div></td>
                        <td>{{ r.version ? `Manifest v${r.version}` : 'Built in' }}
                            <div v-if="r.minVersion" class="ng-secondary">Needs {{ r.minVersion }} or later</div></td>
                    </tr>
                </tbody>
            </v-table>
            <p v-else class="pa-4">No tool matches. Clear the search or the filters.</p>
        </div>
    </dialog>
</template>
