/**
 * Sessione dell'utente: token dal ritorno OAuth, utente corrente, 401 e scadenza senza 401.
 * I permessi li decide il server: qui si sa solo chi e' l'utente.
 */
import events from './api/events.js';
import { TOKEN_KEY, getToken, restRequest } from './api/rest.js';

let user = null;

export const getCurrentUser = () => user;

// segna che il giro OAuth e' partito da questa scheda
const OAUTH_FLAG = 'ng.oauth';
// chiavi per utente lasciate dai web client (BatchPanel)
const USER_KEY_PREFIXES = ['diadema.batch.'];

/**
 * Da chiamare prima di tutto: toglie `girderToken` dall'URL (e dalla cronologia). Lo salva solo se il login
 * OAuth e' partito da qui: un link col token di un altro farebbe lavorare l'utente in quell'account.
 * Ritorna true se il token e' stato accettato.
 */
export function takeTokenFromUrl(win = window) {
    const url = new URL(win.location.href);
    if (!url.searchParams.has(TOKEN_KEY)) {
        // OAuth abbandonato: il segno non deve far accettare piu' tardi il token di un link
        win.sessionStorage.removeItem(OAUTH_FLAG);
        return false;
    }
    const token = url.searchParams.get(TOKEN_KEY);
    url.searchParams.delete(TOKEN_KEY);
    win.history.replaceState(null, '', url.pathname + url.search + url.hash);
    const started = win.sessionStorage.getItem(OAUTH_FLAG);
    win.sessionStorage.removeItem(OAUTH_FLAG);
    if (!token || !started) return false;
    win.localStorage.setItem(TOKEN_KEY, token);
    return true; // appena rientrati dal provider
}

/** Provider OAuth attivi, con l'URL che riporta a questa pagina (senza route: non deve arrivare a Keycloak). */
export function listProviders(win = window) {
    return restRequest({
        url: 'oauth/provider',
        data: { redirect: win.location.origin + win.location.pathname, list: true },
        error: null,
    });
}

export function startOAuth(url, win = window) {
    win.sessionStorage.setItem(OAUTH_FLAG, '1');
    win.location.assign(url);
}

// g:login a ogni cambio di utente: i moduli condivisi svuotano le loro cache (volumeCache)
function setUser(next) {
    const changed = (user?._id ?? null) !== (next?._id ?? null);
    user = next;
    if (changed) events.trigger('g:login', next);
}

/** Chiude la sessione locale; `returnTo` e' la route da riaprire dopo il login. */
export function expire() {
    if (!user && !getToken()) return; // gia' chiusa: piu' 401 insieme, un solo avviso
    globalThis.localStorage.removeItem(TOKEN_KEY);
    setUser(null);
    events.trigger('g:sessionExpired', { returnTo: globalThis.location?.hash ?? '' });
}

/**
 * Chiede `user/me`. Con un token scaduto Girder risponde 200 e null (non 401): e' trattato come un 401.
 * Se la richiesta fallisce (rete, 500) la sessione resta com'e' e l'errore arriva a chi chiama.
 */
export async function loadUser() {
    const token = getToken();
    const next = await restRequest({ url: 'user/me', error: null });
    if (getToken() !== token) return user; // nel frattempo la sessione e' cambiata: risposta vecchia
    if (next) setUser(next);
    else expire();
    return user;
}

/** Aggancia 401 e ritorno sulla pagina, poi carica l'utente. */
export function startSession(doc = document) {
    events.on('g:unauthorized', expire);
    doc.addEventListener('visibilitychange', () => {
        if (doc.visibilityState === 'visible' && user) loadUser().catch(() => {});
    });
    return loadUser();
}

/** Login con password (Basic, dal browser dell'utente); `otp` solo per chi l'ha attivato. */
export async function loginWithPassword(login, password, otp) {
    globalThis.localStorage.removeItem(TOKEN_KEY); // un token vecchio non deve accompagnare le credenziali
    const bytes = new TextEncoder().encode(`${login}:${password}`); // btoa accetta solo Latin-1
    const headers = { 'Girder-Authorization': `Basic ${btoa(String.fromCharCode(...bytes))}` };
    if (otp) headers['Girder-OTP'] = otp;
    const reply = await restRequest({ url: 'user/authentication', headers, error: null });
    globalThis.localStorage.setItem(TOKEN_KEY, reply.authToken.token);
    setUser(reply.user);
}

/** Il server chiede il codice monouso con un 401 che lo nomina. */
export const needsOtp = (error) => /must include a one-time password/i.test(error.responseJSON?.message ?? '');

/** Chiude la sessione sul server, poi qui. Se il server non risponde la sessione resta e l'errore sale. */
export async function logout() {
    await restRequest({ url: 'user/authentication', method: 'DELETE', error: null });
    const storage = globalThis.localStorage;
    for (let i = storage.length - 1; i >= 0; i--) {
        const key = storage.key(i);
        if (USER_KEY_PREFIXES.some((prefix) => key.startsWith(prefix))) storage.removeItem(key);
    }
    storage.removeItem(TOKEN_KEY);
    setUser(null); // g:login: i moduli condivisi svuotano le cache in memoria
}
