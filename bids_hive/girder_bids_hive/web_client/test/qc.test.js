import test from 'node:test';
import assert from 'node:assert/strict';
import * as q from '../views/qcHtml.js';

test('regola BIDS dal form: base, overlay con entita, pipeline e ruolo', () => {
    const { rule } = q.buildRule({
        base: 'T1w',
        overlays: [
            { suffix: 'T2w', entity: 'space=T1w', pipeline: '', role: 'overlay' },
            { suffix: 'dseg', entity: '', pipeline: 'lstai', role: 'labels' },
        ],
    });
    assert.deepEqual(rule, {
        base: { suffix: 'T1w' },
        overlays: [
            { suffix: 'T2w', entities: { space: 'T1w' }, role: 'overlay' },
            { suffix: 'dseg', entities: {}, role: 'labels', pipeline: 'lstai' },
        ],
    });
});

test('regola BIDS: errori chiari prima della chiamata', () => {
    const ov = { suffix: 'T2w', entity: '', pipeline: '', role: 'overlay' };
    assert.match(q.buildRule({ base: '', overlays: [ov] }).error, /Base suffix/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [] }).error, /at least one overlay/);
    assert.match(q.buildRule({ base: 'T1w', overlays: Array(9).fill(ov) }).error, /At most 8/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [{ ...ov, suffix: 'T2 w' }] }).error, /Overlay 1: suffix/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [{ ...ov, entity: 'sub=01' }] }).error, /Overlay 1: entity/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [{ ...ov, entity: 'a=b=c' }] }).error, /Overlay 1: entity/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [{ ...ov, pipeline: '../x' }] }).error, /pipeline/);
    assert.match(q.buildRule({ base: 'T1w', overlays: [{ ...ov, role: 'surface' }] }).error, /role/);
});

test('motivi extra: id: Label, righe vuote ignorate, errori su id e etichetta', () => {
    assert.deepEqual(q.parseReasons('\n ghosting: Ghosting \n\nbad_fov : Field of view\n'), {
        reasons: [{ id: 'ghosting', label: 'Ghosting' }, { id: 'bad_fov', label: 'Field of view' }],
    });
    assert.match(q.parseReasons('Ghosting: Ghosting').error, /Reason/);
    assert.match(q.parseReasons('ghosting').error, /Reason/);
    assert.match(q.parseReasons('ghosting:   ').error, /Reason/);
    assert.match(q.parseReasons(Array(21).fill('a: A').join('\n')).error, /At most 20/);
});

test('valutatori: un login per riga, senza duplicati e vuoti', () => {
    assert.deepEqual(q.parseLogins(' anna \n\nmarco\nanna\n'), ['anna', 'marco']);
});

test('primo caso da fare: senza mio esito, altrimenti il primo in ordine', () => {
    const cases = [
        { id: 'c3', order: 2, myOutcome: null },
        { id: 'c1', order: 0, myOutcome: { outcome: 'pass' } },
        { id: 'c2', order: 1, myOutcome: null },
    ];
    assert.equal(q.firstOpenCase(cases).id, 'c2');
    assert.equal(q.firstOpenCase([{ id: 'a', order: 0, myOutcome: { outcome: 'fail' } }]).id, 'a');
    assert.equal(q.firstOpenCase([]), null);
    assert.equal(q.firstOpenCase([{ id: 'a', order: 0, myOutcome: { outcome: 'pass' } }, { id: 'b', order: 1, myOutcome: { outcome: 'pass', stale: true } }]).id, 'b');
});

test('link alla revisione: route del viewer con set e caso codificati', () => {
    assert.equal(q.reviewHref('s1', [{ id: 'c2', order: 1, myOutcome: null }]), '#nifti/review?set=s1&case=c2');
    assert.equal(q.reviewHref('s 1', []), '#nifti/review?set=s+1');
});

test('errore REST nella forma {status, message} con il testo del server', () => {
    assert.deepEqual(q.toError({ status: 409, responseJSON: { message: 'The case files changed' } }),
        { status: 409, message: 'The case files changed' });
    assert.deepEqual(q.toError({ status: 0, statusText: 'error' }), { status: 0, message: 'error' });
    assert.equal(q.toError(undefined).message, 'The request failed.');
});

test('tabella degli insiemi: nomi e testi del server escapati, conteggi e azioni', () => {
    const html = q.setTableHtml([{
        set: { id: 's1', name: '<img src=x>', status: 'open', creatorId: 'me', hidden: 2 },
        cases: [{ id: 'c1', order: 0, myOutcome: { outcome: 'pass' } }, { id: 'c2', order: 1, myOutcome: null }],
        error: null,
    }, {
        set: { id: 's2', name: 'b', status: 'closed', creatorId: 'other' },
        cases: [], error: '<b>boom</b>',
    }], 'me');
    assert.ok(!html.includes('<img'));
    assert.ok(!html.includes('<b>boom'));
    assert.ok(html.includes('&lt;b&gt;boom'));
    assert.ok(html.includes('1 / 2'));
    assert.ok(html.includes('#nifti/review?set=s1&amp;case=c2'));
    assert.ok(html.includes('g-qc-manage'));
    assert.ok(html.includes('Closed'));
});

