import { createRouter, createWebHashHistory } from 'vue-router';

import { getCurrentUser } from './auth.js';
import { rememberRoute, takeRoute } from './returnTo.js';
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
const views = { cohort: CohortView, viewer: ViewerView, review: ViewerView, item: ItemView, datasets: DatasetsView, folder: DatasetView, collectionFolder: DatasetView, login: LoginView, collections: CollectionsView, collection: CollectionView, jobs: JobsView, job: JobView, customize: CustomizeView,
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
    router.beforeEach((to) => {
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
