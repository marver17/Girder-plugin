<script setup>
import { useRoute } from 'vue-router';

const route = useRoute();
</script>

<template>
    <h1>{{ route.meta.title }}</h1>
    <p class="ng-surface pa-4">Coming soon. This page is not available yet.</p>
</template>
