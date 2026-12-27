<script setup>
/**
 * Impostazioni di bids_hive: worker, chi puo' lanciare, pannelli, campi dei risultati. I secret dei worker
 * arrivano solo nella risposta che li genera e restano a video finche' non si conferma la copia.
 */
import { reactive, ref, shallowRef } from 'vue';

import {
    DEFAULT_MODES, FS_FIELDS, MRIQC_FIELDS, PANEL_LEVELS, freshSecrets, newWorker, workerRows, workersPayload,
} from '../admin.js';
import { restRequest } from '../api/rest.js';
import { call, useTask } from '../api/task.js';
import TaskStatus from '../components/TaskStatus.vue';
import WorkerRow from '../components/WorkerRow.vue';

const TOOLS = [['mriqc', 'MRIQC', MRIQC_FIELDS, 'diadema.widget_fields_mriqc'],
    ['freesurfer', 'FreeSurfer (recon-all)', FS_FIELDS, 'diadema.widget_fields_freesurfer'],
    ['lstai', 'LST-AI', [], null]];
const task = useTask();
const loaded = ref(false);
const form = reactive({ enabled: {}, fields: {}, modes: {}, users: [] });
const workers = ref([]);
const fresh = shallowRef([]); // secret generati, da copiare
const autotest = ref(true);

function fill(values) {
    workers.value = workerRows(values['diadema.workers']);
}

task.run(async () => {
    const values = await call('bids_hive/settings');
    fill(values);
    const enabled = values['diadema.widget_enabled'] ?? {};
    form.enabled = { mriqc: enabled.mriqc !== false, freesurfer: enabled.freesurfer !== false, lstai: !!enabled.lstai };
    form.fields = Object.fromEntries(TOOLS.filter((t) => t[3]).map((t) => [t[3], values[t[3]] ?? []]));
    form.modes = { ...DEFAULT_MODES, ...values['diadema.panel_modes'] };
    // subito completa (con l'id al posto del nome): un salvataggio anticipato non deve togliere la restrizione
    form.users = (values['diadema.launch_users'] ?? []).map((id) => ({ id, login: id }));
    loaded.value = true;
    form.users.forEach((u) => call(`user/${u.id}`).then((found) => {
        u.login = found.login;
    }, () => {
        u.login = `${u.id} (deleted user)`;
    }));
});

const login = ref('');
const userError = ref('');
async function addUser() {
    userError.value = '';
    const wanted = login.value.trim();
    try {
        const found = (await call('user', { text: wanted, limit: 50 })).find((u) => u.login === wanted);
        if (!found) userError.value = `User "${wanted}" not found.`;
        else {
            if (!form.users.some((u) => u.id === found._id)) form.users.push({ id: found._id, login: found.login });
            login.value = '';
        }
    } catch {
        userError.value = 'User search failed.';
    }
}

const save = () => task.run(async () => {
    const out = await restRequest({ url: 'bids_hive/settings', method: 'PUT', error: null,
        contentType: 'application/json', data: JSON.stringify({
            'diadema.widget_enabled': form.enabled, ...form.fields, 'diadema.panel_modes': form.modes,
            'diadema.launch_users': form.users.map((u) => u.id), 'diadema.workers': workersPayload(workers.value),
        }) });
    const received = out.updated['diadema.workers'] ?? [];
    fresh.value = freshSecrets(fresh.value, received);
    autotest.value = true;
    fill({ 'diadema.workers': received });
}, 'Saved.');
</script>

<template>
    <h1 class="mb-1">Compute nodes</h1>
    <p class="ng-secondary mb-3">Settings of the pipelines, for everyone on this server.</p>

    <div v-if="fresh.length" class="ng-surface pa-3 mb-3" role="status">
        <p><b>Copy each secret now</b> into the worker as <code>WORKER_SECRET</code>. It will not be shown again.</p>
        <label v-for="s in fresh" :key="s.name" class="ng-field">Secret of {{ s.name }}
            <input class="ng-input ng-secretbox" readonly :value="s.secret" @focus="$event.target.select()">
        </label>
        <v-btn size="small" variant="text" @click="fresh = []">I have copied them</v-btn>
    </div>

    <form v-if="loaded" @submit.prevent="save">
        <section class="ng-surface pa-3 mb-3" aria-label="Workers">
            <h2 class="ng-h2">Workers</h2>
            <p class="ng-secondary">
                <b>Girder delivers</b>: for workers in the same network, one job at a time at this URL. Plain http only
                inside a Docker, Kubernetes or private network; elsewhere use https. <b>Worker asks</b>: remote workers
                with no open port, running with <code>WORKER_MODE=pull</code>. The secret is generated on save; disable,
                remove or regenerate (then save) to revoke it.
            </p>
            <p v-if="!workers.length">No workers: jobs stay queued.</p>
            <WorkerRow v-for="(w, i) in workers" :key="w.row" :worker="w" :autotest="autotest"
                       @remove="workers.splice(i, 1)" />
            <v-btn size="small" variant="outlined" @click="autotest = false; workers.push(newWorker())">
                Add worker
            </v-btn>
        </section>

        <section class="ng-surface pa-3 mb-3" aria-label="Who can run pipelines">
            <h2 class="ng-h2">Who can run, cancel and reset pipelines</h2>
            <p class="ng-secondary">Empty list: anyone with write access. Administrators are always allowed.</p>
            <p v-if="!form.users.length">No restriction.</p>
            <ul class="ng-saved">
                <li v-for="(u, i) in form.users" :key="u.id" class="ng-buttons">
                    {{ u.login }}
                    <v-btn size="small" variant="text" :aria-label="`Remove ${u.login} from the list`"
                           @click="form.users.splice(i, 1)">Remove</v-btn>
                </li>
            </ul>
            <div class="ng-buttons">
                <label class="ng-select">User login
                    <input v-model="login" class="ng-input" @keydown.enter.prevent="addUser">
                </label>
                <v-btn size="small" variant="outlined" :disabled="!login.trim()" @click="addUser">Add user</v-btn>
            </div>
            <p v-if="userError" class="ng-bad" role="alert">{{ userError }}</p>
        </section>

        <section class="ng-surface pa-3 mb-3" aria-label="Panels and results">
            <h2 class="ng-h2">Panels and results</h2>
            <div class="ng-filters">
                <label v-for="(text, level) in PANEL_LEVELS" :key="level" class="ng-field">{{ text }} panel
                    <select v-model="form.modes[level]">
                        <option value="open">Open</option>
                        <option value="collapsed">Collapsed</option>
                        <option value="hidden">Hidden</option>
                    </select>
                </label>
            </div>
            <p class="ng-secondary">Results shown in the viewer. An approved manifest decides its own fields.</p>
            <div v-for="[id, name, all, key] in TOOLS" :key="id">
                <label class="ng-check"><input v-model="form.enabled[id]" type="checkbox"> Show {{ name }}</label>
                <details v-if="key">
                    <summary>{{ name }} fields ({{ form.fields[key].length }})</summary>
                    <label v-for="f in all" :key="f" class="ng-check mr-3">
                        <input v-model="form.fields[key]" type="checkbox" :value="f"> {{ f }}
                    </label>
                </details>
            </div>
        </section>
        <v-btn color="primary" type="submit" :disabled="task.busy">Save configuration</v-btn>
    </form>
    <TaskStatus :task="task" />
</template>
