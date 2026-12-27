<script setup>
import {
    mdiAlertCircleOutline, mdiCancel, mdiCheckCircle, mdiCircleOutline, mdiCloseCircleOutline, mdiMinus,
    mdiProgressClock,
} from '@mdi/js';
import { computed } from 'vue';

import { badge, failureText } from '../matrix.js';

// forma, parola e colore: mai solo il colore; "completed" e' Ink, niente verde
const ICONS = { completed: mdiCheckCircle, running: mdiProgressClock, queued: mdiCircleOutline,
    waiting: mdiAlertCircleOutline, failed: mdiCloseCircleOutline, cancelled: mdiCancel, none: mdiMinus };

const props = defineProps({
    state: { type: Object, default: null },
    tool: { type: Object, default: null }, // con `tool` un fallimento si spiega (riga di log in `detail`)
    detail: { type: String, default: '' },
});
const b = computed(() => badge(props.state));
const reason = computed(() => (b.value.kind === 'failed' && props.tool
    ? failureText(props.tool, b.value.reason, props.detail) : b.value.reason));
// versione del tool che ha prodotto lo stato, dalla matrice del server
const version = computed(() => (props.state?.version ? ` (version ${props.state.version})` : ''));
</script>

<template>
    <span class="ng-state" :class="`ng-state-${b.kind}`" :tabindex="reason || b.kind === 'failed' ? 0 : undefined"
          :title="(!reason ? b.text : b.kind === 'failed' && tool ? reason : `${b.text}: ${reason}`) + version">
        <v-icon :icon="ICONS[b.kind]" size="16" />
        <span :class="{ 'd-sr-only': b.kind === 'none' }">{{ b.text }}</span>
        <span v-if="reason" class="d-sr-only">: {{ reason }}</span>
    </span>
</template>
