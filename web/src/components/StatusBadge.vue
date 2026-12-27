<script setup>
import {
    mdiAlertCircleOutline, mdiCancel, mdiCheckCircle, mdiCircleOutline, mdiCloseCircleOutline, mdiMinus,
    mdiProgressClock,
} from '@mdi/js';
import { computed } from 'vue';

import { badge } from '../matrix.js';

// forma, parola e colore: mai solo il colore; "completed" e' Ink, niente verde
const ICONS = { completed: mdiCheckCircle, running: mdiProgressClock, queued: mdiCircleOutline,
    waiting: mdiAlertCircleOutline, failed: mdiCloseCircleOutline, cancelled: mdiCancel, none: mdiMinus };

const props = defineProps({ state: { type: Object, default: null } });
const b = computed(() => badge(props.state));
</script>

<template>
    <span class="ng-state" :class="`ng-state-${b.kind}`" :tabindex="b.reason ? 0 : undefined"
          :title="b.reason ? `${b.text}: ${b.reason}` : b.text">
        <v-icon :icon="ICONS[b.kind]" size="16" />
        <span :class="{ 'd-sr-only': b.kind === 'none' }">{{ b.text }}</span>
        <span v-if="b.reason" class="d-sr-only">: {{ b.reason }}</span>
    </span>
</template>
