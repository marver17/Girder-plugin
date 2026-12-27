<script setup>
/** Utenti: elenco e ricerca; l'amministratore crea, abilita, promuove ed elimina. */
import { inject, ref, shallowRef } from 'vue';

import { call, useTask } from '../api/task.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';
import UserForm from '../components/UserForm.vue';

const session = inject('session');
const isAdmin = !!session.user.admin;
const PAGE = 50;
const text = ref('');
const limit = ref(PAGE);
const users = shallowRef(null);
const task = useTask();
const creating = ref(false);
const fetchUsers = async () => {
    users.value = await call('user', { ...(text.value.trim() && { text: text.value.trim() }), limit: limit.value,
        sort: 'login', sortdir: 1 });
};
const load = () => task.run(fetchUsers);
load();
const more = () => {
    limit.value += PAGE;
    load();
};
// la route di Girder vuole sempre nome, cognome ed email
const change = (u, patch, done) => task.run(async () => {
    await call(`user/${u._id}`, { firstName: u.firstName, lastName: u.lastName, email: u.email, ...patch }, 'PUT');
    await fetchUsers();
}, done);
const remove = (u) => task.run(async () => {
    await call(`user/${u._id}`, undefined, 'DELETE');
    await fetchUsers();
}, `${u.login} deleted.`);
function created() {
    creating.value = false;
    load();
}
</script>

<template>
    <h1 class="mb-2">Users</h1>
    <form class="ng-filters" @submit.prevent="load">
        <label class="ng-select">Search <input v-model="text" type="search" class="ng-input"></label>
        <v-btn size="small" variant="outlined" type="submit">Search</v-btn>
        <v-btn v-if="isAdmin" size="small" color="primary" class="ml-auto" :aria-expanded="creating"
               @click="creating = !creating">New user</v-btn>
    </form>
    <div v-if="creating" class="ng-surface pa-4 mb-3">
        <UserForm action="Create user" @created="created" />
    </div>
    <TaskStatus :task="task" />
    <p v-if="users && !users.length" class="ng-surface pa-4">No user found.</p>
    <div v-else-if="users" class="ng-surface">
        <v-table class="ng-table" density="compact">
            <thead>
                <tr>
                    <th scope="col">Login</th><th scope="col">Name</th>
                    <template v-if="isAdmin">
                        <th scope="col">Email</th><th scope="col">Account</th><th scope="col">Role</th>
                        <th scope="col"><span class="d-sr-only">Actions</span></th>
                    </template>
                </tr>
            </thead>
            <tbody>
                <tr v-for="u in users" :key="u._id">
                    <td><router-link :to="`/user/${u._id}`">{{ u.login }}</router-link></td>
                    <td>{{ u.firstName }} {{ u.lastName }}</td>
                    <template v-if="isAdmin">
                        <td>{{ u.email }}</td>
                        <td>{{ u.status === 'disabled' ? 'Disabled' : u.status === 'pending' ? 'Waiting approval'
                            : 'Enabled' }}</td>
                        <td>{{ u.admin ? 'Administrator' : 'User' }}</td>
                        <td class="text-right text-no-wrap">
                            <router-link :to="`/useraccount/${u._id}/info`">Edit</router-link>
                            <!-- su se stessi niente: ci si chiuderebbe fuori -->
                            <template v-if="u._id !== session.user._id">
                                <v-btn size="small" variant="text" :disabled="task.busy"
                                       :aria-label="`${u.status === 'enabled' ? 'Disable' : 'Enable'} ${u.login}`"
                                       @click="change(u, { status: u.status === 'enabled' ? 'disabled' : 'enabled' },
                                                      `${u.login} updated.`)">
                                    {{ u.status === 'enabled' ? 'Disable' : 'Enable' }}
                                </v-btn>
                                <ConfirmButton :label="u.admin ? 'Remove admin…' : 'Make admin…'"
                                               :name="`${u.admin ? 'Remove admin from' : 'Make admin'} ${u.login}`"
                                               :question="u.admin ? `Remove administrator rights from ${u.login}?`
                                                   : `Give ${u.login} full control of this server?`"
                                               confirm="Yes" @confirmed="change(u, { admin: !u.admin },
                                                                                `${u.login} updated.`)" />
                                <ConfirmButton label="Delete…" :name="`Delete user ${u.login}`" confirm="Delete"
                                               :question="`Delete ${u.login} and their personal folders?`"
                                               @confirmed="remove(u)" />
                            </template>
                        </td>
                    </template>
                </tr>
            </tbody>
        </v-table>
    </div>
    <v-btn v-if="users?.length === limit" class="mt-3" @click="more">Show more</v-btn>
</template>
