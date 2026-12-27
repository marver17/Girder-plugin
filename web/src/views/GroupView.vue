<script setup>
/**
 * Un gruppo: membri e ruoli, inviti e richieste, dati. `_accessLevel` (1 moderatore, 2 amministratore) serve solo
 * a nascondere i comandi: decide il server.
 */
import { computed, inject, reactive, ref, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { call, useTask } from '../api/task.js';
import { loadUser } from '../auth.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';

const session = inject('session');
const route = useRoute();
const router = useRouter();
const { id } = route.params;
const tab = computed(() => (['invitations', 'settings'].includes(route.params.tab) ? route.params.tab : 'members'));
const base = `group/${encodeURIComponent(id)}`;
const me = session.user._id;
const ROLES = ['Member', 'Moderator', 'Administrator'];

const group = shallowRef(null);
const members = shallowRef([]);
const roles = shallowRef({});
const invited = shallowRef([]);
const requests = shallowRef([]);
const form = reactive({ name: '', description: '', public: false });
const task = useTask();
const level = computed(() => group.value?._accessLevel ?? -1);
const isMember = computed(() => members.value.some((m) => m._id === me));
const isInvited = computed(() => invited.value.some((u) => u._id === me)
    || session.user.groupInvites?.some((i) => i.groupId === id));

async function refresh() {
    group.value = await call(base);
    Object.assign(form, { name: group.value.name, description: group.value.description ?? '',
        public: !!group.value.public });
    const [list, access, pending] = await Promise.all([
        call(`${base}/member`, { limit: 0 }), call(`${base}/access`),
        group.value._accessLevel >= 1 ? call(`${base}/invitation`, { limit: 0 }) : [],
    ]);
    members.value = list;
    // la risposta e' il documento del gruppo: ruoli in access.users, richieste di adesione in requests
    roles.value = Object.fromEntries((access.access?.users ?? []).map((u) => [u.id, u.level]));
    requests.value = access.requests ?? [];
    invited.value = pending;
}
task.run(refresh);

const act = (action, done) => task.run(async () => {
    await action();
    await loadUser().catch(() => {}); // appartenenze e inviti stanno in user/me
    await refresh();
}, done);
// DELETE di Girder: l'utente va nella query
const remove = (userId) => act(() => call(`${base}/member?userId=${userId}`, undefined, 'DELETE'));
// uscire o rifiutare l'invito: si torna all'elenco, il gruppo privato potrebbe non leggersi piu'
const leave = () => task.run(async () => {
    await call(`${base}/member`, undefined, 'DELETE');
    await loadUser().catch(() => {});
    router.push('/groups');
});
const join = () => act(() => call(`${base}/member`, undefined, 'POST'));
const promote = (userId, role) => act(() => call(`${base}/${role}`, { userId }, 'POST'));
const demote = (userId, role) => act(() => call(`${base}/${role}?userId=${userId}`, undefined, 'DELETE'));
function setRole(userId, next) {
    const now = roles.value[userId] ?? 0;
    if (next > 0) promote(userId, next === 2 ? 'admin' : 'moderator');
    else demote(userId, now === 2 ? 'admin' : 'moderator');
}

// --- inviti ---
const search = reactive({ text: '', found: null, level: 0, force: false });
const find = () => task.run(async () => {
    const taken = new Set([...members.value, ...invited.value].map((u) => u._id));
    search.found = (await call('user', { text: search.text, limit: 10 })).filter((u) => !taken.has(u._id));
});
const invite = (userId, extra = {}) => act(async () => {
    await call(`${base}/invitation`, { userId, level: search.level, force: search.force, ...extra }, 'POST');
    search.found = null;
    search.text = '';
}, 'Done.');

const saveGroup = () => act(() => call(base, { ...form }, 'PUT'), 'Group saved.');
const deleted = ref(false);
const removeGroup = () => task.run(async () => {
    await call(base, undefined, 'DELETE');
    deleted.value = true;
    router.replace('/groups');
});
</script>

<template>
    <TaskStatus :task="task" />
    <template v-if="group && !deleted">
        <div class="ng-filters">
            <h1>{{ group.name }}</h1>
            <span class="ng-badge">{{ group.public ? 'Public' : 'Private' }}</span>
            <span class="ml-auto ng-buttons">
                <ConfirmButton v-if="isMember" label="Leave group…" question="Leave this group?" confirm="Leave"
                               @confirmed="leave" />
                <template v-else>
                    <v-btn size="small" color="primary" :disabled="task.busy" @click="join">
                        {{ isInvited ? 'Accept invitation' : 'Request to join' }}
                    </v-btn>
                    <v-btn v-if="isInvited" size="small" variant="text" :disabled="task.busy" @click="leave">
                        Decline
                    </v-btn>
                </template>
            </span>
        </div>
        <p v-if="group.description" class="mb-2">{{ group.description }}</p>
        <v-tabs density="compact" color="primary" class="mb-3">
            <v-tab :to="`/group/${id}`" exact>Members</v-tab>
            <v-tab v-if="level >= 1" :to="`/group/${id}/invitations`">Invitations</v-tab>
            <v-tab v-if="level >= 2" :to="`/group/${id}/settings`">Settings</v-tab>
        </v-tabs>

        <div v-if="tab === 'members'" class="ng-surface">
            <v-table class="ng-table" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Login</th><th scope="col">Name</th><th scope="col">Role</th>
                        <th scope="col"><span class="d-sr-only">Actions</span></th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="m in members" :key="m._id">
                        <td><router-link :to="`/user/${m._id}`">{{ m.login }}</router-link></td>
                        <td>{{ m.firstName }} {{ m.lastName }}</td>
                        <td>
                            <select v-if="level >= 2 && m._id !== me" class="ng-input" :value="roles[m._id] ?? 0"
                                    :aria-label="`Role of ${m.login}`" :disabled="task.busy"
                                    @change="setRole(m._id, Number($event.target.value))">
                                <option v-for="(r, i) in ROLES" :key="r" :value="i">{{ r }}</option>
                            </select>
                            <template v-else>{{ ROLES[roles[m._id] ?? 0] }}</template>
                        </td>
                        <td class="text-right">
                            <ConfirmButton v-if="level >= 1 && m._id !== me" label="Remove…"
                                           :name="`Remove ${m.login}`" :question="`Remove ${m.login} from the group?`"
                                           confirm="Remove" @confirmed="remove(m._id)" />
                        </td>
                    </tr>
                </tbody>
            </v-table>
            <p v-if="!members.length" class="pa-3">No members.</p>
        </div>

        <template v-else-if="tab === 'invitations' && level >= 1">
            <section v-if="requests.length" class="ng-surface pa-3 mb-3">
                <h2 class="ng-h2">Requests to join</h2>
                <ul class="ng-saved">
                    <li v-for="r in requests" :key="r.id" class="ng-buttons">
                        {{ r.login }} <span class="ng-secondary">{{ r.name }}</span>
                        <v-btn size="small" color="primary" :aria-label="`Accept ${r.login}`"
                               @click="invite(r.id, { level: 0 })">Accept</v-btn>
                        <v-btn size="small" variant="text" :aria-label="`Decline ${r.login}`"
                               @click="remove(r.id)">Decline</v-btn>
                    </li>
                </ul>
            </section>
            <section class="ng-surface pa-3 mb-3">
                <h2 class="ng-h2">Invite a user</h2>
                <form class="ng-buttons" @submit.prevent="find">
                    <label class="ng-select">Name or login
                        <input v-model="search.text" type="search" class="ng-input" required>
                    </label>
                    <label class="ng-select">As
                        <select v-model.number="search.level" class="ng-input">
                            <option v-for="(r, i) in ROLES.slice(0, level + 1)" :key="r" :value="i">{{ r }}</option>
                        </select>
                    </label>
                    <label v-if="session.user.admin" class="ng-check">
                        <input v-model="search.force" type="checkbox"> Add without invitation
                    </label>
                    <v-btn size="small" variant="outlined" type="submit">Search</v-btn>
                </form>
                <p v-if="search.found && !search.found.length" role="status">No user to invite found.</p>
                <ul v-else-if="search.found" class="ng-saved">
                    <li v-for="u in search.found" :key="u._id" class="ng-buttons">
                        {{ u.login }} <span class="ng-secondary">{{ u.firstName }} {{ u.lastName }}</span>
                        <v-btn size="small" color="primary" :aria-label="`Invite ${u.login}`" @click="invite(u._id)">
                            {{ search.force ? 'Add' : 'Invite' }}
                        </v-btn>
                    </li>
                </ul>
            </section>
            <section class="ng-surface pa-3">
                <h2 class="ng-h2">Pending invitations</h2>
                <p v-if="!invited.length">None.</p>
                <ul v-else class="ng-saved">
                    <li v-for="u in invited" :key="u._id" class="ng-buttons">
                        {{ u.login }}
                        <v-btn size="small" variant="text" :aria-label="`Withdraw invitation of ${u.login}`"
                               @click="remove(u._id)">Withdraw</v-btn>
                    </li>
                </ul>
            </section>
        </template>

        <template v-else-if="tab === 'settings' && level >= 2">
            <form class="ng-form ng-narrowform" @submit.prevent="saveGroup">
                <label class="ng-field">Name <input v-model="form.name" class="ng-input" required></label>
                <label class="ng-field">Description <input v-model="form.description" class="ng-input"></label>
                <label class="ng-check"><input v-model="form.public" type="checkbox"> Visible to everyone</label>
                <div class="ng-buttons">
                    <v-btn size="small" color="primary" type="submit" :disabled="task.busy">Save group</v-btn>
                </div>
            </form>
            <ConfirmButton label="Delete group…" confirm="Delete" @confirmed="removeGroup"
                           question="Delete this group? Access granted to it is removed." />
        </template>
    </template>
</template>
