import assert from 'node:assert/strict';
import { test } from 'node:test';

import { catalogRows, unitCounts, searchRows, suffixCounts, usedColumns, whyNot } from '../src/catalog.js';
import {
    canLeaveEmpty, changed, defaults, fieldParams, fileRefusal, formParams, launchTools, requestParams, rolePicks, rolesOf,
    cliCommand, inputLines, joinRules, planText, ruleParts, ruleText, selectionRules, severalFit, setPick, unfilled,
} from '../src/launch.js';
import { SUITE } from './suite.js';

const tools = launchTools(SUITE);
const synth = tools.find((t) => t.id === 'afni-00');
const file = (file_id, name, modality) => ({ file_id, name, modality });
const FILES = [file('b', 'x_run-2_T1w', 'T1w'), file('a', 'x_run-1_T1w', 'T1w'), file('c', 'x_ce-gad_T1w', 'T1w'),
    file('d', 'x_task-a_bold', 'bold'), file('f', 'x_FLAIR', 'FLAIR'), file('u', 'mprage', null)];

test('ruoli: scelta automatica, rifiuti con il motivo, piu\' file in un parametro', () => {
    assert.deepEqual(rolesOf(synth).map((r) => [r.key, r.min, r.max, r.auto]),
        [['t1wFileId', 1, 3, 1], ['boldFileId', 0, 4, 2]]);
    // due T1w adatte e `auto` 1: nessuna scelta silenziosa (la ce- non conta)
    assert.deepEqual(rolePicks(synth, FILES), { t1wFileId: [], boldFileId: ['d'] });
    assert.ok(severalFit(rolesOf(synth)[0], FILES));
    const picks = { t1wFileId: ['a'], boldFileId: ['d'] };
    const [t1w, bold] = rolesOf(synth);
    assert.equal(fileRefusal(synth, t1w, FILES[4], picks), 'FLAIR is not accepted');
    assert.equal(fileRefusal(synth, bold, FILES[5], picks), '');
    assert.equal(fileRefusal(synth, t1w, FILES[5], { ...picks, boldFileId: ['u'] }), 'already used as bold');
    assert.equal(fileRefusal(synth, t1w, FILES[5], { ...picks, t1wFileId: ['a', 'b', 'c'] }), 'at most 3');
    setPick(synth, picks, t1w, ['a', 'b']);
    assert.equal(requestParams(synth, {}, picks).t1wFileId, 'a,b');
    assert.deepEqual(unfilled(synth, picks), []);
});

test('ruoli che si escludono (after): uno solo, e quello obbligatorio mancante si vede', () => {
    const manifest = { tool: 'fs', name: 'Fs', level: 'session', params: {}, inputs: { mode: 'roles', roles: {
        t1w: { modalities: ['T1w'], min: 1, max: 10, auto: 1, flag: '-i' },
        t2w: { modalities: ['T2w'], max: 1, flag: '-T2', after: '-T2pial' },
        flair: { modalities: ['FLAIR'], max: 1, auto: 0, flag: '-FLAIR', after: '-FLAIRpial' } } } };
    const tool = launchTools({ fs: manifest }).find((t) => t.id === 'fs');
    const picks = rolePicks(tool, [...FILES, file('t', 'x_T2w', 'T2w')]);
    assert.deepEqual(picks, { t1wFileId: [], t2wFileId: ['t'], flairFileId: [] });
    assert.deepEqual(setPick(tool, picks, rolesOf(tool)[2], ['f']), ['T2w']);
    assert.deepEqual(picks.t2wFileId, []);
    assert.deepEqual(unfilled(tool, rolePicks(tool, [])), []); // auto: decide (e rifiuta) il server
    assert.deepEqual(unfilled(tool, { t1wFileId: [] }), []);
});

test('30 parametri: gli advanced si riconoscono e i cambiati si contano', () => {
    const advanced = formParams(synth).filter((p) => p.advanced);
    assert.equal(advanced.length, 25);
    const form = defaults(synth);
    assert.equal(changed(advanced, form), 0);
    form.p7 = 99;
    form.p8 = '8';
    assert.equal(changed(advanced, form), 1);
});

test('catalogo di 30 comandi: ricerca parziale, filtri, non applicabili con il motivo', () => {
    const units = [suffixCounts({ anat: { T1w: 2 } })];
    const rows = catalogRows(tools.filter((t) => t.id.startsWith('afni')), units, 'this session');
    assert.equal(rows.length, 30);
    assert.equal(searchRows(rows, { q: 'skull' })[0].name, '3dSkullStrip');
    assert.deepEqual(rows[0].outputs.slice(1), ['desc-brain_mask.nii.gz', 'desc-qc_report.json (optional)']);
    assert.equal(rows[0].minVersion, '24.0');
    assert.deepEqual(searchRows(rows, { q: '@ssw' }).map((r) => r.name), ['@SSwarper']);
    assert.ok(searchRows(rows, { group: 'registration' }).every((r) => r.group === 'registration'));
    assert.equal(searchRows(rows, { applicable: true }).length, 29);
    assert.equal(searchRows(rows, {}, ['afni-07'])[0].id, 'afni-07');
    assert.equal(rows.find((r) => r.id === 'afni-02').reason, 'Needs FLAIR: this session does not have it.');
    assert.equal(whyNot(synth, null), '');
    assert.match(whyNot(tools.find((t) => t.id === 'freesurfer'), units), /No approved manifest/);
});

