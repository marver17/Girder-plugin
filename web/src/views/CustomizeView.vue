<script setup>
import { computed, inject, onMounted, reactive, ref } from 'vue';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import {
    INSTANCE_KEY, KEYS, allCollections, loadSettings, restoreDefaults, saveSettings, toForm, toSettings,
} from '../api/settings.js';
import { makeBranding, upstreamNote } from '../branding.js';
import BrandMark from '../components/BrandMark.vue';
import LoginIntro from '../components/LoginIntro.vue';
import LogoField from '../components/LogoField.vue';
import PoweredBy from '../components/PoweredBy.vue';

const session = inject('session');
const brand = inject('brand');
const refreshBrand = inject('refreshBrand');
// comodita': a decidere e' il server, che risponde 403 a chi non e' amministratore
const isAdmin = Boolean(session.user?.admin);

const form = reactive({});
const loaded = ref(null); // ultimi valori salvati, nella forma delle impostazioni
const collections = ref([]);
const instanceAvailable = ref(true);
const errors = ref({});
const error = ref('');
const done = ref('');
const busy = ref(false);
const confirmRestore = ref(false);
const newLogo = ref('');

const fieldError = (key) => (errors.value[key] ? errorText(errors.value[key]) : '');
const note = (key, extra = '') => [upstreamNote(key, form[key]), extra].filter(Boolean).join(' ');
const NO_EMPTY = 'Girder does not accept an empty value: use "Restore default" to go back.';
const keys = () => KEYS.filter((k) => k !== INSTANCE_KEY || instanceAvailable.value);

async function load() {
    error.value = '';
    try {
        const [values, list, instance] = await Promise.all([
            loadSettings(),
            allCollections(),
            restRequest({ url: 'bids_hive/instance', error: null }).then(() => true, () => false),
        ]);
        collections.value = list;
        instanceAvailable.value = instance;
        Object.assign(form, toForm(values));
        loaded.value = toSettings(form);
    } catch (e) {
        error.value = errorText(e);
    }
}

async function save() {
    busy.value = true;
    done.value = '';
    confirmRestore.value = false;
    const after = toSettings(form);
    if (!instanceAvailable.value) delete after[INSTANCE_KEY];
    const result = await saveSettings(loaded.value, after);
    for (const key of result.saved) loaded.value[key] = after[key];
    errors.value = result.errors;
    const failed = Object.keys(result.errors).length;
    if (failed) done.value = `${failed} setting(s) not saved. See the messages next to the fields.`;
    else done.value = result.saved.length ? 'Saved.' : 'Nothing to save.';
    await refreshBrand();
    busy.value = false;
}

async function restore() {
    busy.value = true;
    done.value = '';
    confirmRestore.value = false;
    errors.value = await restoreDefaults(keys());
    await load();
    await refreshBrand();
    done.value = Object.keys(errors.value).length ? 'Some settings were not restored.' : 'Defaults restored.';
    busy.value = false;
}

// anteprima: le stesse funzioni e gli stessi componenti della barra e del login veri
const preview = computed(() => {
    const settings = toSettings(form);
    return {
        ...makeBranding(settings, settings, settings[INSTANCE_KEY]),
        logo: newLogo.value || brand.logo,
    };
});

onMounted(() => {
    if (isAdmin) load();
});
</script>

