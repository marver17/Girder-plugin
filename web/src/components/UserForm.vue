<script setup>
/** Nuovo account: lo usano la registrazione e l'amministratore. La password va nel corpo, mai nell'URL. */
import { reactive } from 'vue';

import { call, useTask } from '../api/task.js';
import TaskStatus from './TaskStatus.vue';

defineProps({ action: { type: String, required: true } });
const emit = defineEmits(['created']);
const FIELDS = [['login', 'Login', 'text', 'username'], ['email', 'Email', 'email', 'email'],
    ['firstName', 'First name', 'text', 'given-name'], ['lastName', 'Last name', 'text', 'family-name'],
    ['password', 'Password', 'password', 'new-password']];
const form = reactive(Object.fromEntries(FIELDS.map(([k]) => [k, ''])));
const task = useTask();
const submit = () => task.run(async () => {
    const user = await call('user', { ...form }, 'POST');
    Object.keys(form).forEach((k) => {
        form[k] = '';
    });
    emit('created', user);
});
</script>

<template>
    <form class="ng-form ng-narrowform" @submit.prevent="submit">
        <label v-for="[name, text, type, complete] in FIELDS" :key="name" class="ng-field">
            {{ text }}
            <input v-model="form[name]" :type="type" class="ng-input" required :autocomplete="complete">
        </label>
        <div class="ng-buttons">
            <v-btn size="small" color="primary" type="submit" :disabled="task.busy">{{ action }}</v-btn>
        </div>
        <TaskStatus :task="task" />
    </form>
</template>
