<script setup>
import { onMounted, shallowRef, ref } from 'vue';
import { useRoute } from 'vue-router';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import FolderBrowser from '../components/FolderBrowser.vue';

const route = useRoute();
const doc = shallowRef(null);
const error = ref('');
onMounted(async () => {
    try {
        doc.value = await restRequest({ url: `collection/${encodeURIComponent(route.params.id)}`, error: null });
    } catch (e) {
        error.value = errorText(e);
    }
});
</script>

<template>
    <v-alert v-if="error" type="error" role="alert">{{ error }}</v-alert>
    <p v-else-if="!doc" role="status">Loading collection…</p>
    <FolderBrowser v-else type="collection" :doc="doc" />
</template>
