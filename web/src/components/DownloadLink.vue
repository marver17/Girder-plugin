<script setup>
/** Link di download; se e' grande prima dice quanto, e si conferma. `size` in byte, se si sa. */
import { computed, ref } from 'vue';

import { BIG_BYTES } from '../api/download.js';
import { size as readable } from '../format.js';

const props = defineProps({
    href: { type: String, default: null }, // null: troppe voci per un solo download
    label: { type: String, required: true },
    size: { type: Number, default: null },
    atLeast: { type: Boolean, default: false }, // la dimensione vera e' maggiore o ignota: si conferma sempre
});
const risky = computed(() => props.atLeast || props.size > BIG_BYTES);
const confirming = ref(false);
</script>

<template>
    <span class="ng-download-link">
        <span v-if="!href" class="ng-secondary">Too many items for one download: select fewer.</span>
        <template v-else-if="risky && !confirming">
            <v-btn size="small" variant="outlined" @click.stop="confirming = true">
                {{ atLeast || size === null ? label : `${label} (${readable(size)})` }}
            </v-btn>
        </template>
        <template v-else>
            <span v-if="confirming" role="alert">
                {{ !atLeast ? `This is ${readable(size)}.` : size ? `This is at least ${readable(size)}.`
                    : 'The size is not known.' }} Check the free space on your disk before you start.
            </span>
            <v-btn size="small" variant="outlined" :href="href" download @click="confirming = false">
                {{ confirming ? 'Download anyway' : size === null ? label : `${label} (${readable(size)})` }}
            </v-btn>
        </template>
    </span>
</template>
