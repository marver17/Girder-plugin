/**
 * logsHtml.js – Parte pura della sezione "Logs" (scelta di sessione, job e file, markup): `node --test`.
 */

import { esc } from './html.js';

/** Id della cartella ses- piu' vicina in un `rootpath` (dalla radice in giu'), altrimenti della sub-, o null. */
export function sessionOfPath(path) {
    const last = (re) => path.filter((p) => p.type === 'folder' && re.test(p.object.name)).pop();
    const hit = last(/^ses-[a-zA-Z0-9]+$/i) || last(/^sub-[a-zA-Z0-9]+$/i);
    return hit ? hit.object._id : null;
}

/** L'ultimo job di ogni tool; `jobs` e' lo storico della cartella, dal piu' nuovo. */
export function latestPerTool(jobs) {
    return jobs.filter((job, i) => jobs.findIndex((j) => j.tool === job.tool) === i);
}

/** I file di log del job: il worker li chiama `[sub-_ses-_]<tool>-<jobId>.log`. */
export const logFiles = (items, jobId) => items.filter((i) => String(i.name).endsWith(`-${jobId}.log`));

/**
 * Il run dei risultati mostrati: l'ultimo riuscito (solo un run riuscito li scrive). `fileIds`: i file
 * dell'item aperto, perche' un run successivo su altre immagini non ne tocca i risultati.
 */
export function resultsRun(jobs, fileIds) {
    return jobs.find((j) => j.job_status === 3
        && (!fileIds || !j.params.file_ids || j.params.file_ids.some((f) => fileIds.includes(f))));
}

async function childFolder(get, parent, name) {
    const found = await get('folder', { parentType: parent.type, parentId: parent.id, name });
    return found[0] ? { type: 'folder', id: found[0]._id } : null;
}

/** File di log del job: cercati dalla radice scelta al lancio, o risalendo dalla sessione. */
async function jobLogFiles(get, job, ancestors) {
    const chosen = job.params.derivativesRootId;
    const roots = chosen ? [{ type: 'folder', id: chosen }] : ancestors;
    if (!roots.length) return null;  // percorso non leggibile: non si sa dove cercare
    const pipeline = job.params.variant ? `${job.tool}-${job.params.variant}` : job.tool;
    for (const root of roots) {
        let folder = root;
        for (const name of ['derivatives', pipeline, 'logs']) {
            folder = folder && await childFolder(get, folder, name);
        }
        if (!folder) continue;
        const files = logFiles(await get('item', { folderId: folder.id, limit: 0 }), job.job_id);
        if (files.length) return files;
    }
    return [];
}

/**
 * L'ultimo job di ogni tool con i suoi file di log (`files: null` = lettura fallita).
 * `type`/`id`: la cartella di sessione, oppure un item al suo interno; `user`: {id, admin} o null.
 */
export async function collectLogs(get, type, id, user) {
    let path = get(`${type}/${id}/rootpath`);
    // sulla sessione un antenato non leggibile fa fallire rootpath: elenco e "Job log" restano
    if (type === 'folder') path = path.catch(() => []);
    path = await path;
    const sessionId = type === 'folder' ? id : sessionOfPath(path);
    if (!sessionId) return [];
    const history = await get(`bids_hive/folder/${sessionId}/jobs`, { limit: 500 });
    const fileIds = type === 'item' && history.length ? (await get(`item/${id}/files`)).map((f) => f._id) : null;
    // antenati della sessione, dal piu' vicino: li' puo' stare derivatives/
    const at = path.findIndex((p) => p.object._id === sessionId);
    const ancestors = (at < 0 ? path : path.slice(0, at))
        .filter((p) => p.type !== 'user').reverse()
        .map((p) => ({ type: p.type, id: p.object._id }));
    const describe = async (job) => ({
        ...job,
        canOpenJob: !!user && (!!user.admin || user.id === job.user.id),
        files: await jobLogFiles(get, job, ancestors).catch(() => null),
    });
    return Promise.all(latestPerTool(history).map(async (job) => {
        const shown = resultsRun(history.filter((j) => j.tool === job.tool), fileIds);
        const entry = await describe(job);
        return shown && shown !== job ? { ...entry, shown: await describe(shown) } : entry;
    }));
}

const runDate = (job) => (job.created ? new Date(job.created).toLocaleString() : 'unknown date');

/** "run of <data> (…id), <stato> · log": pagina dell'item del file di log e pagina del job. */
function runHtml(run) {
    const links = (run.files || []).map((f) => `<a href="#item/${encodeURIComponent(f._id)}">${esc(f.name)}</a>`);
    if (!run.files) links.push('<span class="text-muted">Could not read the log folder</span>');
    else if (!links.length) links.push('<span class="text-muted">no log file</span>');
    if (run.canOpenJob) {
        links.push(`<a class="g-diadema-job-log" href="#job/${encodeURIComponent(run.job_id)}">Job log</a>`);
    }
    return `run of ${esc(runDate(run))} (…${esc(String(run.job_id).slice(-6))}), ${esc(run.status)} · ${links.join(' · ')}`;
}

export function logsHtml(entries) {
    if (!entries.length) return '<p class="text-muted" style="font-size:12px;">No run recorded for this session.</p>';
    return `<ul style="margin:6px 0 0; padding-left:18px; font-size:12px;">${entries.map((e) => `<li>`
        + `<b>${esc(e.label)}</b>: last ${runHtml(e)}`
        + `${e.shown ? `<br>Results shown here: ${runHtml(e.shown)}` : ''}</li>`).join('')}</ul>`;
}
