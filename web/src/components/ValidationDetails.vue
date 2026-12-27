<script setup>
/** La voce "0 errors, N warnings" apre i problemi di bids-validator raggruppati per codice, come la UI classica. */
import { ref } from 'vue';

import { fetchValidation } from '../api/datasets.js';
import { errorText } from '../api/errors.js';

const props = defineProps({
    datasetId: { type: String, required: true },
    label: { type: String, required: true },
    name: { type: String, required: true },
});

const dialog = ref(null);
const state = ref(null); // { codes } | { error }; null = in lettura
const shown = ref(false); // chiusa, non lascia testo nella pagina

async function open() {
    state.value = null;
    shown.value = true;
    dialog.value.showModal();
    try {
        state.value = { codes: (await fetchValidation(props.datasetId)).results?.codes ?? [] };
    } catch (e) {
        state.value = { error: errorText(e) };
    }
}
</script>

<template>
    <button type="button" class="ng-link" :aria-label="`${label}: show issues of ${name}`" aria-haspopup="dialog"
            @click="open">{{ label }}</button>
    <dialog ref="dialog" class="ng-issues" :aria-label="`BIDS Validator issues of ${name}`" @close="shown = false">
        <template v-if="shown">
        <div class="ng-buttons">
            <h2>BIDS Validator issues</h2>
            <v-btn size="small" variant="outlined" class="ml-auto" @click="dialog.close()">Close</v-btn>
        </div>
        <p class="ng-secondary">{{ name }}: {{ label }}</p>
        <p v-if="!state" role="status">Loading the issues…</p>
        <v-alert v-else-if="state.error" type="error" role="alert">{{ state.error }}</v-alert>
        <p v-else-if="!state.codes.length">No issue codes were saved for this run.</p>
        <template v-else>
            <ul class="ng-warnings">
                <li v-for="c in state.codes" :key="`${c.severity} ${c.code}`">
                    <b :class="{ 'ng-bad': c.severity === 'error' }">{{ c.severity }}</b> <code>{{ c.code }}</code> × {{ c.count }}
                    <div v-if="c.message" class="ng-secondary">{{ c.message }}</div>
                </li>
            </ul>
            <p class="ng-secondary">The full report, with the files, is in derivatives/bids-validator/reports.</p>
        </template>
        </template>
    </dialog>
</template>
