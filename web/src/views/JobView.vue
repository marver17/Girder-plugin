<script setup>
import { inject, ref, shallowRef } from 'vue';
import { useRoute } from 'vue-router';

import { errorText } from '../api/errors.js';
import { fetchJob } from '../api/session.js';
import CancelJob from '../components/CancelJob.vue';
import StatusBadge from '../components/StatusBadge.vue';
import {
    MASK_KEY, duration, isActive, jobState, sessionLink, titleWithoutLabel, toolOfType,
} from '../jobs.js';
import { toolName } from '../matrix.js';
import { usePoll } from '../poll.js';
import { cleanLog } from '../session.js';

const route = useRoute();
const masked = localStorage.getItem(MASK_KEY) === '1';
const session = inject('session');
const job = shallowRef(null);
const error = ref('');
const refresh = usePoll(async () => {
    try {
        job.value = await fetchJob(encodeURIComponent(route.params.id));
        error.value = '';
    } catch (e) {
        error.value = errorText(e);
    }
    return job.value ? isActive(job.value) : false;
});
const title = () => (masked ? titleWithoutLabel(job.value) : job.value.title);
const log = () => cleanLog((job.value.log ?? []).join('')) || 'Nothing logged yet.';
const at = (iso) => new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
</script>

<template>
    <p class="mb-2"><router-link :to="`/jobs/user/${session.user._id}`">Jobs</router-link></p>
    <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
    <p v-if="!job && !error" role="status">Loading the job…</p>
    <template v-if="job">
        <h1>{{ title() }}</h1>
        <p v-if="masked" class="ng-secondary">Subject and session are masked in the title. The progress message and the
            log below may still contain them.</p>
        <p class="ng-buttons my-2">
            <StatusBadge :state="jobState(job)" />
            <span>{{ toolName(toolOfType(job.type)) }}</span>
            <span class="ng-secondary">created {{ at(job.created) }}</span>
            <span v-if="duration(job)" class="ng-secondary">running time {{ duration(job) }}</span>
            <router-link v-if="sessionLink(job)" :to="sessionLink(job)">Session folder</router-link>
            <CancelJob v-if="isActive(job)" :job="{ ...job, title: title() }" @done="refresh" />
        </p>
        <p v-if="isActive(job) && job.progress?.message" role="status">
            {{ job.progress.message }}<template v-if="job.progress.total">
                ({{ Math.round((100 * job.progress.current) / job.progress.total) }}%)</template>
        </p>
        <pre class="ng-log" tabindex="0" aria-label="Job log">{{ log() }}</pre>
    </template>
</template>
