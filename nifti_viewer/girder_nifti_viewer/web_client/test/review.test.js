// Test (node --test) della logica pura della revisione QC (`utils/review.js`).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
    canResave,
    firstToReview,
    DEFAULT_REASONS, NOTE_MAX, bottomUpLayers, caseLabel, caseNeighbour, errorMessage, isDirty, isRevisionConflict,
    judgeBlock, judgeable, layerStatuses, missingRequired, parseReviewParams, reviewAction, reviewRoute, validateOutcome,
} from '../utils/review.js';

const QUEUE = [
    { id: 'c3', order: 3, myOutcome: null },
    { id: 'c1', order: 1, myOutcome: null },
    { id: 'c2', order: 2, myOutcome: { outcome: 'pass' } },
];

test('reviewAction mappa i tasti della revisione e lascia gli altri', () => {
    assert.equal(reviewAction('1'), 'pass');
    assert.equal(reviewAction('2'), 'fail');
    assert.equal(reviewAction('3'), 'review');
    assert.equal(reviewAction('f'), 'flicker');
    assert.equal(reviewAction(' '), 'next');
    assert.equal(reviewAction('z'), 'prev');
    assert.equal(reviewAction('c'), null);
    assert.equal(reviewAction('constructor'), null);
});

test('reviewRoute e parseReviewParams fanno il giro', () => {
    const route = reviewRoute('set 1', 'c/2');
    assert.equal(route, 'nifti/review?set=set%201&case=c%2F2');
    const query = new URLSearchParams(route.split('?')[1]);
    assert.deepEqual(parseReviewParams({ set: query.get('set'), case: query.get('case') }), { setId: 'set 1', caseId: 'c/2' });
    assert.deepEqual(parseReviewParams({}), { setId: '', caseId: '' });
});

test('caseNeighbour va per ordine e si ferma agli estremi', () => {
    assert.equal(caseNeighbour(QUEUE, 'c1', 1).id, 'c2');
    assert.equal(caseNeighbour(QUEUE, 'c3', -1).id, 'c2');
    assert.equal(caseNeighbour(QUEUE, 'c3', 1), null);
    assert.equal(caseNeighbour(QUEUE, 'c1', -1), null);
    assert.equal(caseNeighbour(QUEUE, 'gone', 1), null);
});

test('caseLabel dice la posizione nella coda', () => {
    assert.equal(caseLabel(QUEUE, 'c2'), 'Case 2 of 3');
    assert.equal(caseLabel(QUEUE, 'gone'), 'Case');
});

test("esito bloccato finche' un obbligatorio non e' caricato", () => {
    const ok = [{ name: 'T1', optional: false, loaded: true }, { name: 'T2', optional: true, loaded: false }];
    assert.equal(judgeable(ok), true);
    const bad = [...ok, { name: 'seg', optional: false, loaded: false }];
    assert.equal(judgeable(bad), false);
    assert.deepEqual(missingRequired(bad), ['seg']);
    assert.equal(judgeable([]), true);
});

test('validateOutcome: pass senza motivi, fail con almeno un motivo', () => {
    const pass = validateOutcome({ outcome: 'pass', reasons: ['motion'], note: '  ok  ', revision: 'r1' });
    assert.deepEqual(pass.body, { outcome: 'pass', reasons: [], note: 'ok', revision: 'r1' });
    assert.match(validateOutcome({ outcome: 'fail', reasons: [], note: '' }).error, /at least one reason/);
    const fail = validateOutcome({ outcome: 'fail', reasons: ['wrong_image', 'motion'], note: '' });
    assert.deepEqual(fail.body.reasons, ['motion', 'wrong_image'], 'ordine della lista dei motivi');
});

test('validateOutcome rifiuta esiti, motivi sconosciuti e note troppo lunghe', () => {
    assert.match(validateOutcome({ outcome: 'maybe', reasons: [], note: '' }).error, /pass, fail or review/);
    assert.match(validateOutcome({ outcome: 'review', reasons: ['invented'], note: '' }).error, /Unknown reason/);
    const long = validateOutcome({ outcome: 'review', reasons: [], note: 'x'.repeat(NOTE_MAX + 1) });
    assert.match(long.error, /longer than/);
    assert.equal(validateOutcome({ outcome: 'review', reasons: [], note: 'x'.repeat(NOTE_MAX) }).body.note.length, NOTE_MAX);
});

test('validateOutcome usa la lista di motivi del caso se la passa', () => {
    const known = [{ id: 'custom', label: 'Custom' }];
    assert.equal(validateOutcome({ outcome: 'fail', reasons: ['custom'], note: '' }, known).body.reasons[0], 'custom');
    assert.ok(validateOutcome({ outcome: 'fail', reasons: ['motion'], note: '' }, known).error);
    assert.equal(DEFAULT_REASONS.length, 6);
});

