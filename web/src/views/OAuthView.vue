<script setup>
/** Provider OAuth2 (plugin oauth2). Il client secret si scrive e non si rilegge mai. */
import { reactive, ref } from 'vue';

import { FIELD_LABELS, OAUTH_KEYS, PROVIDERS, oauthKey, oauthPayload, removesClient } from '../admin.js';
import { call, useTask } from '../api/task.js';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';

const loading = useTask();
const task = useTask();
const values = reactive({});
const before = reactive({}); // ultima copia salvata
const secret = ref('');
const loaded = ref(false);
const open = ref('keycloak');
const saved = ref(''); // provider di cui mostrare l'esito
loading.run(async () => {
    const found = await call('system/setting', { list: JSON.stringify(OAUTH_KEYS) });
    Object.assign(values, found);
    Object.assign(before, found);
    loaded.value = true;
});
const put = (list) => call('system/setting', { list: JSON.stringify(list) }, 'PUT');
const callback = (id) => `${window.location.origin}/api/v1/oauth/${id}/callback`;
function toggle(id) {
    open.value = open.value === id ? '' : id;
    secret.value = '';
    saved.value = '';
}
// togliere il client ID cancella il secret: si conferma
const removing = (id) => removesClient(id, values, before);
async function save(id, confirmed = false) {
    if (removing(id) && !confirmed) return;
    saved.value = id;
    const sent = Object.fromEntries(PROVIDERS.find((p) => p.id === id).fields
        .map((f) => [oauthKey(id, f), values[oauthKey(id, f)]]));
    if (await task.run(() => put(oauthPayload(id, values, secret.value, before)), 'Saved.')) {
        Object.assign(before, sent);
        secret.value = '';
    }
}
const policy = () => {
    saved.value = 'policy';
    return task.run(() => put([{ key: 'oauth.ignore_registration_policy',
        value: !!values['oauth.ignore_registration_policy'] }]), 'Saved.');
};
</script>

<template>
    <h1 class="mb-2">Sign-in providers</h1>
    <TaskStatus :task="loading" />
    <template v-if="loaded">
        <label class="ng-check mb-1">
            <input v-model="values['oauth.ignore_registration_policy']" type="checkbox" @change="policy">
            Let provider users register even if registration is closed
        </label>
        <TaskStatus v-if="saved === 'policy'" :task="task" />
        <p class="ng-secondary my-2">
            A provider is enabled when it has a client ID (Keycloak also needs server URL and realm).
        </p>
        <section v-for="p in PROVIDERS" :key="p.id" class="ng-surface pa-3 mb-2" :aria-label="p.name">
            <button type="button" class="ng-link" :aria-expanded="open === p.id" @click="toggle(p.id)">
                {{ p.name }}
            </button>
            <span v-if="values[oauthKey(p.id, 'client_id')]" class="ng-secondary ml-2">configured</span>
            <form v-if="open === p.id" class="ng-form ng-narrowform" @submit.prevent="save(p.id)">
                <p>Authorized redirect URI: <code class="ng-id">{{ callback(p.id) }}</code></p>
                <label v-for="f in p.fields" :key="f" class="ng-field">{{ FIELD_LABELS[f] }}
                    <input v-model="values[oauthKey(p.id, f)]" class="ng-input" autocomplete="off">
                </label>
                <label class="ng-field">Client secret
                    <input v-model="secret" type="password" class="ng-input" autocomplete="new-password"
                           placeholder="Leave empty to keep the stored secret">
                </label>
                <div class="ng-buttons">
                    <ConfirmButton v-if="removing(p.id)" :label="`Save ${p.name}…`" confirm="Remove and save"
                                   :question="`Without a client ID the stored client secret is deleted and ${p.name}
                                       sign-in is turned off.`" @confirmed="save(p.id, true)" />
                    <v-btn v-else size="small" color="primary" type="submit" :disabled="task.busy">
                        Save {{ p.name }}
                    </v-btn>
                </div>
                <TaskStatus v-if="saved === p.id" :task="task" />
            </form>
        </section>
    </template>
</template>
