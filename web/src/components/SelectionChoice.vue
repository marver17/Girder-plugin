<script setup>
/** Piu' immagini per lo stesso ingresso: si vede quali, e si sceglie una regola (mai una scelta silenziosa). */
import { computed } from 'vue';

import { joinRules, ruleParts, selectionRules } from '../launch.js';

const props = defineProps({
    ambiguous: { type: Array, required: true }, // [{ role, files: [nomi], max, session? }] dal dry-run
    modelValue: { type: String, default: '' },
    note: { type: String, required: true }, // cosa succede e cosa fare
});
const emit = defineEmits(['update:modelValue']);
const rules = computed(() => selectionRules(props.ambiguous, props.modelValue));
const parts = computed(() => ruleParts(props.modelValue));
const LABELS = { modality: 'Image type', acq: 'Acquisition', keep: 'Then keep' };
const set = (part, value) => emit('update:modelValue', joinRules({ ...parts.value, [part]: value }));
</script>

<template>
    <fieldset class="ng-ambiguous">
        <legend>Several images fit one input</legend>
        <p role="status">{{ note }}</p>
        <ul v-if="ambiguous.length" class="ng-saved">
            <li v-for="a in ambiguous.slice(0, 20)" :key="`${a.session} ${a.role}`">
                <template v-if="a.session"><b class="ng-id">{{ a.session }}</b>, </template>{{ a.role }}:
                <span class="ng-id">{{ a.files.join(', ') }}</span>
            </li>
            <li v-if="ambiguous.length > 20">and {{ ambiguous.length - 20 }} more</li>
        </ul>
        <div class="ng-filters">
            <template v-for="(label, part) in LABELS" :key="part">
                <label v-if="rules[part].length" class="ng-field">{{ label }}
                    <select :value="parts[part]" @change="set(part, $event.target.value)">
                        <option value="">Any</option>
                        <option v-for="[value, text] in rules[part]" :key="value" :value="value">{{ text }}</option>
                    </select>
                </label>
            </template>
            <v-btn v-if="modelValue" size="small" variant="text" @click="emit('update:modelValue', '')">
                Clear rule</v-btn>
        </div>
    </fieldset>
</template>
