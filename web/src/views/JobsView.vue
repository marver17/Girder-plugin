<script setup>
import { inject, ref, shallowRef } from 'vue';
import { useRoute } from 'vue-router';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import CancelJob from '../components/CancelJob.vue';
import StatusBadge from '../components/StatusBadge.vue';
import { day } from '../format.js';
import { duration, giveUp, isActive, jobState, sessionLink, toolOfType } from '../jobs.js';
import { toolName } from '../matrix.js';
import { usePoll } from '../poll.js';

const route = useRoute();
const session = inject('session');
const userId = route.params.id;
// job/all e' di ogni utente autenticato, filtrato dal server per permessi; il menu lo mostra agli amministratori
const everyone = route.name === 'allJobs';
const PAGE = 50;
const limit = ref(PAGE);
const jobs = shallowRef(null);
const error = ref('');

let failures = 0;
const stopped = ref(false);
// i nomi di chi ha lanciato, una volta sola; senza, resta il link
const logins = shallowRef({});
if (everyone) {
    restRequest({ url: 'user', data: { limit: 0 }, error: null }).then((users) => {
        logins.value = Object.fromEntries(users.map((u) => [u._id, u.login]));
    }, () => {});
}
const refresh = usePoll(async () => {
    try {
        jobs.value = await restRequest({ url: everyone ? 'job/all' : 'job', error: null,
            data: { ...(!everyone && { userId }), limit: limit.value, sort: 'created', sortdir: -1 } });
        error.value = '';
        failures = 0;
        stopped.value = false;
    } catch (e) {
        error.value = errorText(e);
        stopped.value = giveUp(e.status, ++failures);
        return !stopped.value;
    }
    return jobs.value.some(isActive);
});
const retry = () => {
    failures = 0;
    refresh();
};
const more = () => {
    limit.value += PAGE;
    refresh();
};
</script>

<template>
    <h1 class="mb-3">{{ everyone ? 'All jobs' : userId === session.user._id ? 'Your jobs' : 'Jobs' }}</h1>
    <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
    <v-btn v-if="stopped" size="small" class="mb-3" @click="retry">Try again</v-btn>
    <p v-if="!jobs && !error" role="status">Loading jobs…</p>
    <p v-else-if="jobs && !jobs.length" class="ng-surface pa-4">
        No jobs yet. Run a pipeline from a session of a dataset.
    </p>
    <div v-else-if="jobs" class="ng-surface">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Job</th>
                    <th v-if="everyone" scope="col">Launched by</th>
                    <th scope="col">Pipeline</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col">Duration</th>
                    <th scope="col"><span class="d-sr-only">Actions</span></th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="j in jobs" :key="j._id">
                    <td>
                        <router-link :to="`/job/${j._id}`">{{ j.title }}</router-link>
                        <router-link v-if="sessionLink(j)" class="ml-2 ng-secondary" :to="sessionLink(j)">
                            session folder
                        </router-link>
                    </td>
                    <td v-if="everyone">
                        <router-link v-if="j.userId" :to="`/user/${j.userId}`">{{ logins[j.userId] ?? 'User' }}</router-link>
                    </td>
                    <td>{{ toolName(toolOfType(j.type)) }}</td>
                    <td>
                        <StatusBadge :state="jobState(j)" />
                        <div v-if="jobState(j).message" class="ng-secondary">{{ jobState(j).message }}</div>
                    </td>
                    <td class="text-no-wrap">{{ day(j.created) }}</td>
                    <td class="text-no-wrap">{{ duration(j) || '—' }}</td>
                    <td><CancelJob v-if="isActive(j)" :job="j" @done="refresh" /></td>
                </tr>
            </tbody>
        </v-table>
    </div>
    <v-btn v-if="jobs?.length === limit" class="mt-3" @click="more">Show more</v-btn>
</template>
