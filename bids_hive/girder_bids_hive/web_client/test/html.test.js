// Test (node --test) contro il modulo PURO atteso `views/html.js`, che il builder
// deve creare estraendo dai view le stringhe HTML (nessun import di jquery/girder).
// Firme richieste (tutte ritornano string):
//   esc(value)
//   sessionFileRowHtml(f)            // riga checkbox, DiademaPanel ~392
//   fileOptionHtml(f, selected)      // <option>, DiademaPanel ~412
//   statusFallbackBadgeHtml(status)  // badge per stato sconosciuto, DiademaPanel ~929
//   batchPanelHeadingHtml(name)      // BatchPanel ~53
//   batchRowHtml(t)                  // BatchMonitor _rowTemplate (374-384)
//   lstaiSectionHtml(results, status), freesurferSectionHtml(results, status),
//   emptyAlertHtml(message)          // ResultsWidget
import test from 'node:test';
import assert from 'node:assert/strict';
import * as h from '../views/html.js';

const XSS = '<img src=x onerror=alert(1)>';
const ESC = '&lt;img src=x onerror=alert(1)&gt;';

function assertSafe(html) {
    assert.ok(!html.includes('<img'), `elemento iniettato: ${html}`);
    assert.ok(html.includes(ESC), `testo non escapato: ${html}`);
}

test('esc neutralizza i caratteri HTML', () => {
    assert.equal(h.esc(XSS), ESC);
    assert.equal(h.esc('"\'&'), '&quot;&#39;&amp;');
    assert.equal(h.esc(null), '');
});

test('riga file di sessione: nome escapato', () => {
    assertSafe(h.sessionFileRowHtml({ name: XSS, file_id: 'a1', modality: 'T1w' }));
});

test('riga file di sessione: attributi escapati', () => {
    const html = h.sessionFileRowHtml({ name: 'x', file_id: '"><img src=x>', modality: '"><b>' });
    assert.ok(!html.includes('<img') && !html.includes('<b>'));
});

test('option file: nome escapato', () => {
    assertSafe(h.fileOptionHtml({ name: XSS, file_id: 'a1' }, false));
});

test('badge stato sconosciuto: escapato', () => {
    assertSafe(h.statusFallbackBadgeHtml(XSS));
});

test('intestazione batch: nome radice escapato', () => {
    assertSafe(h.batchPanelHeadingHtml(XSS));
});

test('riga monitor batch: etichette e messaggi escapati', () => {
    const html = h.batchRowHtml({
        folderId: 'f1', subjectLabel: XSS, sessionLabel: XSS, status: 'running',
        progress: { total: 2, current: 1, message: XSS },
    });
    assert.ok(!html.includes('<img'));
    const html2 = h.batchRowHtml({ folderId: 'f1', sessionLabel: 's', message: XSS, status: 'error' });
    assertSafe(html2);
});

test('risultati FreeSurfer/LST-AI: campi diadema escapati', () => {
    assert.ok(!h.lstaiSectionHtml({ input_type: XSS, lst_version: XSS, lesion_count: 1 }, 'completed').includes('<img'));
    assert.ok(!h.freesurferSectionHtml({ directive: XSS, freesurfer_version: XSS, volumes: { [XSS]: 1 } }, 'completed').includes('<img'));
});

test('messaggio vuoto: escapato', () => {
    assertSafe(h.emptyAlertHtml(XSS));
});

test('LST-AI mostra la dicitura di ricerca, non diagnosi', () => {
    const html = h.lstaiSectionHtml({ lesion_count: 3, total_volume_ml: 1.5 }, 'completed');
    assert.match(html, /research results, not a diagnosis/i);
    // anche senza risultati utili la dicitura non deve sparire
    assert.match(h.lstaiSectionHtml({}, 'completed'), /research results, not a diagnosis/i);
});

test('riga worker push: URL, Test, nessuna rigenerazione prima del salvataggio', () => {
    const html = h.workerRowHtml({ name: 'm', url: 'http://m:8000', tools: ['mriqc'] }, 0);
    assert.match(html, /<option value="push" selected>/);
    assert.ok(html.includes('g-dw-url') && html.includes('>Test<') && html.includes('generated on save'));
    assert.ok(!html.includes('g-diadema-worker-regen'));
});

