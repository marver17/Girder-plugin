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
    { path: '/collection/:id', title: 'Collection' },
    { path: '/collection/:id/folder/:folderId', name: 'collectionFolder' },
    { path: '/folder/:id', name: 'folder' },
    { path: '/item/:id', title: 'Item' },
    { path: '/admin/customize', name: 'customize' },
    { path: '/users', title: 'Users' },
    { path: '/user/:id', title: 'User' },
    { path: '/user/:id/folder/:folderId', title: 'Folder' },
    { path: '/groups', title: 'Groups' },
    { path: '/group/:id/:tab?', title: 'Group' },
    { path: '/jobs/user/:id', title: 'Jobs' },
    { path: '/job/:id', title: 'Job' },
    { path: '/nifti/compare', name: 'viewer' },
    { path: '/nifti/review', title: 'Image review' },
    { path: '/bids_hive/cohort/:rootId?', title: 'Cross-dataset table' },
    { path: '/bids_hive/qc', title: 'Visual QC (alpha)' },
    // link nelle email di Girder: chi li apre non ha ancora una sessione
    { path: '/useraccount/:id/token/:token', title: 'Account recovery', public: true },
    { path: '/useraccount/:id/verification/:token', title: 'Email verification', public: true },
    { path: '/useraccount/:id/:tab', title: 'Account' },
    { path: '/plugins/bids_hive/config', title: 'Compute nodes' },
    { path: '/plugins/oauth/config', title: 'Sign-in providers' },
    { path: '/:rest(.*)*', title: 'Page' },
];
