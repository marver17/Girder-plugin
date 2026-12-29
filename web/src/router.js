import { createRouter, createWebHashHistory } from 'vue-router';

import { openEmailLink } from './api/emailLink.js';
import { errorText } from './api/errors.js';
import { getCurrentUser } from './auth.js';
import { forgetRoute, rememberRoute, takeRoute } from './returnTo.js';
import { ROUTES } from './routes.js';
import AccountHelpView from './views/AccountHelpView.vue';
import CollectionsView from './views/CollectionsView.vue';
import CollectionView from './views/CollectionView.vue';
import CustomizeView from './views/CustomizeView.vue';
import DatasetsView from './views/DatasetsView.vue';
import JobsView from './views/JobsView.vue';
import JobView from './views/JobView.vue';
import LoginView from './views/LoginView.vue';
import PlaceholderView from './views/PlaceholderView.vue';

// la matrice porta con se' la tabella di Vuetify: si scarica solo quando serve
const DatasetView = () => import('./views/DatasetView.vue');
// NiiVue pesa: si scarica solo aprendo il viewer
const ViewerView = () => import('./views/ViewerView.vue');
const ItemView = () => import('./views/ItemView.vue');
// pagina a parte: si scarica aprendola
const CohortView = () => import('./views/CohortView.vue');
const QcView = () => import('./views/QcView.vue');
// account e amministrazione: a richiesta
const AccountView = () => import('./views/AccountView.vue');
const UsersView = () => import('./views/UsersView.vue');
const UserView = () => import('./views/UserView.vue');
const GroupsView = () => import('./views/GroupsView.vue');
const GroupView = () => import('./views/GroupView.vue');
const SettingsView = () => import('./views/SettingsView.vue');
const AssetstoresView = () => import('./views/AssetstoresView.vue');
const OAuthView = () => import('./views/OAuthView.vue');
const ComputeView = () => import('./views/ComputeView.vue');
const views = { qc: QcView, account: AccountView, users: UsersView, user: UserView, userFolder: DatasetView, groups: GroupsView,
    group: GroupView, settings: SettingsView, assetstores: AssetstoresView, allJobs: JobsView, oauth: OAuthView,
    compute: ComputeView, recovery: AccountHelpView, verification: AccountHelpView, cohort: CohortView, viewer: ViewerView, review: ViewerView, item: ItemView, datasets: DatasetsView, folder: DatasetView, collectionFolder: DatasetView, login: LoginView, collections: CollectionsView, collection: CollectionView, jobs: JobsView, myJobs: JobsView, job: JobView, customize: CustomizeView,
    register: AccountHelpView, resetPassword: AccountHelpView };

// una funzione, non un modulo gia' pronto: la history legge l'URL, che prima va ripulito dal token
export function createAppRouter() {
    const router = createRouter({
        history: createWebHashHistory(),
        routes: ROUTES.map((route) => (route.redirect ? route : {
            path: route.path,
            name: route.name,
            component: views[route.name] ?? PlaceholderView,
            meta: { title: route.title, public: route.public },
        })),
    });
    router.beforeEach(async (to) => {
        // link delle email: si usano qui, e il token sparisce dall'URL anche se non vale piu'
        if (to.name === 'recovery' || to.name === 'verification') {
            const { id, token } = to.params;
            if (token === 'invalid') return true;
            try {
                const path = await openEmailLink(to.name, id, token);
                forgetRoute(); // una pagina rimasta da prima non deve scavalcare il link
                return { path, replace: true };
            } catch (e) {
                return { name: to.name, params: { id, token: 'invalid' }, state: { linkError: errorText(e) },
                    replace: true };
            }
        }
        if (getCurrentUser()) {
            // appena entrati si torna dove si stava andando
            const back = takeRoute();
            if (back && back !== to.fullPath) return back;
            return to.name === 'login' ? '/' : true;
        }
        if (to.meta.public) return true;
        if (to.path !== '/datasets') rememberRoute(to.fullPath);
        return { name: 'login' };
    });
    return router;
}
