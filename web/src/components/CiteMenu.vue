<script setup>
import { computed, ref } from 'vue';

const props = defineProps({ description: { type: Object, required: true } });

const fields = computed(() => [
    ['DOI', props.description.DatasetDOI],
    ['How to acknowledge', props.description.HowToAcknowledge],
    ['License', props.description.License],
].map(([label, value]) => [label, value || 'Not specified']));

const said = ref('');
async function copy() {
    try {
        await navigator.clipboard.writeText(fields.value.map(([k, v]) => `${k}: ${v}`).join('\n'));
        said.value = 'Copied';
    } catch {
        said.value = 'Could not copy. Select the text and copy it.';
    }
}
</script>

<template>
    <v-menu :close-on-content-click="false" @update:model-value="said = ''">
        <template #activator="{ props: menu }">
            <v-btn v-bind="menu" size="small" variant="outlined" color="primary">Citation &amp; license</v-btn>
        </template>
        <div class="ng-surface ng-cite">
            <dl>
                <template v-for="[label, value] in fields" :key="label">
                    <dt>{{ label }}</dt>
                    <dd>{{ value }}</dd>
                </template>
            </dl>
            <v-btn size="small" color="primary" @click="copy">Copy</v-btn>
            <span class="ml-3" role="status">{{ said }}</span>
        </div>
    </v-menu>
</template>
