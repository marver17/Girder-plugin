<script setup>
/** Gruppi visibili; chi puo' ne crea uno (decide il server). */
import { inject, reactive, ref, shallowRef } from 'vue';
import { useRouter } from 'vue-router';

import { call, useTask } from '../api/task.js';
import TaskStatus from '../components/TaskStatus.vue';

const session = inject('session');
const router = useRouter();
const groups = shallowRef(null);
const task = useTask();
const creating = ref(false);
const draft = reactive({ name: '', description: '', public: false });
task.run(async () => {
    groups.value = await call('group', { limit: 0, sort: 'name', sortdir: 1 });
});
const create = () => task.run(async () => {
    const group = await call('group', { ...draft }, 'POST');
    router.push(`/group/${group._id}`);
});
const membership = (g) => (session.user.groups?.includes(g._id) ? 'Member'
    : session.user.groupInvites?.some((i) => i.groupId === g._id) ? 'Invited' : '');
</script>

<template>
    <div class="ng-filters">
        <h1>Groups</h1>
        <v-btn size="small" color="primary" class="ml-auto" :aria-expanded="creating" @click="creating = !creating">
            New group
        </v-btn>
    </div>
    <form v-if="creating" class="ng-surface pa-4 mb-3 ng-form" @submit.prevent="create">
        <label class="ng-field">Name <input v-model="draft.name" class="ng-input" required></label>
        <label class="ng-field">Description <input v-model="draft.description" class="ng-input"></label>
        <label class="ng-check"><input v-model="draft.public" type="checkbox"> Visible to everyone</label>
        <div class="ng-buttons">
            <v-btn size="small" color="primary" type="submit" :disabled="task.busy">Create group</v-btn>
        </div>
    </form>
    <TaskStatus :task="task" />
    <p v-if="groups && !groups.length" class="ng-surface pa-4">No groups yet.</p>
    <div v-else-if="groups" class="ng-surface">
        <v-table class="ng-table" density="compact">
            <thead><tr><th scope="col">Name</th><th scope="col">Description</th><th scope="col">You</th></tr></thead>
            <tbody>
                <tr v-for="g in groups" :key="g._id">
                    <td><router-link :to="`/group/${g._id}`">{{ g.name }}</router-link></td>
                    <td>{{ g.description }}</td>
                    <td>{{ membership(g) }}</td>
                </tr>
            </tbody>
        </v-table>
    </div>
</template>