test('isDirty: bozza senza esito, esito uguale, esito cambiato', () => {
    assert.equal(isDirty({ reasons: [], note: '  ' }, null), false);
    assert.equal(isDirty({ reasons: ['motion'], note: '' }, null), true);
    const saved = { outcome: 'fail', reasons: ['motion', 'artifact'], note: 'nota' };
    assert.equal(isDirty({ reasons: ['artifact', 'motion'], note: 'nota ' }, saved), false, 'ordine e spazi non contano');
    assert.equal(isDirty({ reasons: ['motion'], note: 'nota' }, saved), true);
    assert.equal(isDirty({ reasons: ['motion', 'artifact'], note: 'altra' }, saved), true);
    assert.equal(isDirty({ reasons: [], note: '' }, { outcome: 'pass', reasons: [] }), false);
});

test('errorMessage preferisce il messaggio del server', () => {
    assert.equal(errorMessage({ responseJSON: { message: 'Case is closed.' } }), 'Case is closed.');
    assert.equal(errorMessage(new Error('boom')), 'boom');
    assert.equal(errorMessage(undefined), 'The request failed.');
});

test('bottomUpLayers mette la base per prima e toglie le superfici', () => {
    const layers = [
        { role: 'labels', itemId: 'L' },
        { role: 'surface', itemId: 'S' },
        { role: 'base', itemId: 'B' },
        { role: 'overlay', itemId: 'O' },
    ];
    assert.deepEqual(bottomUpLayers(layers).map((l) => l.itemId), ['B', 'L', 'O']);
    assert.equal(bottomUpLayers([{ role: 'overlay', itemId: 'O' }]), null, 'senza base non si mostra nulla');
});

test('validateOutcome porta la revision del caso nel body', () => {
    const { body } = validateOutcome({ outcome: 'review', reasons: [], note: '', revision: 'abc' });
    assert.equal(body.revision, 'abc');
});

test('isRevisionConflict riconosce il 409 di file cambiati, non gli altri errori', () => {
    assert.equal(isRevisionConflict({ status: 409 }), true);
    assert.equal(isRevisionConflict({ status: 404 }), false);
    assert.equal(isRevisionConflict(undefined), false);
});

test('judgeBlock: caricamenti, insieme chiuso, obbligatori mancanti', () => {
    const ok = [{ name: 'T1', optional: false, loaded: true }];
    assert.equal(judgeBlock({ caseLoaded: false, setStatus: 'open', statuses: ok }), 'Loading the case…');
    assert.equal(judgeBlock({ caseLoaded: true, setStatus: 'open', statuses: [] }), 'Loading layers…');
    assert.equal(judgeBlock({ caseLoaded: true, setStatus: 'open', statuses: ok }), null);
    assert.equal(judgeBlock({ caseLoaded: true, setStatus: 'closed', statuses: ok }), 'This review set is closed.');
    const bad = [...ok, { name: 'seg', optional: false, loaded: false }];
    assert.equal(judgeBlock({ caseLoaded: true, setStatus: 'open', statuses: bad }),
        'Outcome locked until these layers load: seg.');
});

test('layerStatuses: caricato solo se entrato nella vista; il testo d\'errore resta', () => {
    const layers = [
        { itemId: 'B', name: 'T1', role: 'base' },
        { itemId: 'O', name: 'FLAIR', role: 'overlay', optional: true },
        { itemId: 'S', name: 'seg', role: 'labels' },
    ];
    const errors = new Map([['S', 'Could not load a layer: access denied.']]);
    const st = layerStatuses(layers, new Set(['B', 'O']), errors);
    assert.deepEqual(st.map((s) => s.loaded), [true, true, false]);
    assert.equal(st[2].error, 'Could not load a layer: access denied.');
    assert.equal(st[1].optional, true);
    // base non entrata: nessun overlay entra, e lo stato lo dice anche senza testo d'errore
    const none = layerStatuses(layers, new Set(), new Map());
    assert.ok(none.every((s) => !s.loaded && s.error));
});

test('canResave: solo con un esito salvato, una modifica e nessun salvataggio in corso', () => {
    const saved = { outcome: 'pass', reasons: [], note: 'ok' };
    assert.equal(canResave({ reasons: [], note: 'ok' }, saved, false), false);
    assert.equal(canResave({ reasons: [], note: 'ok, lieve' }, saved, false), true);
    assert.equal(canResave({ reasons: [], note: 'ok, lieve' }, saved, true), false);
    assert.equal(canResave({ reasons: [], note: 'nota' }, null, false), false);
    assert.equal(canResave({ reasons: [], note: 'ok, lieve' }, { ...saved, stale: true }, false), false);
});

test('firstToReview: primo senza esito valido, altrimenti il primo', () => {
    const q = [{ id: 'b', order: 1 }, { id: 'a', order: 0, myOutcome: { outcome: 'pass' } }];
    assert.equal(firstToReview(q).id, 'b');
    assert.equal(firstToReview([{ id: 'a', order: 0, myOutcome: { outcome: 'pass', stale: true } }]).id, 'a');
    assert.equal(firstToReview([{ id: 'a', order: 0, myOutcome: { outcome: 'pass' } }]).id, 'a');
    assert.equal(firstToReview([]), null);
});
