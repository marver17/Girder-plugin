<script setup>
import { computed } from 'vue';

import { safeHref } from '../branding.js';
import { renderMarkdown } from '../markdown.js';

const props = defineProps({ brand: { type: Object, required: true } });
const welcome = computed(() => renderMarkdown(props.brand.welcome));
const body = computed(() => renderMarkdown(props.brand.markdown));
</script>

<template>
    <div class="ng-intro">
        <p v-if="brand.header" class="ng-header">{{ brand.header }}</p>
        <p v-if="brand.subheader" class="ng-secondary">{{ brand.subheader }}</p>
        <!-- eslint-disable-next-line vue/no-v-html : solo l'uscita di renderMarkdown -->
        <div v-if="welcome" class="ng-markdown" v-html="welcome" />
        <!-- eslint-disable-next-line vue/no-v-html -->
        <div v-if="body" class="ng-markdown" v-html="body" />
        <p v-if="brand.contact || safeHref(brand.privacy)" class="ng-contacts">
            <span v-if="brand.contact">Contact: <a :href="`mailto:${brand.contact}`">{{ brand.contact }}</a></span>
            <a v-if="safeHref(brand.privacy)" :href="brand.privacy" target="_blank" rel="noopener noreferrer">
                Privacy notice
            </a>
        </p>
    </div>
</template>

<style scoped>
.ng-intro {
    max-width: 70ch;
    overflow-wrap: anywhere;
}

.ng-header {
    font-size: 16px;
    font-weight: 600;
}

.ng-contacts {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    margin-top: 16px;
}

.ng-markdown :deep(:is(p, ul, ol, pre, table, blockquote)) {
    margin: 0 0 8px;
}

.ng-markdown :deep(:is(ul, ol)) {
    padding-left: 20px;
}

.ng-markdown :deep(:is(h1, h2, h3, h4, h5, h6)) {
    font-size: 16px;
    margin: 12px 0 4px;
}

.ng-markdown :deep(pre) {
    overflow-x: auto;
    font-family: var(--ng-mono);
}
</style>
