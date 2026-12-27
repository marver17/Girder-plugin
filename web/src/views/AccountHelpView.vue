<script setup>
/** Registrazione, password dimenticata, verifica dell'email; con un link dell'email non valido, il motivo. */
import { inject, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { signIn } from '../api/emailLink.js';
import { call, useTask } from '../api/task.js';
import TaskStatus from '../components/TaskStatus.vue';
import UserForm from '../components/UserForm.vue';
import { forgetRoute } from '../returnTo.js';

const brand = inject('brand');
const route = useRoute();
const router = useRouter();
const linkError = window.history.state?.linkError ?? '';
const email = ref('');
const login = ref('');
const created = ref(false);
const reset = useTask();
const verify = useTask();
const sendReset = () => reset.run(() => call('user/password/temporary', { email: email.value }, 'PUT'),
    'Check your email for a link to choose a new password.');
// se Girder ha gia' aperto la sessione (ha messo il cookie) l'app deve risultare connessa
async function registered(user) {
    created.value = true;
    if (user.authToken && await signIn(user)) {
        forgetRoute();
        router.replace('/datasets');
    }
}
const resend = () => verify.run(() => call('user/verification', { login: login.value }, 'POST'),
    'Verification email sent.');
</script>

<template>
    <h1 class="mb-3">{{ route.meta.title }}</h1>
    <v-alert v-if="linkError" type="error" class="mb-3" role="alert">
        This link did not work: {{ linkError }} Ask for a new one.
    </v-alert>
    <template v-if="route.name === 'register'">
        <p v-if="created" role="status">
            Account created. If your administrator requires it, confirm your email or wait for approval, then sign in.
        </p>
        <UserForm v-else action="Create account" @created="registered" />
    </template>
    <template v-else>
        <form class="ng-form ng-narrowform" @submit.prevent="sendReset">
            <label class="ng-field">Email of your account
                <input v-model="email" type="email" class="ng-input" required autocomplete="email">
            </label>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" type="submit" :disabled="reset.busy">Send reset link</v-btn>
            </div>
            <TaskStatus :task="reset" />
        </form>
        <h2 class="ng-h2 mt-4">No verification email?</h2>
        <form class="ng-form ng-narrowform" @submit.prevent="resend">
            <label class="ng-field">Login or email
                <input v-model="login" class="ng-input" required autocomplete="username">
            </label>
            <div class="ng-buttons">
                <v-btn size="small" variant="outlined" type="submit" :disabled="verify.busy">Send it again</v-btn>
            </div>
            <TaskStatus :task="verify" />
        </form>
    </template>
    <p v-if="brand.contact" class="mt-3">Need help? <a :href="`mailto:${brand.contact}`">{{ brand.contact }}</a></p>
    <p class="mt-3"><router-link to="/login">Back to sign in</router-link></p>
</template>
