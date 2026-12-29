// Test (node --test) di views/manifest.js: form e widget generati dal manifest approvato (F1.h).
import test from 'node:test';
import assert from 'node:assert/strict';
import { toolFromManifest, metricsWidgetHtml, filesWidgetHtml, formatValue, flagsFieldHtml, fieldValue, staticTool, launchParams, replaceText, confirmText, variantFormValues } from '../views/manifest.js';

const XSS = '<img src=x onerror=alert(1)>';

const BASE = {
    id: 'mriqc', label: 'MRI QC', icon: 'icon-chart-bar', description: 'static',
    params: [
        { name: 'participantLabel', type: 'text', default: '' },
        { name: 'modality', type: 'select', default: '', options: [{ value: '', label: 'All (auto-detected)' }, { value: 'T1w', label: 'T1-weighted (T1w)' }] },
        { name: 'timeout', type: 'number', default: 1800, min: 300, max: 7200 },
    ],
};
const M = {
    tool: 'mriqc', version: 1, name: 'MRIQC', description: 'from manifest',
    params: {
        modality: { type: 'enum', values: ['T1w', 'bold'], optional: true, label: 'MRI modality' },
        timeout: { type: 'integer', default: 1800, min: 300, max: 82800, label: 'Timeout (seconds)' },
    },
};

test('il form tiene i parametri comuni e prende dal manifest modality e timeout', () => {
    const t = toolFromManifest(M, BASE);
    assert.deepEqual(t.params.map(p => p.name), ['participantLabel', 'modality', 'timeout']);
    const mod = t.params[1];
    assert.deepEqual(mod.options, [
        { value: '', label: 'All (auto-detected)' },
        { value: 'T1w', label: 'T1-weighted (T1w)' },
        { value: 'bold', label: 'bold' },
    ]);
    assert.equal(t.params[2].max, 82800);
    assert.equal(t.label, 'MRI QC');
    assert.equal(t.icon, 'icon-chart-bar');
    assert.equal(t.description, 'from manifest');
});

test('un parametro governato dal manifest ma assente dal manifest sparisce dal form', () => {
    const t = toolFromManifest({ ...M, params: { timeout: M.params.timeout } }, BASE);
    assert.ok(!t.params.some(p => p.name === 'modality'));
});

test('formatValue: decimali dal formato, unita, testo escapato', () => {
    assert.equal(formatValue(0.123456, { format: '0.00', unit: 'mm' }), '0.12 mm');
    assert.equal(formatValue(2.5), '2.5');
    assert.equal(formatValue(XSS), '&lt;img src=x onerror=alert(1)&gt;');
});

