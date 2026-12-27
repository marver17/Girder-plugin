// Route da riaprire dopo il login: in sessionStorage, non nell'URL (i filtri della coorte hanno etichette).
const KEY = 'ng.returnTo';

export function rememberRoute(fullPath, storage = globalThis.sessionStorage) {
    storage.setItem(KEY, fullPath);
}

export function forgetRoute(storage = globalThis.sessionStorage) {
    storage.removeItem(KEY);
}

export const peekRoute = (storage = globalThis.sessionStorage) => storage.getItem(KEY);

export function takeRoute(storage = globalThis.sessionStorage) {
    const path = storage.getItem(KEY);
    storage.removeItem(KEY);
    return path;
}
