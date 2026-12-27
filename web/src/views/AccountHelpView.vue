<script setup>
import { inject } from 'vue';
import { useRoute } from 'vue-router';

// registrazione e recupero password: segnaposto finche' non sono portati
const brand = inject('brand');
const route = useRoute();
</script>

<template>
    <h1>{{ route.meta.title }}</h1>
    <p class="mb-3">
        This is not available here yet. Contact your administrator<template v-if="brand.contact">:
            <a :href="`mailto:${brand.contact}`">{{ brand.contact }}</a></template>.
    </p>
    <p><router-link to="/login">Back to sign in</router-link></p>
</template>
