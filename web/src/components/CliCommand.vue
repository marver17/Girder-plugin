<script setup>
/** Lo stesso lancio dalla riga di comando: testo visibile (si puo' selezionare) e copia negli appunti. */
import { ref } from 'vue';

const props = defineProps({
    command: { type: String, required: true },
    note: { type: String, default: '' },
});
const said = ref('');
async function copy() {
    try {
        await navigator.clipboard.writeText(props.command);
        said.value = 'Copied.';
    } catch {
        // senza https gli appunti non ci sono
        said.value = 'Select the text above and copy it.';
    }
}
</script>

<template>
    <details class="my-2">
        <summary>Same launch from the command line</summary>
        <pre class="ng-plan" aria-label="Command">{{ command }}</pre>
        <p v-if="note" class="ng-secondary">{{ note }}</p>
        <v-btn size="small" variant="outlined" @click="copy">Copy command</v-btn>
        <span class="ng-secondary ml-2" role="status">{{ said }}</span>
    </details>
</template>
