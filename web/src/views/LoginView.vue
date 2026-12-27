<script setup>
import { inject, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { errorText } from '../api/errors.js';
import { listProviders, loginWithPassword, needsOtp, startOAuth } from '../auth.js';
import { landingPath } from '../branding.js';
import LoginIntro from '../components/LoginIntro.vue';
import { version } from '../../package.json';

const session = inject('session');
const brand = inject('brand');
const router = useRouter();
const providers = ref([]);
const login = ref('');
const password = ref('');
const otp = ref('');
const askOtp = ref(false);
const busy = ref(false);
const error = ref('');
const providerError = ref('');

onMounted(() => {
    listProviders().then(
        (list) => {
            providers.value = list;
        },
        (e) => {
            providerError.value = errorText(e);
        },
    );
});

async function submit() {
    busy.value = true;
    error.value = '';
    try {
        await loginWithPassword(login.value, password.value, askOtp.value ? otp.value : null);
        password.value = '';
        await router.replace(await landingPath());
    } catch (e) {
        if (needsOtp(e) && !askOtp.value) {
            askOtp.value = true;
            error.value = 'Enter the one-time code from your authenticator app, then sign in again.';
        } else {
            error.value = errorText(e);
        }
    } finally {
        busy.value = false;
    }
}
</script>

<template>
    <div class="ng-login">
        <!-- contorni dal template MNI152 (licenza in src/assets): decorazione, niente testo -->
        <div class="ng-brain" aria-hidden="true" />
        <section class="ng-card">
            <h1>Sign in to {{ brand.name }}</h1>
            <v-alert v-if="session.expired" type="warning" class="mb-4" role="status">
                Your session has expired. Sign in again.
            </v-alert>
            <v-alert v-if="providerError" type="warning" class="mb-4" role="alert">
                Single sign-on is not available. {{ providerError }}
            </v-alert>
            <v-btn v-for="p in providers" :key="p.id" color="primary" block class="mb-3" @click="startOAuth(p.url)">
                Sign in with {{ p.name }}
            </v-btn>
            <form v-if="brand.passwordEnabled" @submit.prevent="submit">
                <p v-if="providers.length" class="ng-secondary mb-3">Or use a Girder password.</p>
                <label class="ng-label" for="ng-login">Login or email</label>
                <v-text-field id="ng-login" v-model="login" autocomplete="username" required />
                <label class="ng-label" for="ng-password">Password</label>
                <v-text-field id="ng-password" v-model="password" type="password" autocomplete="current-password"
                              required />
                <template v-if="askOtp">
                    <label class="ng-label" for="ng-otp">One-time code</label>
                    <v-text-field id="ng-otp" v-model="otp" autocomplete="one-time-code" inputmode="numeric" required
                                  autofocus />
                </template>
                <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
                <v-btn type="submit" :color="providers.length ? undefined : 'primary'" :disabled="busy" block>
                    {{ busy ? 'Signing in…' : 'Sign in' }}
                </v-btn>
            </form>
            <p v-if="brand.passwordEnabled" class="ng-help mt-4">
                <router-link v-if="brand.registrationOpen" to="/register">Create an account</router-link>
                <router-link to="/reset-password">Forgot your password?</router-link>
            </p>
            <p class="ng-secondary mt-6">
                About: NeuroGirder {{ version }}<br>
                <!-- unico ringraziamento a Girder nell'app; dicitura fissa, non personalizzabile -->
                <a href="https://girder.readthedocs.io" target="_blank" rel="noopener noreferrer">Powered by Girder · Kitware</a><br>
                <small>Background: MNI152 2009c template, © McConnell Brain Imaging Centre</small>
            </p>
        </section>
        <LoginIntro :brand="brand" />
    </div>
</template>

<style scoped>
/* il modulo a sinistra in una card opaca, il resto della pagina alla sezione */
.ng-login {
    display: grid;
    grid-template-columns: minmax(0, 400px);
    gap: 24px;
    min-height: calc(100vh - 160px);
    align-content: start;
    padding-top: 24px;
}

:global(.v-main:has(.ng-login)) {
    background: rgb(var(--v-theme-mist));
}

.ng-card {
    background: rgb(var(--v-theme-surface));
    border: 1px solid #d3d9e0;
    border-radius: 8px;
    padding: 24px;
}

.ng-card h1 {
    font-size: 24px;
    overflow-wrap: anywhere;
}

.ng-label {
    display: block;
    margin-bottom: 4px;
    font-weight: 700;
}

.ng-help {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
}

.ng-brain {
    position: fixed;
    z-index: -1;
    inset: 72px 24px 24px 440px;
    background: url('../assets/brain-axial.svg') center / contain no-repeat;
    opacity: 0.1;
    mask-image: radial-gradient(closest-side, #000 55%, rgb(0 0 0 / 35%) 100%, transparent 130%);
    pointer-events: none;
}

@media (max-width: 599px) {
    .ng-brain {
        display: none;
    }

    .ng-card {
        padding: 16px;
    }
}
</style>
