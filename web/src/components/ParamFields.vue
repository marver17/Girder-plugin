<script setup>
// `form` e' il reattivo del padre, passato apposta per essere compilato
/* eslint-disable vue/no-mutating-props */
/** I campi dei parametri di un tool (dal manifest): li usano il lancio di una sessione e il batch. */
const props = defineProps({
    params: { type: Array, required: true },
    form: { type: Object, required: true }, // valori del modulo, scritti qui
    label: { type: String, default: '' }, // etichetta del soggetto, suggerita in participantLabel
});
const emit = defineEmits(['variant']);
const flags = (name) => (props.form[name] ? JSON.parse(props.form[name]) : []);
// lista in JSON, come la manda la UI classica
function pickFlags(name, select) {
    const chosen = [...select.selectedOptions].map((o) => o.value);
    props.form[name] = chosen.length ? JSON.stringify(chosen) : '';
}
</script>

<template>
    <!-- eslint-disable vue/no-mutating-props -->
    <template v-for="p in params" :key="p.name">
        <label v-if="p.type === 'checkbox'" class="ng-check">
            <input v-model="form[p.name]" type="checkbox"> {{ p.label }}
            <code v-if="p.flag" class="ng-flag">{{ p.flag }}</code>
            <small v-if="p.hint" class="ng-secondary">{{ p.hint }}</small>
        </label>
        <label v-else class="ng-field">
            <span>{{ p.label }} <code v-if="p.flag" class="ng-flag">{{ p.flag }}</code></span>
            <select v-if="p.type === 'select'" v-model="form[p.name]">
                <option v-for="o in p.options" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
            <select v-else-if="p.type === 'flags'" multiple size="6" :value="flags(p.name)"
                    @change="pickFlags(p.name, $event.target)">
                <option v-for="o in p.options" :key="o" :value="o" :selected="flags(p.name).includes(o)">{{ o }}</option>
            </select>
            <input v-else v-model="form[p.name]" :type="p.type" class="ng-input" :min="p.min" :max="p.max"
                   :step="p.step" :placeholder="p.name === 'participantLabel' && label ? label : p.placeholder"
                   @change="p.name === 'variant' && emit('variant')">
            <small v-if="p.hint" class="ng-secondary">{{ p.hint }}</small>
        </label>
    </template>
</template>
