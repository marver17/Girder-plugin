<script setup>
/** Annulla un job, con conferma nella pagina; il permesso e' del server. */
import { ref } from 'vue';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';

const props = defineProps({ job: { type: Object, required: true } });
const emit = defineEmits(['done']);
const asking = ref(false);
const error = ref('');
async function cancel() {
    asking.value = false;
    error.value = '';
    try {
        await restRequest({ url: `job/${props.job._id}/cancel`, method: 'PUT', error: null });
        emit('done');
    } catch (e) {
        error.value = errorText(e);
    }
}
</script>

<template>
    <v-btn v-if="!asking" size="small" variant="text" :aria-label="`Cancel ${job.title}`" @click="asking = true">
        Cancel…
    </v-btn>
    <span v-else class="ng-buttons">
        <v-btn size="small" color="primary" @click="cancel">Cancel the job</v-btn>
        <v-btn size="small" variant="text" @click="asking = false">Back</v-btn>
    </span>
    <p v-if="error" class="ng-bad" role="alert">{{ error }}</p>
</template>
