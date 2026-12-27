/**
 * Adattatore di `restRequest` (@girder/core/rest) sopra fetch: stessi argomenti di jQuery per quanto usano i
 * moduli condivisi (url, method, data, headers, contentType, dataType, error, girderToken), risultato con
 * `.done` e `.fail`, errori con `status`, `statusText`, `responseText` e `responseJSON`.
 */
import events from './events.js';

export const TOKEN_KEY = 'girderToken'; // stessa chiave del core: le due UI condividono la sessione

export const getApiRoot = () => '/api/v1';

export const getToken = () => globalThis.localStorage.getItem(TOKEN_KEY);

function encode(data) {
    if (typeof data === 'string' || data instanceof Blob) return data;
    const form = new URLSearchParams();
    for (const [key, value] of Object.entries(data)) {
        // jQuery scriverebbe `key[]=`: il server di Girder vuole JSON, meglio fermarsi subito
        if (value !== null && typeof value === 'object') {
            throw new TypeError(`restRequest: "${key}" must be a string (use JSON.stringify)`);
        }
        form.append(key, value ?? '');
    }
    return form.toString();
}

async function send({ url, method = 'GET', data, headers = {}, contentType, dataType, girderToken }) {
    const verb = method.toUpperCase();
    const token = girderToken || getToken();
    const init = { method: verb, credentials: 'same-origin', headers: { ...headers } };
    if (token) init.headers['Girder-Token'] = token;
    let target = `${getApiRoot()}/${url.replace(/^\//, '')}`;
    if (data !== undefined && data !== null) {
        const body = encode(data);
        if (verb === 'GET' || verb === 'HEAD') {
            if (body) target += `${target.includes('?') ? '&' : '?'}${body}`;
        } else {
            init.body = body;
            init.headers['Content-Type'] = contentType || 'application/x-www-form-urlencoded; charset=UTF-8';
        }
    }

    let response;
    let text;
    try {
        response = await fetch(target, init);
        text = await response.text();
    } catch {
        throw { status: 0, statusText: 'error', responseText: '', responseJSON: undefined };
    }
    const failure = () => ({
        status: response.status, statusText: response.statusText, responseText: text, responseJSON: parse(text),
    });
    if (!response.ok) {
        // un 401 di una richiesta partita con un token gia' sostituito non chiude la sessione nuova
        if (response.status === 401 && token && token === getToken()) events.trigger('g:unauthorized');
        throw failure();
    }
    const json = dataType === 'json' || (!dataType && response.headers.get('Content-Type')?.includes('json'));
    if (!json) return text;
    const value = parse(text);
    if (value === undefined) throw { ...failure(), statusText: 'parsererror' };
    return value;
}

function parse(text) {
    try {
        return JSON.parse(text);
    } catch {
        return undefined;
    }
}

export function restRequest(opts) {
    if (!opts?.url) throw new Error('restRequest requires a "url" argument');
    const request = send(opts);
    request.done = (fn) => {
        request.then(fn, () => {});
        return request;
    };
    request.fail = (fn) => {
        request.catch(fn);
        return request;
    };
    // come nel core: `error: null` tace, una funzione sostituisce l'avviso, altrimenti g:alert
    request.catch((xhr) => {
        if (opts.error === null) return;
        if (opts.error) {
            opts.error(xhr, xhr.statusText);
            return;
        }
        events.trigger('g:alert', {
            type: 'danger',
            text: xhr.responseJSON?.message
                || (xhr.status ? `The request failed (HTTP ${xhr.status}).` : 'Could not reach Girder.'),
        });
    });
    return request;
}
