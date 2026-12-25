import test from 'node:test';
import assert from 'node:assert/strict';
import * as c from '../views/cohortHtml.js';

test('parametri dai filtri: vuoti esclusi, status e range composti', () => {
    assert.deepEqual(c.buildParams({ rootId: '', sub: ' 01,02 ', suffix: 'T1w', status: { mriqc: 'completed', lstai: '' },
        ranges: { age: ['20', ''], mriqc_cjv: ['', '0.5'], mriqc_efc: ['', ''] } }),
    { sub: '01,02', suffix: 'T1w', status: 'mriqc:completed', range: 'age:20:,mriqc_cjv::0.5' });
    assert.deepEqual(c.buildParams({ status: {}, ranges: {} }), {});
});

test('URL di export con i filtri correnti, codificati', () => {
    assert.equal(c.exportUrl('/api/v1', { group: 'a&b', status: 'mriqc:none' }, 'tsv'),
        '/api/v1/bids_hive/cohort/export?group=a%26b&status=mriqc%3Anone&format=tsv');
});

test('eta 90 = 90+, mancanti, numeri', () => {
    assert.equal(c.formatValue('age', 90), '90+');
    assert.equal(c.formatValue('age', 89), '89');
    assert.equal(c.formatValue('mriqc_cjv', 0.123456), '0.123');
    assert.equal(c.formatValue('sex', null), '—');
});

test('tabella: id nascosti, etichetta di ricerca, escape', () => {
    const html = c.tableHtml(['dataset', 'rootId', 'ses', 'itemId', 'sessionFolderId', 'lstai_research_lesion_count'],
        [{ dataset: '<img src=x>', rootId: 'r1', ses: 'ses-01', itemId: 'i1', sessionFolderId: 'f1',
            lstai_research_lesion_count: 3 }], 'dataset', -1, true);
    assert.ok(!html.includes('<img'));
    assert.ok(!html.includes('r1'));
    assert.ok(html.includes('#item/i1') && html.includes('#folder/f1'));
    assert.ok(html.includes(c.RESEARCH));
    assert.ok(!c.tableHtml(['sub'], [{ sub: 'sub-01' }], 'sub', 1).includes(c.RESEARCH));
    assert.ok(!c.savedHtml([{ _id: 'a', name: '<img>', count: 1 }]).includes('<img>'));
});

test('URL della pagina: solo filtri, e si rileggono', () => {
    assert.equal(c.pageUrl({}), 'bids_hive/cohort');
    assert.equal(c.pageUrl({ rootId: 'r1', sub: '01,02' }), 'bids_hive/cohort/r1?sub=01%2C02');
    assert.deepEqual(c.parseStatus('mriqc:completed,lstai:none'), { mriqc: 'completed', lstai: 'none' });
    assert.deepEqual(c.parseRanges('age:20:,mriqc_cjv::0.5'), { age: ['20', ''], mriqc_cjv: ['', '0.5'] });
});

test('lancio: immagini fuori da ses-, dataset esclusi, motivo quando non c\'e\' nulla', () => {
    const row = (rootId, ses) => ({ rootId, dataset: rootId.toUpperCase(), sessionFolderId: ses });
    const one = c.launchPlan([row('a', 's1'), row('a', null), row('b', null)]);
    assert.equal(one.rootId, 'a');
    assert.ok(one.notes.includes('2 images outside a session or a subject without sessions'));
    assert.ok(one.notes.includes('Excluded datasets (no session to launch): B'));
    const two = c.launchPlan([row('a', 's1'), row('b', 's2')]);
    assert.equal(two.rootId, null);
    assert.ok(two.error.includes('A: 1, B: 1'));
    assert.match(c.launchPlan([]).error, /no image matches/);
    assert.match(c.launchPlan([row('a', null)]).error, /subject without sessions/);
});

test('soggetto senza sessioni: "—" in Session, link sul soggetto, niente null', () => {
    const html = c.tableHtml(['sub', 'ses', 'sessionFolderId'],
        [{ sub: 'sub-01', ses: null, sessionFolderId: 'f1' }], 'sub', 1);
    assert.ok(html.includes('<a href="#folder/f1">sub-01</a>'));
    assert.ok(html.includes('<td>—</td>'));
    assert.doesNotMatch(html, /null|undefined|ses-/);
});

test('filtri della coorte salvata', () => {
    assert.equal(c.savedFiltersText({ count: 3 }), 'saved list of 3 images (filters not stored)');
    assert.equal(c.savedFiltersText({ filters: { rootId: 'r1', sex: 'F' } }, { r1: 'DS' }),
        'Filters when saved: dataset=DS; sex=F');
});

test('tabella: colonne secondarie solo a richiesta', () => {
    const columns = ['sub', 'datatype', 'status_mriqc', 'mriqc_cnr', 'path'];
    const compact = c.tableHtml(columns, [{}], 'sub', 1);
    assert.ok(!compact.includes('data-column="mriqc_cnr"') && !compact.includes('data-column="path"'));
    assert.ok(c.tableHtml(columns, [{}], 'sub', 1, true).includes('data-column="mriqc_cnr"'));
    assert.ok(!c.tableHtml(['sub', 'run'], [{}], 'sub', 1).includes('data-column="run"'));
    assert.ok(c.tableHtml(['sub', 'run'], [{ run: '2' }], 'sub', 1).includes('data-column="run"'));
});
