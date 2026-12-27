<script setup>
defineProps({ brand: { type: Object, required: true } });
</script>

<template>
    <img v-if="brand.logo" class="ng-logo" :src="brand.logo" :alt="brand.name">
    <strong v-else class="ng-brand">{{ brand.name }}</strong>
</template>

<style scoped>
.ng-logo {
    display: block;
    height: 28px;
    max-width: 180px;
    object-fit: contain;
}

.ng-brand {
    overflow-wrap: anywhere;
}
</style>
