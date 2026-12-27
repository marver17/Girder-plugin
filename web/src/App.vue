<script setup>
import {
    mdiAccountGroupOutline, mdiAccountOutline, mdiApi, mdiCheckDecagramOutline, mdiChevronDoubleLeft, mdiChevronDoubleRight,
    mdiChevronDown, mdiCogOutline, mdiCogPlayOutline, mdiDatabaseOutline, mdiEyeOutline, mdiFolderMultipleOutline,
    mdiHarddisk, mdiKeyOutline, mdiMenu, mdiPlaylistPlay, mdiServerOutline, mdiTableLarge, mdiTuneVariant,
} from '@mdi/js';
import { inject, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useDisplay } from 'vuetify';

import { version } from '../package.json';
import { errorText } from './api/errors.js';
import { logout } from './auth.js';
import BrandMark from './components/BrandMark.vue';
import UploadPanel from './components/UploadPanel.vue';
import { forgetRoute } from './returnTo.js';

const session = inject('session');
const brand = inject('brand');
const router = session.unreachable ? null : useRouter();
const error = ref('');
const { smAndUp } = useDisplay();

// le voci di amministrazione stanno in un gruppo a parte; a decidere i permessi resta il server
const groups = () => [
    {
        items: [
            { label: 'Datasets', to: '/datasets', icon: mdiDatabaseOutline },
            { label: 'Collections', to: '/collections', icon: mdiFolderMultipleOutline },
            { label: 'Viewer', to: '/nifti/compare', icon: mdiEyeOutline },
            { label: 'Cross-dataset table', to: '/bids_hive/cohort', icon: mdiTableLarge },
            { label: 'Visual QC (alpha)', to: '/bids_hive/qc', icon: mdiCheckDecagramOutline },
            { label: 'Jobs', to: `/jobs/user/${session.user._id}`, icon: mdiCogPlayOutline },
            { label: 'Users', to: '/users', icon: mdiAccountOutline },
            { label: 'Groups', to: '/groups', icon: mdiAccountGroupOutline },
        ],
    },
    ...(session.user.admin ? [{
        title: 'Admin',
        items: [
            { label: 'Compute nodes', to: '/plugins/bids_hive/config', icon: mdiServerOutline },
            { label: 'Appearance', to: '/admin/customize', icon: mdiTuneVariant },
            { label: 'Settings', to: '/admin/settings', icon: mdiCogOutline },
            { label: 'Sign-in providers', to: '/plugins/oauth/config', icon: mdiKeyOutline },
            { label: 'Assetstores', to: '/admin/assetstores', icon: mdiHarddisk },
            { label: 'All jobs', to: '/admin/jobs', icon: mdiPlaylistPlay },
            // la pagina Swagger di Girder, fuori dall'app
            { label: 'REST API', href: '/api/v1', icon: mdiApi },
        ],
    }] : []),
];

const SIDE_KEY = 'ng.side';
const wide = ref(localStorage.getItem(SIDE_KEY) === 'wide');
function toggleSide() {
    wide.value = !wide.value;
    localStorage.setItem(SIDE_KEY, wide.value ? 'wide' : 'narrow');
}

async function signOut() {
    error.value = '';
    try {
        await logout();
    } catch (e) {
        error.value = `You are still signed in. ${errorText(e)}`;
        return;
    }
    await router.replace({ name: 'login' });
    forgetRoute();
}

const reload = () => window.location.reload();
</script>

<template>
    <v-app>
        <v-app-bar class="ng-top" flat density="comfortable">
            <!-- colore d'ambiente dell'istanza: solo questa striscia, mai sugli stati -->
            <div v-if="brand.bannerColor" class="ng-stripe" :style="{ background: brand.bannerColor }" />
            <v-menu v-if="session.user && !smAndUp">
                <template #activator="{ props }">
                    <v-btn v-bind="props" :icon="mdiMenu" size="small" class="ml-1" aria-label="Sections" />
                </template>
                <v-list density="compact">
                    <template v-for="g in groups()" :key="g.title ?? ''">
                        <v-list-item v-if="g.title" :subtitle="g.title" />
                        <v-list-item v-for="s in g.items" :key="s.label" :to="s.to" :href="s.href" :title="s.label" />
                    </template>
                </v-list>
            </v-menu>
            <BrandMark :brand="brand" class="ng-top-brand" />
            <template #append>
                <v-menu v-if="session.user">
                    <template #activator="{ props }">
                        <v-btn v-bind="props" variant="text" :append-icon="mdiChevronDown" class="mr-2">
                            <span class="ng-avatar" aria-hidden="true">{{ session.user.login[0] }}</span>
                            {{ session.user.login }}
                        </v-btn>
                    </template>
                    <v-list density="compact">
                        <v-list-item :to="`/useraccount/${session.user._id}/info`" title="Account" />
                        <v-list-item title="Sign out" @click="signOut" />
                        <v-list-item :subtitle="`About: NeuroGirder ${version}`" />
                    </v-list>
                </v-menu>
            </template>
        </v-app-bar>
        <!-- barra laterale da 600 px in su; sotto, le stesse voci nel menu della barra in alto -->
        <v-navigation-drawer v-if="session.user && smAndUp" class="ng-side" :class="{ 'ng-side-wide': wide }"
                             permanent aria-label="Sections" :width="wide ? 216 : 96">
            <template v-for="g in groups()" :key="g.title ?? ''">
                <p v-if="g.title" class="ng-group">{{ g.title }}</p>
                <ul>
                    <li v-for="s in g.items" :key="s.label">
                        <a v-if="s.href" :href="s.href" target="_blank" rel="noopener">
                            <v-icon :icon="s.icon" size="20" />{{ s.label }}</a>
                        <router-link v-else :to="s.to"><v-icon :icon="s.icon" size="20" />{{ s.label }}</router-link>
                    </li>
                </ul>
            </template>
            <template #append>
                <button type="button" class="ng-toggle" :aria-expanded="wide" @click="toggleSide">
                    <v-icon :icon="wide ? mdiChevronDoubleLeft : mdiChevronDoubleRight" size="20" />
                    {{ wide ? 'Collapse' : 'Expand' }}
                </button>
            </template>
        </v-navigation-drawer>
        <!-- fuori dalle viste: l'upload continua cambiando pagina -->
        <UploadPanel v-if="session.user && !session.unreachable" />
        <v-main>
            <v-alert v-if="brand.banner" type="warning" class="ng-banner" role="status">{{ brand.banner }}</v-alert>
            <div class="ng-page">
                <v-alert v-if="error" type="error" class="mb-3" role="alert">{{ error }}</v-alert>
                <v-alert v-if="session.stale" type="info" class="mb-3" role="alert">
                    A new version is available.
                    <v-btn size="small" color="primary" class="ml-3" @click="reload">Reload</v-btn>
                </v-alert>
                <template v-if="session.unreachable">
                    <v-alert type="error" role="alert" class="mb-3">
                        Could not reach Girder. Check the connection and try again.
                    </v-alert>
                    <v-btn color="primary" @click="reload">Try again</v-btn>
                </template>
                <!-- al cambio di utente o di pagina la vista si ricrea: nessun dato passa da uno all'altro; la coorte no,
                     il suo percorso cambia col dataset e ordinamento, colonne e focus devono restare -->
                <router-view v-else v-slot="{ Component, route }">
                    <component :is="Component" :key="route.name === 'login' ? 'login'
                        : `${session.user?._id} ${route.name === 'cohort' ? 'cohort' : route.path}`" />
                </router-view>
            </div>
        </v-main>
    </v-app>
</template>
