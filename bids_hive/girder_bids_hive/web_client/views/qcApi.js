/**
 * qcApi.js – Chiamate REST della revisione QC (/bids_hive/qc) e sorgente registrata sul viewer NIfTI.
 *
 * Ogni funzione ritorna una Promise: in caso di errore rifiuta con {status, message}, dove message e' il testo
 * del server (la forma che il viewer si aspetta, vedi registerReviewSource in nifti_viewer).
 */

import { restRequest } from '@girder/core/rest';
import { toError } from './qcHtml';

const enc = encodeURIComponent;

/** restRequest senza notifiche automatiche; rifiuta con {status, message}. */
function call(opts) {
    return new Promise((resolve, reject) => {
        restRequest({ error: null, ...opts }).done(resolve).fail((xhr) => reject(toError(xhr)));
    });
}

export const listSets = () => call({ url: 'bids_hive/qc', data: { limit: 0 } });
export const getSet = (setId) => call({ url: `bids_hive/qc/${enc(setId)}` });
export const listCases = (setId) => call({ url: `bids_hive/qc/${enc(setId)}/cases` });
export const getCase = (setId, caseId) => call({ url: `bids_hive/qc/${enc(setId)}/case/${enc(caseId)}` });

/** Sorgente di bids_hive per la revisione nel viewer NIfTI: l'outcome va in JSON nel corpo. */
export const reviewSource = {
    cases: (setId) => listCases(setId),
    case: (setId, caseId) => getCase(setId, caseId),
    save: (setId, caseId, body) => call({
        method: 'POST',
        url: `bids_hive/qc/${enc(setId)}/case/${enc(caseId)}/outcome`,
        contentType: 'application/json',
        data: JSON.stringify(body),
    }),
};

/** Creazione da regola o da batch (dryRun per l'anteprima). Il server vuole rule e reasons come stringhe JSON. */
export function createSet({ rootId, rule, batchId, reasons, name, dryRun }) {
    const source = batchId ? { source: 'batch', batchId } : { source: 'regola', rootId, rule: JSON.stringify(rule) };
    const data = { ...source, reasons: JSON.stringify(reasons || []), dryRun };
    if (!dryRun) data.name = name;
    return call({ method: 'POST', url: 'bids_hive/qc', data });
}

/** Sostituisce l'elenco dei valutatori (ids). */
export const setRaters = (setId, userIds) => call({
    method: 'PUT', url: `bids_hive/qc/${enc(setId)}/raters`, data: { userIds: JSON.stringify(userIds) },
});

export const closeSet = (setId) => call({ method: 'PUT', url: `bids_hive/qc/${enc(setId)}/close` });

export const writeDerivatives = (setId) => call({ method: 'POST', url: `bids_hive/qc/${enc(setId)}/derivatives` });

/** Ids dei login: una ricerca per login, con corrispondenza esatta. Rifiuta con l'elenco dei login ignoti. */
export async function resolveLogins(logins) {
    const found = await Promise.all(logins.map((login) => call({
        // limit 0: la ricerca testuale spezza il login e non ordina per pertinenza; i login Girder sono minuscoli
        url: 'user', data: { text: login, limit: 0 },
    }).then((users) => users.find((u) => u.login === login.toLowerCase()) || null)));
    const unknown = logins.filter((_, i) => !found[i]);
    if (unknown.length) {
        throw { status: 400, message: `Unknown login: ${unknown.join(', ')}` };
    }
    return found.map((u) => u._id);
}

/** Datasets per il menu (stessa fonte della pagina Cohort). */
export const listDatasets = () => call({ url: 'bids_hive/cohort/datasets', data: { limit: 0 } })
    .then((resp) => resp.datasets);

/** Le proprie batch, le piu' recenti prima (per il menu "From a batch"). */
export const listBatches = () => call({ url: 'bids_hive/batch', data: { limit: 100 } });