<template>
    <template v-if="!isAdmin">
        <h1>403: administrators only</h1>
        <p role="alert">
            Only site administrators can customize this instance.
            <template v-if="brand.contact">
                Ask <a :href="`mailto:${brand.contact}`">{{ brand.contact }}</a> for changes.
            </template>
        </p>
    </template>
    <template v-else>
        <h1>Customize</h1>
        <template v-if="error">
            <v-alert type="error" class="mb-3" role="alert">{{ error }}</v-alert>
            <v-btn @click="load">Try again</v-btn>
        </template>
        <p v-else-if="!loaded" role="status">Loading settings…</p>
        <div v-else class="ng-custom">
            <form class="ng-surface pa-4" novalidate @submit.prevent="save">
                <h2>Identity</h2>
                <v-text-field v-model="form['core.brand_name']" :hint="note('core.brand_name')" persistent-hint label="Brand name"
                              :error-messages="fieldError('core.brand_name')" />
                <v-text-field v-model="form['core.contact_email_address']" label="Contact email" type="email"
                              :hint="note('core.contact_email_address', NO_EMPTY)" persistent-hint
                              :error-messages="fieldError('core.contact_email_address')" />
                <v-text-field v-model="form['core.privacy_notice']" label="Privacy notice link"
                              :hint="note('core.privacy_notice', `Shown only if it starts with https:// or mailto:. ${NO_EMPTY}`)"
                              persistent-hint
                              :error-messages="fieldError('core.privacy_notice')" />
                <div class="ng-color">
                    <input v-model="form['core.banner_color']" type="color" aria-label="Pick environment color">
                    <v-text-field v-model="form['core.banner_color']" label="Environment color"
                                  hint="A thin stripe on the top bar" persistent-hint
                                  :error-messages="fieldError('core.banner_color')" />
                </div>
                <LogoField :brand="brand" @preview="(url) => (newLogo = url)" @changed="refreshBrand" />

                <h2>Sign-in page</h2>
                <v-text-field v-model="form['homepage.header']" :hint="note('homepage.header')" persistent-hint label="Header"
                              :error-messages="fieldError('homepage.header')" />
                <v-text-field v-model="form['homepage.subheader']" :hint="note('homepage.subheader')" persistent-hint label="Subheader"
                              :error-messages="fieldError('homepage.subheader')" />
                <v-textarea v-model="form['homepage.welcome_text']" :hint="note('homepage.welcome_text')" persistent-hint label="Welcome text" rows="2" auto-grow
                            :error-messages="fieldError('homepage.welcome_text')" />
                <v-textarea v-model="form['homepage.markdown']" label="Page text (Markdown)" rows="6"
                            hint="Links must start with https:// or mailto:. HTML and images are removed."
                            :error-messages="fieldError('homepage.markdown')" />

                <h2>Maintenance and landing page</h2>
                <v-alert v-if="!instanceAvailable" type="info" class="mb-3">
                    This server does not provide these settings yet. Update the BIDS Hive plugin to use them.
                </v-alert>
                <fieldset :disabled="!instanceAvailable">
                    <label class="ng-check">
                        <input v-model="form.bannerEnabled" type="checkbox"> Show a maintenance banner
                    </label>
                    <v-text-field v-model="form.bannerText" label="Banner text" :disabled="!instanceAvailable" />
                    <v-text-field v-model="form.bannerUntil" label="Hide after (optional, your local time)"
                                  type="datetime-local" :disabled="!instanceAvailable"
                                  :hint="form.bannerUntilStored && !form.bannerUntil
                                      ? `Stored value kept: ${form.bannerUntilStored}` : ''" persistent-hint />
                    <label class="ng-select">
                        Collection opened after sign-in
                        <select v-model="form.landingCollection">
                            <option value="">List of collections</option>
                            <option v-for="c in collections" :key="c._id" :value="c._id">{{ c.name }}</option>
                        </select>
                    </label>
                </fieldset>
                <v-alert v-if="errors[INSTANCE_KEY]" type="error" class="mb-3" role="alert">
                    Maintenance and landing page not saved. {{ fieldError(INSTANCE_KEY) }}
                </v-alert>

                <div class="ng-actions">
                    <v-btn type="submit" color="primary" :disabled="busy">Save</v-btn>
                    <template v-if="confirmRestore">
                        <span>Reset every field on this page? The app goes back to the NeuroGirder defaults; the logo stays.</span>
                        <v-btn color="error" :disabled="busy" @click="restore">Restore</v-btn>
                        <v-btn variant="text" @click="confirmRestore = false">Keep current</v-btn>
                    </template>
                    <v-btn v-else variant="text" :disabled="busy" @click="confirmRestore = true">
                        Restore default
                    </v-btn>
                </div>
                <p role="status" class="mt-2">{{ done }}</p>
            </form>

            <section class="ng-preview ng-surface pa-4" aria-label="Preview">
                <h2>Preview</h2>
                <div class="ng-frame">
                    <div class="ng-bar">
                        <div v-if="preview.bannerColor" class="ng-stripe" :style="{ background: preview.bannerColor }" />
                        <BrandMark :brand="preview" class="ng-top-brand" />
                    </div>
                    <v-alert v-if="preview.banner" type="warning" class="ma-2">{{ preview.banner }}</v-alert>
                    <div class="pa-3">
                        <p class="ng-title">Sign in to {{ preview.name }}</p>
                        <LoginIntro :brand="preview" />
                        <PoweredBy class="mt-4" />
                    </div>
                </div>
            </section>
        </div>
    </template>
</template>

<style scoped>
.ng-custom {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 32px;
    align-items: start;
}

h2 {
    font-size: 16px;
    margin: 8px 0;
}

fieldset {
    border: 0;
}

.ng-color {
    display: flex;
    gap: 8px;
    align-items: flex-start;
}

.ng-color input {
    width: 40px;
    height: 40px;
}

.ng-color > :last-child {
    flex: 1;
}

.ng-check {
    display: flex;
    gap: 8px;
    margin-bottom: 12px;
}

.ng-select {
    display: grid;
    gap: 4px;
    margin-bottom: 16px;
}

.ng-select select {
    appearance: auto;
    border: 1px solid rgb(var(--v-theme-secondary));
    border-radius: 4px;
    padding: 6px 8px;
    min-width: 0;
}

.ng-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
}

.ng-preview {
    position: sticky;
    top: 60px;
}

.ng-frame {
    border: 1px solid rgb(var(--v-theme-secondary));
}

.ng-bar {
    position: relative;
    display: flex;
    align-items: center;
    min-height: 48px;
    padding: 0 16px;
    background: #fff;
    border-bottom: 1px solid var(--ng-line);
}

.ng-bar .ng-top-brand {
    padding: 0;
}

/* i suggerimenti su piu' righe non devono toccare il campo dopo */
form :deep(.v-input__details) {
    padding-bottom: 10px;
}

.ng-title {
    font-size: 20px;
    font-weight: 600;
    margin-bottom: 8px;
}

@media (max-width: 900px) {
    .ng-custom {
        grid-template-columns: minmax(0, 1fr);
    }

    .ng-preview {
        position: static;
    }
}
</style>
