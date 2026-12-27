<script setup>
/** Esito di un'azione: errore del server o conferma. */
defineProps({ task: { type: Object, required: true } });
</script>

<template>
    <v-alert v-if="task.error" type="error" class="my-2" role="alert">{{ task.error }}</v-alert>
    <p v-else-if="task.done" role="status">{{ task.done }}</p>
</template>
