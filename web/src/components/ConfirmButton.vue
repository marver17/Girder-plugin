<script setup>
/** Un'azione che si conferma nella pagina (niente window.confirm). */
import { ref } from 'vue';

defineProps({
    label: { type: String, required: true },
    question: { type: String, required: true },
    confirm: { type: String, required: true },
    disabled: { type: Boolean, default: false },
    name: { type: String, default: undefined }, // nome accessibile, se la sola etichetta non dice a chi si riferisce
});
const emit = defineEmits(['confirmed']);
const asking = ref(false);
function yes() {
    asking.value = false;
    emit('confirmed');
}
</script>

<template>
    <v-btn v-if="!asking" size="small" variant="text" :disabled="disabled" :aria-label="name" @click="asking = true">
        {{ label }}
    </v-btn>
    <span v-else class="ng-buttons" role="alertdialog" :aria-label="question">
        <span>{{ question }}</span>
        <v-btn size="small" color="primary" @click="yes">{{ confirm }}</v-btn>
        <v-btn size="small" variant="text" @click="asking = false">Back</v-btn>
    </span>
</template>
