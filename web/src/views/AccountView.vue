<script setup>
/** Account: profilo, password e chiavi API (il proprio, o di un altro per l'amministratore: decide il server). */
import { computed, inject, reactive, ref, shallowRef } from 'vue';
import { useRoute } from 'vue-router';

import { apiKeyRow } from '../admin.js';
import { forgetTemporary, temporaryLogin, temporaryToken } from '../api/emailLink.js';
import { restRequest } from '../api/rest.js';
import { call, useTask } from '../api/task.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';
import { day } from '../format.js';

const route = useRoute();
const session = inject('session');
const { id } = route.params;
const tab = computed(() => (['password', 'keys', 'otp'].includes(route.params.tab) ? route.params.tab : 'info'));
const own = id === session.user._id;
const task = useTask();

// --- profilo ---
const profile = reactive({ firstName: '', lastName: '', email: '', login: '', loaded: false });
if (tab.value === 'info') {
    task.run(async () => {
        const u = await call(`user/${encodeURIComponent(id)}`);
        Object.assign(profile, { firstName: u.firstName, lastName: u.lastName, email: u.email ?? '',
            login: u.login, loaded: true });
    });
}
const saveProfile = () => task.run(() => {
    const { firstName, lastName, email } = profile;
    return call(`user/${id}`, { firstName, lastName, email }, 'PUT');
}, 'Profile saved.');

// --- password ---
const pw = reactive({ old: '', next: '', again: '' });
const temporary = ref(temporaryToken(id)); // arrivato dal link dell'email: non serve la password attuale
const savePassword = () => task.run(async () => {
    if (pw.next !== pw.again) throw { responseJSON: { message: 'The two new passwords are not the same.' } };
    try {
        if (own) await call('user/password', { old: temporary.value || pw.old, new: pw.next }, 'PUT');
        else await call(`user/${id}/password`, { password: pw.next }, 'PUT');
    } catch (e) {
        // il token del link non vale piu' (scaduto): si torna a chiedere la password attuale
        if (temporary.value && [401, 403].includes(e.status)) {
            temporary.value = '';
            forgetTemporary();
        }
        throw e;
    }
    Object.assign(pw, { old: '', next: '', again: '' });
    temporary.value = '';
    forgetTemporary();
}, 'Password changed.');

// --- codici monouso (OTP del core): il segreto sta solo nella risposta che lo genera, e in memoria ---
const otp = reactive({ enabled: null, uri: '', code: '' });
const otpSecret = computed(() => new URLSearchParams(otp.uri.split('?')[1] ?? '').get('secret') ?? '');
const loadOtp = async () => {
    otp.enabled = !!(await call(`user/${encodeURIComponent(id)}`)).otp;
};
if (tab.value === 'otp') task.run(loadOtp);
const startOtp = () => task.run(async () => {
    otp.uri = (await call(`user/${id}/otp`, undefined, 'POST')).totpUri;
});
const finishOtp = () => task.run(async () => {
    await restRequest({ url: `user/${id}/otp`, method: 'PUT', error: null,
        headers: { 'Girder-OTP': otp.code.replace(/\s/g, '') } });
    Object.assign(otp, { enabled: true, uri: '', code: '' });
}, 'Two-factor sign-in is on.');
const removeOtp = () => task.run(async () => {
    await call(`user/${id}/otp`, undefined, 'DELETE');
    Object.assign(otp, { enabled: false, uri: '', code: '' });
}, 'Two-factor sign-in is off.');

