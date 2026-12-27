<script setup>
/** Chi puo' creare collezioni (`core.collection_create_policy`); gli amministratori sempre. */
import { reactive, ref } from 'vue';

import { call, useTask } from '../api/task.js';
import TaskStatus from './TaskStatus.vue';

const KEY = 'core.collection_create_policy';
const task = useTask();
const loaded = ref(false);
const policy = reactive({ open: false, users: [], groups: [] });
const login = ref('');
const groupId = ref('');
const groups = ref([]);

task.run(async () => {
    const [access, values, all] = await Promise.all([
        call('system/collection_creation_policy/access'),
        call('system/setting', { list: JSON.stringify([KEY]) }),
        call('group', { limit: 0, sort: 'name', sortdir: 1 })]);
    policy.open = !!values[KEY]?.open;
    policy.users = (access.users ?? []).map((u) => ({ id: u.id, name: u.login ?? u.name ?? u.id }));
    policy.groups = (access.groups ?? []).map((g) => ({ id: g.id, name: g.name ?? g.id }));
    groups.value = all;
    loaded.value = true;
});

const addUser = () => task.run(async () => {
    const wanted = login.value.trim();
    const found = (await call('user', { text: wanted, limit: 50 })).find((u) => u.login === wanted);
    if (!found) throw { responseJSON: { message: `User "${wanted}" not found.` }, status: 404 };
    if (!policy.users.some((u) => u.id === found._id)) policy.users.push({ id: found._id, name: found.login });
    login.value = '';
});
function addGroup() {
    const found = groups.value.find((g) => g._id === groupId.value);
    if (found && !policy.groups.some((g) => g.id === found._id)) {
        policy.groups.push({ id: found._id, name: found.name });
    }
    groupId.value = '';
}
const save = () => task.run(() => call('system/setting', { list: JSON.stringify([{ key: KEY, value: {
    open: policy.open, users: policy.users.map((u) => u.id), groups: policy.groups.map((g) => g.id) } }]) }, 'PUT'),
'Saved.');
</script>

<template>
    <section class="ng-surface pa-3 mb-3 ng-form" aria-label="Who can create collections">
        <h2 class="ng-h2">Who can create collections</h2>
        <template v-if="loaded">
            <label class="ng-check"><input v-model="policy.open" type="checkbox"> Every signed-in user</label>
            <p class="ng-secondary">Administrators can always create them.</p>
            <template v-if="!policy.open">
                <p v-if="!policy.users.length && !policy.groups.length">Nobody else.</p>
                <ul class="ng-saved">
                    <li v-for="list in ['users', 'groups']" :key="list">
                        <span v-for="(x, i) in policy[list]" :key="x.id" class="ng-buttons">
                            {{ list === 'users' ? 'User' : 'Group' }} {{ x.name }}
                            <v-btn size="small" variant="text" :aria-label="`Remove ${x.name}`"
                                   @click="policy[list].splice(i, 1)">Remove</v-btn>
                        </span>
                    </li>
                </ul>
                <div class="ng-buttons">
                    <label class="ng-select">User login
                        <input v-model="login" class="ng-input" @keydown.enter.prevent="addUser">
                    </label>
                    <v-btn size="small" variant="outlined" :disabled="!login.trim()" @click="addUser">Add user</v-btn>
                    <label class="ng-select">Group
                        <select v-model="groupId" @change="addGroup">
                            <option value="">Add a group…</option>
                            <option v-for="g in groups" :key="g._id" :value="g._id">{{ g.name }}</option>
                        </select>
                    </label>
                </div>
            </template>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" :disabled="task.busy" @click="save">Save policy</v-btn>
            </div>
        </template>
        <TaskStatus :task="task" />
    </section>
</template>
