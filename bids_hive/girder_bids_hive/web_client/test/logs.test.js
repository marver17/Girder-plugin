import test from 'node:test';
import assert from 'node:assert/strict';
import { sessionOfPath, latestPerTool, logFiles, logsHtml, collectLogs, resultsRun } from '../views/logsHtml.js';

const folder = (id, name) => ({ type: 'folder', object: { _id: id, name } });

test('sessione = ultima cartella ses- del percorso, altrimenti la sub-', () => {
    const path = [{ type: 'collection', object: { _id: 'c', name: 'ses-no' } }, folder('s', 'sub-01'),
        folder('e', 'ses-01'), folder('a', 'anat')];
    assert.equal(sessionOfPath(path), 'e');
    assert.equal(sessionOfPath([folder('s', 'sub-01'), folder('a', 'anat')]), 's');
    assert.equal(sessionOfPath([folder('a', 'anat')]), null);
});

test('un job per tool, il piu\' recente (lo storico arriva dal piu\' nuovo)', () => {
    const jobs = [{ tool: 'mriqc', job_id: '2' }, { tool: 'lstai', job_id: '3' }, { tool: 'mriqc', job_id: '1' }];
    assert.deepEqual(latestPerTool(jobs).map((j) => j.job_id), ['2', '3']);
});

test('solo i .log del job', () => {
    const items = [{ name: 'sub-01_ses-01_mriqc-abc.log' }, { name: 'config-x_abc.toml' }, { name: 'mriqc-old.log' }];
    assert.deepEqual(logFiles(items, 'abc').map((i) => i.name), ['sub-01_ses-01_mriqc-abc.log']);
});

test('markup: escape, pagina dell\'item, link al job solo se ammesso', () => {
    const html = logsHtml([{ tool: 'mriqc', label: '<b>', job_id: 'abc123456', status: 'error', canOpenJob: false,
        files: [{ _id: 'i1', name: '"x".log' }] }]);
    assert.ok(html.includes('&lt;b&gt;') && html.includes('href="#item/i1"') && html.includes('…123456'));
    assert.ok(!html.includes('#job/') && !html.includes('Results shown'));
    const bare = logsHtml([{ label: 'A', job_id: 'j2', canOpenJob: true, files: [],
        shown: { job_id: 'j1', status: 'completed', files: [] } }]);
    assert.ok(bare.includes('href="#job/j2"') && bare.includes('no log file') && bare.includes('Results shown here'));
    assert.ok(logsHtml([]).includes('No run'));
});

test('run dei risultati: l\'ultimo riuscito, e per un item solo fra quelli sui suoi file', () => {
    const run = (id, status, ...files) => ({ job_id: id, job_status: status, params: { file_ids: files } });
    const jobs = [run('3', 4, 'a'), run('2', 3, 'b'), run('1', 3, 'a')];
    assert.equal(resultsRun(jobs, null).job_id, '2');
    assert.equal(resultsRun(jobs, ['a']).job_id, '1');
    assert.equal(resultsRun([run('3', 4)], null), undefined);
});

// finto REST: `tree` = { 'idPadre/nome': id }, `items` = { idCartella: [item] }
function fakeGet({ path, jobs, tree = {}, items = {} }) {
    const calls = [];
    const get = async (url, data) => {
        calls.push([url, data]);
        if (url.endsWith('/rootpath')) { if (!path) throw new Error('403'); return path; }
        if (url.endsWith('/jobs')) return jobs;
        if (url === 'folder') {
            const id = tree[`${data.parentId}/${data.name}`];
            return id ? [{ _id: id }] : [];
        }
        const found = items[data.folderId];
        if (found instanceof Error) throw found;
        return found || [];
    };
    return { get, calls };
}
const job = (extra = {}) => ({ tool: 'mriqc', job_id: 'j', params: {}, user: { id: 'u' }, ...extra });
const chain = (parent, pipeline, out) => ({
    [`${parent}/derivatives`]: `${out}d`, [`${out}d/${pipeline}`]: `${out}p`, [`${out}p/logs`]: `${out}l` });
const PATH = [{ type: 'user', object: { _id: 'usr' } }, { type: 'collection', object: { _id: 'col' } },
    folder('ds', 'ds'), folder('sub', 'sub-01')];
const LOG = [{ _id: 'i', name: 'mriqc-j.log' }];

test('cartella <tool>-<variante>; antenati dal piu\' vicino, senza gli user', async () => {
    const f = fakeGet({ path: PATH, jobs: [job({ params: { variant: 'v1' } })],
        tree: chain('col', 'mriqc-v1', 'c'), items: { cl: LOG } });
    const [entry] = await collectLogs(f.get, 'folder', 'ses', null);
    assert.deepEqual(entry.files, LOG);
    assert.deepEqual(f.calls.filter(([u, d]) => u === 'folder' && d.name === 'derivatives').map(([, d]) => d.parentId),
        ['sub', 'ds', 'col']);
});

test('la radice scelta al lancio sostituisce la risalita', async () => {
    const f = fakeGet({ path: PATH, jobs: [job({ params: { derivativesRootId: 'root' } })],
        tree: { ...chain('root', 'mriqc', 'r'), ...chain('ds', 'mriqc', 'x') }, items: { rl: LOG, xl: [] } });
    assert.deepEqual((await collectLogs(f.get, 'folder', 'ses', null))[0].files, LOG);
    assert.ok(!f.calls.some(([u, d]) => u === 'folder' && d.parentId === 'ds'));
});

test('canOpenJob: proprietario o admin', async () => {
    const open = async (user) => (await collectLogs(fakeGet({ path: PATH, jobs: [job()] }).get,
        'folder', 'ses', user))[0].canOpenJob;
    assert.equal(await open({ id: 'u' }), true);
    assert.equal(await open({ id: 'z', admin: true }), true);
    assert.equal(await open({ id: 'z' }), false);
    assert.equal(await open(null), false);
});

test('rootpath negato sulla sessione: i job restano, i file risultano non leggibili', async () => {
    const [entry] = await collectLogs(fakeGet({ jobs: [job()] }).get, 'folder', 'ses', { id: 'u' });
    assert.equal(entry.files, null);
    assert.equal(entry.canOpenJob, true);
    await assert.rejects(collectLogs(fakeGet({ jobs: [] }).get, 'item', 'it', null));
});

test('errore nel leggere la cartella: files null, non "nessun log"', async () => {
    const f = fakeGet({ path: PATH, jobs: [job()], tree: chain('ds', 'mriqc', 'x'), items: { xl: new Error('500') } });
    const entries = await collectLogs(f.get, 'folder', 'ses', null);
    assert.equal(entries[0].files, null);
    const html = logsHtml(entries);
    assert.ok(html.includes('Could not read the log folder') && !html.includes('no log file'));
});