// --- chiavi API: il server le restituisce in chiaro nell'elenco, qui si tolgono subito ---
const keys = shallowRef(null);
const scopes = shallowRef([]);
const draft = reactive({ name: '', days: '', custom: false, scope: [] });
const created = ref(null); // { name, key }: si vede una volta
const loadKeys = async () => {
    keys.value = (await call('api_key', { userId: id, limit: 0 })).map(apiKeyRow);
};
if (tab.value === 'keys') {
    task.run(async () => {
        const found = await call('token/scopes');
        scopes.value = [...found.custom, ...(session.user.admin ? found.adminCustom ?? [] : [])];
        await loadKeys();
    });
}
const createKey = () => task.run(async () => {
    created.value = null;
    const out = await call('api_key', { name: draft.name,
        ...(draft.days && { tokenDuration: draft.days }),
        ...(draft.custom && { scope: JSON.stringify(draft.scope) }),
        ...(!own && { targetUserId: id }) }, 'POST');
    created.value = { name: out.name, key: out.key };
    Object.assign(draft, { name: '', days: '', custom: false, scope: [] });
    await loadKeys();
});
const setActive = (key) => task.run(async () => {
    await call(`api_key/${key._id}`, { active: !key.active }, 'PUT');
    await loadKeys();
});
const removeKey = (key) => task.run(async () => {
    await call(`api_key/${key._id}`, undefined, 'DELETE');
    await loadKeys();
}, 'API key deleted.');
</script>

