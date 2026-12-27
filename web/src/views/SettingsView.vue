<script setup>
/** Impostazioni di Girder. Le segrete non si leggono mai: si scrivono soltanto. Salva solo cio' che e' cambiato. */
import { reactive, ref, shallowRef } from 'vue';

import { CORE_SETTINGS, readableKeys } from '../admin.js';
import { errorText } from '../api/errors.js';
import { restoreDefaults, saveSettings } from '../api/settings.js';
import { call, useTask } from '../api/task.js';
import CollectionPolicy from '../components/CollectionPolicy.vue';
import ConfirmButton from '../components/ConfirmButton.vue';
import TaskStatus from '../components/TaskStatus.vue';

const task = useTask();
const form = reactive({});
const loaded = shallowRef(null);
const errors = ref({});
const note = ref('');
const load = async () => {
    const values = await call('system/setting', { list: JSON.stringify(readableKeys) });
    Object.assign(form, Object.fromEntries(readableKeys.map((k) => [k, values[k] ?? ''])));
    loaded.value = { ...form, 'core.smtp.password': '' };
    form['core.smtp.password'] = '';
};
task.run(load);

// spegnere l'accesso con password puo' chiudere fuori chi non entra con un provider: si conferma
const lockingOut = () => !!loaded.value?.['core.enable_password_login'] && !form['core.enable_password_login'];
const submit = () => !lockingOut() && save();
const save = () => task.run(async () => {
    note.value = '';
    const result = await saveSettings(loaded.value, { ...form });
    for (const key of result.saved) loaded.value[key] = form[key];
    errors.value = result.errors;
    if (result.saved.includes('core.smtp.password')) {
        form['core.smtp.password'] = '';
        loaded.value['core.smtp.password'] = '';
    }
    const failed = Object.keys(result.errors).length;
    if (failed) note.value = `${failed} setting(s) not saved. See the messages next to the fields.`;
    else note.value = result.saved.length ? 'Saved.' : 'Nothing to save.';
});
const restore = (key) => task.run(async () => {
    errors.value = await restoreDefaults([key]);
    note.value = errors.value[key] ? '' : 'Default restored.';
    // si rilegge solo quella: le modifiche non salvate degli altri campi restano
    const value = key === 'core.smtp.password' ? ''
        : (await call('system/setting', { list: JSON.stringify([key]) }))[key] ?? '';
    form[key] = value;
    loaded.value[key] = value;
});
</script>

<template>
    <h1 class="mb-1">Settings</h1>
    <p class="ng-secondary mb-3">
        Name, homepage and banner are in <router-link to="/admin/customize">Appearance</router-link>.
    </p>
    <CollectionPolicy />
    <form v-if="loaded" @submit.prevent="submit">
        <fieldset v-for="[title, fields] in CORE_SETTINGS" :key="title" class="ng-surface pa-3 mb-3">
            <legend class="ng-h2">{{ title }}</legend>
            <div v-for="f in fields" :key="f.key" class="ng-setting">
                <label v-if="f.type === 'bool'" class="ng-check">
                    <input v-model="form[f.key]" type="checkbox"> {{ f.label }}
                </label>
                <label v-else class="ng-field">{{ f.label }}
                    <select v-if="f.options" v-model="form[f.key]">
                        <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
                    </select>
                    <input v-else-if="f.type === 'number'" v-model.number="form[f.key]" type="number" step="any"
                           class="ng-input">
                    <input v-else-if="f.type === 'secret'" v-model="form[f.key]" type="password" class="ng-input"
                           autocomplete="new-password" placeholder="Stored value is never shown. Type to replace it.">
                    <input v-else v-model="form[f.key]" class="ng-input">
                </label>
                <ConfirmButton label="Default…" :name="`Restore default of ${f.label}`" confirm="Restore"
                               question="Restore the default value?" @confirmed="restore(f.key)" />
                <p v-if="errors[f.key]" class="ng-bad" role="alert">{{ errorText(errors[f.key]) }}</p>
            </div>
        </fieldset>
        <ConfirmButton v-if="lockingOut()" label="Save settings…" confirm="Turn off and save" :disabled="task.busy"
                       question="Turn off password sign-in? Without a working provider nobody can sign in, you
                           included." @confirmed="save" />
        <v-btn v-else color="primary" type="submit" :disabled="task.busy">Save settings</v-btn>
        <span class="ml-3" role="status">{{ note }}</span>
    </form>
    <TaskStatus :task="task" />
</template>
