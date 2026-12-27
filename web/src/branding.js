/** Personalizzazione dell'istanza (§13): cio' che ogni visitatore, anche anonimo, legge da Girder. */
import { restRequest } from './api/rest.js';

export const DEFAULT_NAME = 'NeuroGirder';

/**
 * Valori predefiniti di Girder e di girder-homepage, confrontati per intero: l'app mostra i nostri. Contatto e
 * privacy di Kitware contano come assenti, o le richieste di supporto finirebbero a loro.
 */
const UPSTREAM_DEFAULTS = {
    'core.brand_name': ['Girder', DEFAULT_NAME],
    'core.contact_email_address': ['kitware@kitware.com', ''],
    'core.privacy_notice': ['https://www.kitware.com/privacy', ''],
    'homepage.header': ['Girder', DEFAULT_NAME],
    'homepage.subheader': ['Data management platform', 'BIDS neuroimaging platform'],
    'homepage.welcome_text': ['Welcome to Girder!', ''],
};

function own(values, key) {
    const [upstream, ours] = UPSTREAM_DEFAULTS[key];
    return values[key] === upstream ? ours : values[key] || '';
}

/** Cosa dire accanto a un campo che contiene ancora il valore di Girder. */
export function upstreamNote(key, value) {
    const [upstream, ours] = UPSTREAM_DEFAULTS[key] ?? [];
    if (upstream === undefined || value !== upstream) return '';
    return `Girder default — ${ours ? `shown as ${ours}` : 'hidden'}.`;
}

/** Date del server: ISO 8601 anche coi microsecondi di Python; Date garantisce solo i millisecondi. */
export const parseDate = (iso) => Date.parse(String(iso ?? '').replace(/(\.\d{3})\d+/, '$1'));

/** Solo https e mailto: il server accetta qualunque stringa, anche `javascript:`. */
export const safeHref = (url) => (/^(https:\/\/|mailto:)/i.test(url ?? '') ? url : null);

/** Il banner si mostra se attivo, con un testo e non oltre la fine. */
export function activeBanner(banner, now = Date.now()) {
    if (!banner?.enabled || !banner.text) return null;
    return banner.until && parseDate(banner.until) <= now ? null : banner.text;
}

export function makeBranding(settings = {}, homepage = {}, instance = null) {
    const color = settings['core.banner_color'];
    const logo = homepage['homepage.logo'];
    return {
        name: own(settings, 'core.brand_name') || DEFAULT_NAME,
        bannerColor: /^#[0-9a-f]{6}$/i.test(color) ? color : null,
        contact: own(settings, 'core.contact_email_address'),
        privacy: own(settings, 'core.privacy_notice'),
        passwordEnabled: settings['core.enable_password_login'] !== false,
        registrationOpen: settings['core.registration_policy'] !== 'closed',
        logo: /^[0-9a-f]{24}$/i.test(logo) ? `/api/v1/file/${logo}/download` : null,
        header: own(homepage, 'homepage.header'),
        subheader: own(homepage, 'homepage.subheader'),
        welcome: own(homepage, 'homepage.welcome_text'),
        markdown: homepage['homepage.markdown'] || '',
        banner: activeBanner(instance?.banner),
    };
}

// ogni fonte puo' mancare (plugin assente, route non ancora nel server): si va avanti con il resto
const optional = (url) => restRequest({ url, error: null }).catch(() => null);

export async function fetchBranding() {
    const [settings, homepage, instance] = await Promise.all(
        ['system/public_settings', 'homepage', 'bids_hive/instance'].map(optional));
    return makeBranding(settings ?? {}, homepage ?? {}, instance);
}

/** Dove andare appena entrati. Il server risponde null se l'utente non puo' leggere la collezione. */
export async function landingPath() {
    const id = (await optional('bids_hive/instance'))?.landingCollection;
    return /^[0-9a-f]{24}$/i.test(id) ? `/collection/${id}` : '/collections';
}
