/** Impostazioni della pagina Customize: lettura, salvataggio per chiave, ritorno ai valori predefiniti. */
import { parseDate } from '../branding.js';
import { restRequest } from './rest.js';

export const INSTANCE_KEY = 'diadema.instance';

export const KEYS = ['core.brand_name', 'core.contact_email_address', 'core.privacy_notice', 'core.banner_color',
    'homepage.header', 'homepage.subheader', 'homepage.welcome_text', 'homepage.markdown', INSTANCE_KEY];

// <input type="datetime-local"> parla in ora locale, il server in ISO 8601
function toLocal(iso) {
    const date = new Date(parseDate(iso));
    if (Number.isNaN(date.getTime())) return '';
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

/** Valori del server -> campi del modulo (una chiave per campo, tranne l'istanza). */
export function toForm(values) {
    const form = Object.fromEntries(KEYS.filter((k) => k !== INSTANCE_KEY).map((k) => [k, values[k] ?? '']));
    const instance = values[INSTANCE_KEY] ?? {};
    form.bannerText = instance.banner?.text ?? '';
    form.bannerEnabled = Boolean(instance.banner?.enabled);
    form.bannerUntilStored = instance.banner?.until ?? null;
    form.bannerUntil = toLocal(form.bannerUntilStored);
    form.landingCollection = instance.landingCollection ?? '';
    return form;
}

export function toSettings(form) {
    // campo non toccato (o data che non si sa mostrare): torna il valore del server, secondi e fuso compresi
    let until = form.bannerUntilStored;
    if (form.bannerUntil !== toLocal(until)) {
        until = form.bannerUntil ? new Date(form.bannerUntil).toISOString() : null;
    }
    const settings = Object.fromEntries(KEYS.filter((k) => k !== INSTANCE_KEY).map((k) => [k, form[k]]));
    settings[INSTANCE_KEY] = {
        banner: {
            text: form.bannerText,
            enabled: form.bannerEnabled,
            until,
        },
        landingCollection: form.landingCollection || null,
    };
    return settings;
}

export const loadSettings = () => restRequest({
    url: 'system/setting', data: { list: JSON.stringify(KEYS) }, error: null,
});

/**
 * Salva le sole chiavi cambiate, una richiesta ciascuna: l'errore di Girder non dice quale chiave ha rifiutato
 * e una lista si ferma a meta'. Ritorna `{saved, errors}` per chiave.
 */
export async function saveSettings(before, after) {
    const saved = [];
    const errors = {};
    for (const [key, value] of Object.entries(after)) {
        if (JSON.stringify(value) === JSON.stringify(before[key])) continue;
        // il server fa json.loads delle stringhe: "123" o "null" devono restare testo
        const sent = typeof value === 'string' ? JSON.stringify(value) : value;
        try {
            await restRequest({
                url: 'system/setting', method: 'PUT',
                data: { list: JSON.stringify([{ key, value: sent }]) }, error: null,
            });
            saved.push(key);
        } catch (e) {
            errors[key] = e;
        }
    }
    return { saved, errors };
}

export async function restoreDefaults(keys = KEYS) {
    const errors = {};
    for (const key of keys) {
        try {
            await restRequest({ url: `system/setting?key=${key}`, method: 'DELETE', error: null });
        } catch (e) {
            errors[key] = e;
        }
    }
    return errors;
}

/** Tutte le collezioni visibili (limit=0), per scegliere quella di atterraggio. */
export const allCollections = () => restRequest({
    url: 'collection', data: { limit: 0, sort: 'name', sortdir: 1 }, error: null,
});