<template>
    <h1 class="mb-2">{{ own ? 'Your account' : 'Account' }}</h1>
    <v-tabs density="compact" color="primary" class="mb-3">
        <v-tab :to="`/useraccount/${id}/info`">Profile</v-tab>
        <v-tab :to="`/useraccount/${id}/password`">Password</v-tab>
        <v-tab :to="`/useraccount/${id}/keys`">API keys</v-tab>
        <v-tab :to="`/useraccount/${id}/otp`">Two-factor</v-tab>
    </v-tabs>
    <TaskStatus :task="task" />

    <form v-if="tab === 'info' && profile.loaded" class="ng-form ng-narrowform" @submit.prevent="saveProfile">
        <p class="ng-secondary">Login: {{ profile.login }}</p>
        <label class="ng-field">First name
            <input v-model="profile.firstName" class="ng-input" required autocomplete="given-name">
        </label>
        <label class="ng-field">Last name
            <input v-model="profile.lastName" class="ng-input" required autocomplete="family-name">
        </label>
        <label class="ng-field">Email
            <input v-model="profile.email" type="email" class="ng-input" required autocomplete="email">
        </label>
        <div class="ng-buttons">
            <v-btn size="small" color="primary" type="submit" :disabled="task.busy">Save profile</v-btn>
            <router-link :to="`/user/${id}`">{{ own ? 'Your folders' : 'Folders' }}</router-link>
        </div>
    </form>

    <form v-else-if="tab === 'password'" class="ng-form ng-narrowform" @submit.prevent="savePassword">
        <p v-if="temporary" role="status">Choose a new password for the account <b>{{ temporaryLogin(id) }}</b>.</p>
        <label v-else-if="own" class="ng-field">Current password
            <input v-model="pw.old" type="password" class="ng-input" required autocomplete="current-password">
        </label>
        <label class="ng-field">New password
            <input v-model="pw.next" type="password" class="ng-input" required autocomplete="new-password">
        </label>
        <label class="ng-field">New password again
            <input v-model="pw.again" type="password" class="ng-input" required autocomplete="new-password">
        </label>
        <div class="ng-buttons">
            <v-btn size="small" color="primary" type="submit" :disabled="task.busy">Change password</v-btn>
        </div>
        <p class="ng-secondary">If you sign in through your institution, change the password there.</p>
    </form>

    <div v-else-if="tab === 'otp' && otp.enabled !== null" class="ng-surface pa-4 ng-form ng-narrowform">
        <template v-if="otp.enabled">
            <p>Two-factor sign-in is on: a password sign-in also asks for a one-time code.</p>
            <ConfirmButton label="Turn off…" confirm="Turn off" :disabled="task.busy"
                           question="Sign-in will need only the password." @confirmed="removeOtp" />
        </template>
        <p v-else-if="!own">Two-factor sign-in is off. Only the owner of the account can turn it on.</p>
        <template v-else-if="!otp.uri">
            <p>Add a one-time code from an authenticator app to your password sign-in.</p>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" :disabled="task.busy" @click="startOtp">Set up</v-btn>
            </div>
        </template>
        <form v-else class="ng-form" @submit.prevent="finishOtp">
            <p>Add this account to your authenticator app: open the link on the device that has it, or type the key.
                The key is not shown again.</p>
            <label class="ng-field">Key
                <input class="ng-input ng-secretbox" readonly :value="otpSecret" @focus="$event.target.select()">
            </label>
            <a :href="otp.uri">Open in the authenticator app</a>
            <label class="ng-field">Code shown by the app
                <input v-model="otp.code" class="ng-input" required inputmode="numeric" autocomplete="one-time-code">
            </label>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" type="submit" :disabled="task.busy">Turn on</v-btn>
                <v-btn size="small" variant="text" @click="otp.uri = ''">Cancel</v-btn>
            </div>
        </form>
    </div>

    <template v-else-if="tab === 'keys'">
        <p class="ng-secondary mb-2">
            Keys let scripts and the Python client act as this account. Girder does not list other active sessions:
            deactivating a key ends the sessions created with it.
        </p>
        <div v-if="created" class="ng-surface pa-3 mb-3" role="status">
            <p><b>Copy the key "{{ created.name }}" now.</b> It will not be shown again.</p>
            <input class="ng-input ng-secretbox" readonly :value="created.key" aria-label="New API key"
                   @focus="$event.target.select()">
            <v-btn size="small" variant="text" @click="created = null">I have copied it</v-btn>
        </div>
        <div v-if="keys?.length" class="ng-surface mb-3">
            <v-table class="ng-table" density="compact">
                <thead>
                    <tr>
                        <th scope="col">Name</th><th scope="col">Scope</th><th scope="col">Active</th>
                        <th scope="col">Session length</th><th scope="col">Last used</th>
                        <th scope="col"><span class="d-sr-only">Actions</span></th>
                    </tr>
                </thead>
                <tbody>
                    <tr v-for="k in keys" :key="k._id">
                        <td>{{ k.name }}</td>
                        <td :title="k.scope?.join(', ')">{{ k.scope ? 'Custom' : 'Full access' }}</td>
                        <td>{{ k.active ? 'Yes' : 'No' }}</td>
                        <td>{{ k.tokenDuration ? `${k.tokenDuration} days` : 'Default' }}</td>
                        <td>{{ day(k.lastUse) || 'Never' }}</td>
                        <td class="text-right">
                            <v-btn size="small" variant="text" :disabled="task.busy"
                                   :aria-label="`${k.active ? 'Deactivate' : 'Activate'} ${k.name}`"
                                   @click="setActive(k)">{{ k.active ? 'Deactivate' : 'Activate' }}</v-btn>
                            <ConfirmButton label="Delete…" :name="`Delete key ${k.name}`" confirm="Delete"
                                           question="Scripts using this key stop working." @confirmed="removeKey(k)" />
                        </td>
                    </tr>
                </tbody>
            </v-table>
        </div>
        <p v-else-if="keys" class="ng-surface pa-4 mb-3">No API keys yet.</p>
        <h2 class="ng-h2">New API key</h2>
        <form class="ng-form ng-narrowform" @submit.prevent="createKey">
            <label class="ng-field">Name <input v-model="draft.name" class="ng-input" required></label>
            <label class="ng-field">Sessions expire after (days; empty: default)
                <input v-model="draft.days" type="number" min="1" step="any" class="ng-input">
            </label>
            <label class="ng-check"><input v-model="draft.custom" type="checkbox"> Limit what the key can do</label>
            <fieldset v-if="draft.custom">
                <legend>Allowed</legend>
                <label v-for="s in scopes" :key="s.id" class="ng-check ng-block">
                    <input v-model="draft.scope" type="checkbox" :value="s.id"> {{ s.name }}
                    <small class="ng-secondary">{{ s.description }}</small>
                </label>
            </fieldset>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" type="submit"
                       :disabled="task.busy || (draft.custom && !draft.scope.length)">Create key</v-btn>
            </div>
        </form>
    </template>
</template>