test('colonne della matrice: solo i tool con uno stato, piu\' la scelta a mano e il filtro attivo', () => {
    const all = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
    const units = [{ status: { a: { status: 'completed' } } }, { status: {} }];
    const ids = (...args) => usedColumns(all, units, ...args).map((t) => t.id);
    assert.deepEqual(ids(), ['a']);
    assert.deepEqual(ids({ a: false, c: true }), ['c']);
    assert.deepEqual(ids({ a: false }, ['a', 'subject']), ['a']);
});

test('regole di scelta fra piu\' immagini, secondo i nomi segnalati dal server', () => {
    const values = (files, max = 1, chosen = '') => {
        const rules = selectionRules([{ role: 't1w', files, max }], chosen);
        return Object.values(rules).flat().map(([v]) => v);
    };
    assert.deepEqual(values(['x_run-1_T1w.nii.gz', 'x_run-2_T1w.nii.gz']), ['modality:T1w', 'highest-run']);
    const mixed = ['x_acq-a_run-1_T1w', 'x_acq-a_run-2_T1w', 'x_acq-b_run-1_T2w'];
    assert.deepEqual(values(mixed), ['modality:T1w', 'modality:T2w', 'acq:a', 'acq:b', 'all']
        .filter((v) => v !== 'all'));
    assert.ok(values(mixed, 1, 'modality:T1w').includes('highest-run'));
    assert.deepEqual(values(['a_T1w', 'b_T1w'], 3), ['modality:T1w', 'all']);
    assert.equal(joinRules({ ...ruleParts('highest-run,modality:T1w') }), 'modality:T1w,highest-run');
    assert.equal(ruleText('modality:T1w,highest-run'), 'T1w images, then the highest run number');
    assert.ok(!fieldParams(synth).some((p) => p.name === 'selection'));
    assert.equal(requestParams(synth, { selection: '' }, null).selection, undefined);
});

test('le immagini ce- non bastano a un ruolo, ma a chi elabora tutte le immagini si\'', () => {
    const counts = [unitCounts({ datatypes: { anat: { T1w: 1 } }, ce: { T1w: 1 } })];
    assert.match(whyNot(synth, counts), /^Needs T1w/);
    assert.equal(whyNot(tools.find((t) => t.id === 'mriqc'), counts), '');
});

test('None su un ruolo facoltativo: si manda "none", non esclude l\'altra superficie; regola solo per i ruoli', () => {
    const [t1w, bold] = rolesOf(synth);
    assert.deepEqual([canLeaveEmpty(t1w), canLeaveEmpty(bold)], [false, true]);
    assert.equal(requestParams(synth, { selection: 'all' }, { boldFileId: ['none'] }).boldFileId, 'none');
    assert.equal(requestParams(synth, { selection: 'all' }, null).selection, 'all');
    assert.equal(requestParams(launchTools()[0], { selection: 'highest-run' }, null).selection, undefined);
});

test('conferma: immagini per ruolo dal dry-run (vuoto = none) e motivo della destinazione se c\'e\'', () => {
    const plan = { folder: 'derivatives/afni-00-ab', effective: {}, selected: [
        { role: 't1w', rule: 'highest-run', files: ['x_run-2_T1w'] }, { role: 'bold', files: [] }] };
    const inputs = inputLines(synth, plan);
    assert.deepEqual(inputs, ['T1w: x_run-2_T1w (rule: the highest run number)', 'bold: none']);
    assert.deepEqual(inputLines(launchTools()[0], { selected: [{ role: 'T1w', files: ['x_T1w'] }] }), ['T1w: x_T1w']);
    const text = planText(synth, plan, [plan], '', '', inputs);
    assert.match(text, /^Destination: derivatives\/afni-00-ab\nInputs:\n  T1w: x_run-2_T1w/);
    assert.match(planText(synth, { ...plan, destinationReason: 'parameters differ' }, [plan], '', '', inputs),
        /^Destination: .*\n {2}\(parameters differ\)\nInputs:/);
});

test('riga di comando: solo cio\' che cambia, ruoli per id, valori col trattino, niente etichette', () => {
    const tool = launchTools({ fs: { tool: 'fs', name: 'Fs', level: 'session', inputs: { mode: 'roles', roles: {} },
        params: { parallel: { type: 'boolean', label: 'P', flag: '-parallel', default: false },
            flags: { type: 'flags', label: 'F', allowed: ['-parallel', '-qcache'], default: [] } } } })
        .find((t) => t.id === 'fs');
    assert.deepEqual(tool.params.find((p) => p.name === 'flags').options, ['-qcache']);
    assert.equal(cliCommand(tool, ['s1', 's2'], { parallel: true, flags: '["-qcache"]', participantLabel: '01',
        t1wFileId: 'a,b', variant: 'x', replace: true }),
    ['s1', 's2'].map((s) => `girder-bids run fs ${s} --parallel --flags=-qcache --t1w a --t1w b --variant x --replace`)
        .join('\n'));
    assert.equal(cliCommand(launchTools()[0], ['s1'], {}), '');
});
