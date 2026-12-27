<script setup>
/** Un utente e le sue cartelle personali. */
import { inject, shallowRef } from 'vue';
import { useRoute } from 'vue-router';

import { call, useTask } from '../api/task.js';
import FolderBrowser from '../components/FolderBrowser.vue';
import TaskStatus from '../components/TaskStatus.vue';

const session = inject('session');
const { id } = useRoute().params;
const user = shallowRef(null);
const task = useTask();
task.run(async () => {
    const u = await call(`user/${encodeURIComponent(id)}`);
    user.value = { _id: u._id, name: [u.firstName, u.lastName].filter(Boolean).join(' ') || u.login,
        public: u.public };
});
</script>

<template>
    <TaskStatus :task="task" />
    <template v-if="user">
        <p v-if="id === session.user._id || session.user.admin" class="mb-2">
            <router-link :to="`/useraccount/${id}/info`">Account settings</router-link>
        </p>
        <FolderBrowser type="user" :doc="user" />
    </template>
</template>
