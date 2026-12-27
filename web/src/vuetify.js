import 'vuetify/styles';

import { createVuetify } from 'vuetify';
// importati per nome: nel bundle finiscono solo quelli usati
import {
    VAlert, VApp, VAppBar, VBtn, VIcon, VList, VListItem, VMain, VMenu, VNavigationDrawer,
    VSkeletonLoader, VTab, VTable, VTabs, VTextarea, VTextField,
} from 'vuetify/components';
import { aliases, mdi } from 'vuetify/iconsets/mdi-svg';

import { theme } from './theme.js';

export default createVuetify({
    components: {
        VAlert, VApp, VAppBar, VBtn, VIcon, VList, VListItem, VMain, VMenu, VNavigationDrawer,
        VSkeletonLoader, VTab, VTable, VTabs, VTextarea, VTextField,
    },
    theme: { defaultTheme: 'neurogirder', themes: { neurogirder: theme } },
    icons: { defaultSet: 'mdi', aliases, sets: { mdi } }, // tracciati SVG, niente font di icone
    defaults: {
        VTextField: { variant: 'outlined', density: 'compact', color: 'primary' },
        VTextarea: { variant: 'outlined', density: 'compact', color: 'primary' },
        VAlert: { variant: 'outlined', density: 'compact' },
    },
});