test('metrics: campi del manifest, soglia, altre metriche richiudibili, niente HTML iniettato', () => {
    const w = {
        widget: 'metrics', title: XSS, others: true,
        fields: [{ key: 'cjv', label: 'CJV', format: '0.000', better: 'lower' },
            { key: 'fd_mean', label: 'FD', format: '0.00', warn_above: 0.5 }, { key: 'missing', label: 'X' }],
    };
    const html = metricsWidgetHtml(w, { modality: 'T1w', metrics: { cjv: 0.41234, fd_mean: 0.7, [XSS]: 1, bids_meta: {} } }, 'completed');
    assert.ok(!html.includes('<img'));
    assert.match(html, /<td title="Lower is better">CJV<\/td><td>0\.412<\/td>/);
    assert.match(html, /<tr class="text-danger"><td>FD<\/td><td>0\.70 &#9888;<\/td>/);
    assert.match(html, /All metrics \(1\)/);  // gli oggetti (bids_meta) non sono metriche
    assert.ok(!html.includes('>X<'));
});

test('files: solo il suffisso, link alla pagina Girder in una nuova scheda', () => {
    const html = filesWidgetHtml({ label: 'Visual report', suffix: '.html' },
        [{ _id: 'a1', name: 'sub-001_T1w.html' }, { _id: 'a2', name: 'sub-001_T1w.json' }, { _id: 'a3', name: `${XSS}.html` }]);
    assert.match(html, /href="#item\/a1" target="_blank" rel="noopener noreferrer">sub-001_T1w\.html/);
    assert.ok(!html.includes('a2') && !html.includes('<img'));
    assert.equal(filesWidgetHtml({ label: 'x', suffix: '.html' }, []), '');
});

test('tool solo da manifest: boolean come checkbox, default dell\'enum, testi grezzi', () => {
    const t = toolFromManifest({
        tool: 'toy-tool', name: '<b>Toy</b>', description: 'a & b',
        params: {
            mode: { type: 'enum', values: ['fast', 'slow'], default: 'slow', label: 'Mode' },
            deep: { type: 'boolean', default: true, label: 'Deep' },
        },
    }, { icon: 'icon-cog' });
    assert.equal(t.id, 'toy-tool');
    // testo grezzo: lo escapano i template HTML, alert e confirm lo mostrano cosi' com'e'
    assert.equal(t.label, '<b>Toy</b>');
    assert.equal(t.description, 'a & b');
    assert.equal(t.params.find((p) => p.name === 'mode').default, 'slow');
    assert.deepEqual(t.params.find((p) => p.name === 'deep'), { name: 'deep', label: 'Deep', type: 'checkbox', hint: '', default: true });
});

const FS = {
    tool: 'freesurfer', version: 1, cli: 'recon-all', name: 'FreeSurfer',
    params: {
        directive: { type: 'enum', as_flag: true, values: ['-all', '-autorecon1'], default: '-all', label: 'Directive' },
        hemi: { type: 'enum', values: ['lh', 'rh'], optional: true, flag: '-hemi', label: 'Hemisphere' },
        openmp: { type: 'integer', default: 4, min: 1, max: 32, flag: '-openmp', label: 'Threads' },
        parallel: { type: 'boolean', default: false, flag: '-parallel', label: 'Parallel' },
        flags: { type: 'flags', allowed: ['-qcache', '-cm'], default: [], label: 'Advanced flags' },
    },
};
const FS_BASE = {
    id: 'freesurfer', label: 'FreeSurfer',
    params: [{ name: 'participantLabel', type: 'text' }, { name: 'directive', type: 'select', options: [] },
        { name: 'openmpThreads', type: 'number' }, { name: 'extraFlags', type: 'text' }],
};

test('freesurfer: parametri a flag dal manifest, via il testo libero extraFlags', () => {
    const t = toolFromManifest(FS, FS_BASE);
    assert.deepEqual(t.params.map(p => [p.name, p.type]), [['participantLabel', 'text'], ['directive', 'select'],
        ['hemi', 'select'], ['openmp', 'number'], ['parallel', 'checkbox'], ['flags', 'flags']]);
    assert.equal(t.params[1].default, '-all');
    assert.equal(t.params[2].default, '');
    assert.equal(t.params[5].default, '');
});

test('flags: select multiplo escapato, valore raccolto come stringa JSON', () => {
    const html = flagsFieldHtml('g-x-flags', { name: 'flags', options: ['-qcache', '-cm', XSS] }, '["-cm"]');
    assert.match(html, /<select multiple[^>]*data-param="flags"/);
    assert.match(html, /<option value="-cm" selected>/);
    assert.ok(!html.includes('<img') && !/value="-qcache" selected/.test(html));
    const el = (type, val) => ({ attr: () => type, val: () => val, is: () => true, prop: () => type === undefined });
    assert.equal(fieldValue(el('checkbox', 'on')), true);
    assert.equal(fieldValue(el('number', '4')), '4');
    assert.equal(fieldValue(el(undefined, ['-cm', '-qcache'])), '["-cm","-qcache"]');
    assert.equal(fieldValue(el(undefined, [])), '');
});

test('metrics: il messaggio dei risultati e\' mostrato, escapato', () => {
    const html = metricsWidgetHtml({ widget: 'metrics', title: 'T', fields: [] }, { metrics: {}, message: XSS }, 'completed');
    assert.match(html, /alert-warning/);
    assert.ok(!html.includes('<img'));
});

test('modality multiple: select multiplo sui soli valori del manifest, vuoto = tutte', () => {
    const t = toolFromManifest(
        { tool: 'mriqc', params: { modality: { type: 'enum', values: ['T1w', 'bold'], optional: true, multiple: true, label: 'M' } } },
        {},
    );
    assert.deepEqual([t.params[0].type, t.params[0].options, t.params[0].default], ['flags', ['T1w', 'bold'], '']);
});

test('senza manifest approvato solo MRIQC e\' lanciabile', () => {
    assert.equal(staticTool(BASE).unavailable, undefined);
    const lst = { id: 'lstai', label: 'LST-AI', params: [] };
    assert.equal(staticTool(lst).unavailable, true);
    assert.equal(staticTool(lst, { ...M, tool: 'lstai' }).unavailable, undefined);
});

test('launchParams: con un nome di variante viaggiano solo i parametri cambiati', () => {
    const tool = { params: [{ name: 'level', default: 'low' }, { name: 'n', default: 3 }] };
    assert.deepEqual(launchParams(tool, { level: 'low', n: '3', variant: '' }), { level: 'low', n: '3', variant: '' });
    assert.deepEqual(launchParams(tool, { level: 'high', n: '3', variant: 'mine' }), { level: 'high', variant: 'mine' });
});

test('replaceText: niente risultati, niente domanda; altrimenti job, data ed edit manuali', () => {
    assert.equal(replaceText([{ folder: 'derivatives/t-a', existing: null }]), null);
    const text = replaceText([{ folder: 'derivatives/t-a', existing: {
        modified: 2, jobs: [{ jobId: 'j1', date: '2026-12-01T10:00:00' }] } }]);
    assert.match(text, /derivatives\/t-a \(last run 2026-12-01, job j1\)/);
    assert.match(text, /2 file\(s\).*may be lost/);
});

test('confirmText: sempre, con cartella, nome, parametri effettivi e cosa si sostituisce', () => {
    const plan = { variant: '44136fa3', variantExists: false, folder: 'derivatives/t-44136fa3', existing: null,
        legacy: null, effective: { level: 'low', flags: ['-a', '-b'], timeout: 1800 } };
    const fresh = confirmText(plan, [plan], '');
    assert.match(fresh, /Destination: derivatives\/t-44136fa3\nVariant: automatic \(from parameters\)/);
    assert.match(fresh, /level: low\n {2}flags: -a -b\n {2}timeout: 1800/);
    assert.match(fresh, /Run\?$/);
    const plain = { ...plan, variant: null, folder: 'derivatives/t' };
    assert.match(confirmText(plain, [plain], ''), /derivatives\/t\nVariant: none \(default parameters\)/);
    const named = { ...plan, variant: 'mine', variantExists: true, folder: 'derivatives/t-mine',
        existing: { modified: 2, jobs: [{ jobId: 'j1', date: '2026-12-01T10:00:00' }] } };
    const over = confirmText(named, [named], 'mine');
    assert.match(over, /Variant: mine \(existing\)/);
    assert.match(over, /job j1[\s\S]*2 file\(s\).*may be lost[\s\S]*Overwrite them\?$/);
    const old = { ...plan, legacy: { jobId: 'j0', finished: '2026-11-02T08:00:00', folder: 'derivatives/t' } };
    assert.match(confirmText(old, [old], ''), /derivatives\/t \(job j0, 2026-11-02\)[\s\S]*Run anyway\?$/);
});

test("confirmText nel batch: quante partono, quante no e perche'", () => {
    const skipped = Array.from({ length: 12 }, (_, i) => ({ dispatch: 'skipped', path: `sub-${i}/ses-1`,
        message: 'already completed (skipCompleted)' }));
    const plan = { variant: 'v', effective: { level: 'low' }, wouldQueue: 1, wouldSkip: 14 };
    const text = confirmText(plan, [
        { dispatch: 'would_queue', folder: 'derivatives/t-v', path: 'sub-a/ses-1' },
        { dispatch: 'skipped', code: 'results_exist', folder: 'derivatives/t-v', path: 'sub-b/ses-1',
            existing: { modified: 0, jobs: [] } },
        { dispatch: 'skipped', activeJobId: 'j9', message: 'job already running (status: queued, job j9)',
            path: 'sub-c/ses-1' },
        ...skipped,
    ], 'v');
    assert.match(text, /Destination: derivatives\/t-v/);
    assert.match(text, /Sessions to run: 2, skipped: 13/);
    assert.match(text, /already completed \(skipCompleted\) \(12\): sub-0\/ses-1.*\+2 more/);
    assert.match(text, /job already running \(1\): sub-c\/ses-1/);
    assert.match(text, /Overwrite them\?$/);
});

test('variantFormValues e launchParams: il form precompilato manda tutti i parametri', () => {
    const tool = { manifest: { params: { level: { type: 'enum' }, verbose: { type: 'boolean' },
        flags: { type: 'flags' }, timeout: { type: 'integer' }, threads: { type: 'integer', variant: false } } },
    params: [{ name: 'level', default: 'low' }] };
    assert.deepEqual(variantFormValues(tool, { level: 'high', flags: ['-a'], timeout: 5, threads: 2 }),
        { level: 'high', verbose: false, flags: '["-a"]' });
    assert.deepEqual(launchParams(tool, { level: 'low', variant: 'mine' }, 'mine'), { level: 'low', variant: 'mine' });
});

test('metrics: il disclaimer del manifest c\'e\' anche senza metriche, escapato', () => {
    const w = { widget: 'metrics', title: 'T', fields: [], disclaimer: 'Research only & "x"' };
    const html = metricsWidgetHtml(w, {}, 'completed');
    assert.match(html, /Research only &amp; /);
    assert.doesNotMatch(metricsWidgetHtml({ ...w, disclaimer: undefined }, {}, 'completed'), /<em>/);
});

test('conferma del batch: motivo della destinazione e sessioni che partiranno', () => {
    const sessions = [{ dispatch: 'would_queue', folder: 'derivatives/x-ab', path: 'sub-01/ses-01' },
        { dispatch: 'skipped', code: 'legacy_results', path: 'sub-02/ses-01' }];
    const text = confirmText({ wouldQueue: 1, wouldSkip: 1, destinationReason: 'because' }, sessions, '');
    assert.ok(text.includes('(because)') && text.includes('will run: sub-01/ses-01\n'));
});