test('anteprima: conteggi e mancanti con il suffisso dell overlay e il motivo', () => {
    const html = q.previewHtml({
        cases: [{}, {}],
        missing: [{ sub: 'sub-01', ses: null, overlay: 0, reason: 'missing' },
            { sub: '<i>x</i>', ses: 'ses-01', overlay: 1, reason: 'ambiguous' }],
    }, [{ suffix: 'T2w' }, { suffix: 'FLAIR' }]);
    assert.match(html, /<strong>2<\/strong> cases ready/);
    assert.match(html, /<strong>2<\/strong> missing/);
    assert.ok(html.includes('T2w') && html.includes('FLAIR'));
    assert.ok(html.includes('No T2w image for this subject') && html.includes('several base images'));
    assert.ok(!html.includes('<i>x</i>'));
});

test('anteprima con troppi mancanti: si mostrano al massimo i primi, con il totale', () => {
    const missing = Array.from({ length: 5 }, (_, i) => ({ sub: `sub-${i}`, ses: null, overlay: 0, reason: 'missing' }));
    const html = q.previewHtml({ cases: [], missing }, [{ suffix: 'T2w' }], 3);
    assert.ok(html.includes('sub-2') && !html.includes('sub-3'));
    assert.match(html, /and 2 more/);
});

test('messaggi e righe del form: testi escapati', () => {
    assert.equal(q.alertHtml('danger', '<script>'), '<div class="alert alert-danger" role="alert">&lt;script&gt;</div>');
    assert.ok(q.overlayRowHtml(3).includes('Overlay 3 suffix'));
});

test('export CSV per riga e testo della scrittura in derivatives', () => {
    const html = q.setTableHtml([{ set: { id: 's 1', name: 'a', status: 'closed' }, cases: [], error: null }],
        'me', '/api/v1');
    assert.ok(html.includes('href="/api/v1/bids_hive/qc/s%201/export"'));
    assert.match(q.derivativesText({ files: ['a.tsv'], rows: 2 }), /a\.tsv \(2 outcomes\)\.$/);
    assert.match(q.derivativesText({ files: ['a.tsv'], rows: 1 }), /\(1 outcome\)/);
});

test('motivo di un overlay mancante o ambiguo: dice cosa cercava', () => {
    const ov = { suffix: 'FLAIR', entity: 'space = T1w', pipeline: '' };
    assert.equal(q.reasonText({ ses: 'ses-01', reason: 'missing', count: 0 }, ov),
        'No FLAIR image (space-T1w) in this session');
    assert.equal(q.reasonText({ ses: 'ses-01', reason: 'ambiguous', count: 2 }, { suffix: 'FLAIR' }),
        '2 FLAIR images match: add an entity to choose');
    assert.match(q.reasonText({ ses: null, reason: 'missing', count: 1 }, { suffix: 'dseg', pipeline: 'lstai' }),
        /dseg image in derivatives\/lstai with the run\/acq of the base for this subject/);
});

test('conferma della scrittura in derivatives: file, destinazione e lettori', () => {
    const html = q.derivativesConfirmHtml('<k>');
    assert.ok(html.includes('derivatives/qc') && html.includes('qc-&lt;k&gt;_outcomes.tsv'));
    assert.ok(html.includes('dataset_description.json') && html.includes('can read derivatives/'));
    assert.ok(html.includes('Write now'));
});

test('batch: voce del menu e anteprima con mancanti, motivi e nascosti (testi escapati)', () => {
    assert.equal(q.batchLabel({ tool: 'lstai', root_folder_name: '', created: '2026-12-25T10:11:12+00:00', targets_count: 3 }),
        'lstai · 2026-12-25 10:11 · 3 sessions or subjects');
    const html = q.batchPreviewHtml({ cases: [{}], hidden: 2, missing: [
        { sub: '<i>x</i>', ses: null, reason: 'not_run' },
        { sub: 'sub-02', ses: 'ses-01', reason: 'missing', layer: 'mri/T1.mgz' },
        { sub: 'sub-03', ses: 'ses-01', reason: 'ambiguous', layer: 't1w', count: 2 },
    ] });
    assert.match(html, /<strong>1<\/strong> cases ready/);
    assert.ok(html.includes('2 session(s) or subject(s) not shown'));
    assert.ok(html.includes('Not run by this batch') && html.includes('No file for mri/T1.mgz'));
    assert.ok(html.includes('2 files match t1w'));
    assert.ok(!html.includes('<i>x</i>'));
});
