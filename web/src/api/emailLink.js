/**
 * I link delle email di Girder (recupero password, verifica). Li gestisce la guardia del router, cosi' il token
 * sparisce subito dall'URL e dalla cronologia; quello temporaneo resta solo in memoria.
 */
import { loadUser } from '../auth.js';
import { TOKEN_KEY, restRequest } from './rest.js';

let temporary = null; // { userId, token, login }: vale come "password attuale" per sceglierne una nuova
export const temporaryToken = (userId) => (temporary?.userId === userId ? temporary.token : '');
export const temporaryLogin = (userId) => (temporary?.userId === userId ? temporary.login : '');
export const forgetTemporary = () => {
    temporary = null;
};

export async function signIn(reply) {
    if (!reply.authToken) return false;
    globalThis.localStorage.setItem(TOKEN_KEY, reply.authToken.token);
    return !!(await loadUser());
}

/** La pagina a cui andare; lancia l'errore del server se il link non vale. */
export async function openEmailLink(kind, userId, token) {
    const id = encodeURIComponent(userId);
    if (kind === 'recovery') {
        // route di Girder: il token temporaneo va in query, non c'e' altro modo
        const reply = await restRequest({ url: `user/password/temporary/${id}`, data: { token }, error: null });
        temporary = { userId, token, login: reply.user?.login ?? '' };
        await signIn(reply);
        return `/useraccount/${userId}/password`;
    }
    const reply = await restRequest({ url: `user/${id}/verification`, method: 'PUT', data: { token }, error: null });
    return await signIn(reply) ? '/datasets' : '/login';
}