test('riga worker pull: niente URL, secret nuovo da copiare, ultimo contatto', () => {
    const html = h.workerRowHtml({ name: 'r', mode: 'pull', url: '', tools: ['mriqc'], hasSecret: true,
        secret: 's'.repeat(40) }, 1);
    assert.match(html, /<option value="pull" selected>/);
    assert.ok(!html.includes('g-dw-url'));
    assert.ok(html.includes('s'.repeat(40)) && html.includes('g-diadema-worker-regen'));
    assert.ok(html.includes('>Last contact<'));
});

test('riga worker salvato: "set", Test attivo; con regenerate il secret arriva al salvataggio', () => {
    const row = { name: 'm', url: 'http://m:8000', tools: ['mriqc'], hasSecret: true };
    const html = h.workerRowHtml(row, 0);
    assert.ok(html.includes('>set<') && html.includes('g-diadema-worker-regen') && !html.includes('disabled'));
    const regen = h.workerRowHtml({ ...row, regenerate: true }, 0);
    assert.ok(regen.includes('generated on save') && !regen.includes('g-diadema-worker-regen'));
});

test('riga worker: valori escapati', () => {
    assertSafe(h.workerRowHtml({ name: XSS, mode: 'pull', tools: [] }, 0));
});

test('file di un ruolo obbligatorio: niente "none" se la modalita\' c\'e\', mai un altro file preselezionato', () => {
    const files = [{ file_id: 'a', name: 'sub-1_T1w.nii.gz', modality: 'T1w' },
        { file_id: 'b', name: 'sub-1_FLAIR.nii.gz', modality: 'FLAIR' }];
    const found = h.roleOptionsHtml(files, 'FLAIR', true);
    assert.ok(!found.includes('value=""') && /value="b" selected/.test(found));
    const missing = h.roleOptionsHtml(files.slice(0, 1), 'FLAIR', true);
    assert.ok(missing.startsWith('<option value="">') && !missing.includes('selected'));
    assert.ok(h.roleOptionsHtml(files, 'T2w', false).startsWith('<option value="none">'));
    const two = h.roleOptionsHtml([...files, { file_id: 'c', name: 'sub-1_run-2_FLAIR.nii.gz', modality: 'FLAIR' }],
        'FLAIR', true);
    assert.ok(two.startsWith('<option value="">') && !two.includes('selected'));
});

test('anteprima participant label: valore diverso dalla cartella sub- non valido', () => {
    assert.match(h.participantPreviewHtml('01', '', '01'), /sub-<strong>01.*from folder/s);
    assert.match(h.participantPreviewHtml('01', '01', '01'), /manual/);
    assert.match(h.participantPreviewHtml('02', '02', '01'), /does not match the subject folder sub-01/);
    assert.match(h.participantPreviewHtml('ab1', 'ab_1', ''), /Invalid participant label/);
    assert.match(h.participantPreviewHtml('02', 'sub-02', ''), /Invalid participant label/);
    assert.doesNotMatch(h.participantPreviewHtml('<b>', '', '<b>'), /<b>/);
    assert.match(h.participantPreviewHtml('01', 'sub-01', '01'), /does not match/);
    assert.match(h.participantPreviewHtml('02', '02', ''), /manual/);
    assert.match(h.participantPreviewHtml('', '', ''), /enter the participant label/);
});

test('riga batch di un soggetto senza sessioni: "—" in Session, link sul soggetto', () => {
    const html = h.batchRowHtml({ folderId: 'f1', subjectLabel: 'sub-01', sessionLabel: null, status: 'running' });
    assert.ok(html.includes('<a href="#folder/f1">sub-01</a>'));
    assert.ok(html.includes('<td><span class="text-muted">—</span></td>'));
    assert.doesNotMatch(html, /null|undefined/);
});

test('avviso batch: escapato, vuoto senza avvisi', () => {
    assertSafe(h.batchWarningsHtml([XSS]));
    assert.match(h.batchWarningsHtml(['a']), /alert-warning/);
    assert.equal(h.batchWarningsHtml([]), '');
    assert.equal(h.batchWarningsHtml(undefined), '');
});

test('conteggio file: singolare e plurale', () => {
    assert.equal(h.filesLabel(1), '1 file');
    assert.equal(h.filesLabel(2), '2 files');
});
