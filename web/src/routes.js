/**
 * Route dell'app: gli stessi percorsi (in hash) della UI di oggi, cosi' i link salvati continuano a valere.
 * `title` = segnaposto per cio' che non e' ancora portato; `public` = si apre senza login.
 */
export const ROUTES = [
    { path: '/', redirect: '/datasets' },
    { path: '/login', name: 'login', public: true },
    { path: '/register', name: 'register', title: 'Create an account', public: true },
    { path: '/reset-password', name: 'resetPassword', title: 'Forgot your password?', public: true },
    { path: '/datasets', name: 'datasets' },
    { path: '/collections', name: 'collections' },
    { path: '/collection/:id', name: 'collection' },
    { path: '/collection/:id/folder/:folderId', name: 'collectionFolder' },
    { path: '/folder/:id', name: 'folder' },
    { path: '/item/:id', name: 'item' },
    { path: '/admin/customize', name: 'customize' },
    { path: '/admin/settings', name: 'settings' },
    { path: '/admin/assetstores', name: 'assetstores' },
    { path: '/admin/jobs', name: 'allJobs' },
    { path: '/users', name: 'users' },
    { path: '/user/:id', name: 'user' },
    { path: '/user/:id/folder/:folderId', name: 'userFolder' },
    { path: '/groups', name: 'groups' },
    { path: '/group/:id/:tab?', name: 'group' },
    { path: '/jobs', name: 'myJobs' },
    { path: '/jobs/user/:id', name: 'jobs' },
    { path: '/job/:id', name: 'job' },
    { path: '/nifti/compare', name: 'viewer' },
    { path: '/nifti/review', name: 'review' },
    { path: '/bids_hive/cohort/:rootId?', name: 'cohort' },
    { path: '/bids_hive/qc', name: 'qc' },
    // link nelle email di Girder: chi li apre non ha ancora una sessione
    { path: '/useraccount/:id/token/:token', name: 'recovery', title: 'Account recovery', public: true },
    { path: '/useraccount/:id/verification/:token', name: 'verification', title: 'Email verification', public: true },
    { path: '/useraccount/:id/:tab', name: 'account' },
    { path: '/plugins/bids_hive/config', name: 'compute' },
    { path: '/plugins/oauth/config', name: 'oauth' },
    { path: '/:rest(.*)*', title: 'Page' },
];
