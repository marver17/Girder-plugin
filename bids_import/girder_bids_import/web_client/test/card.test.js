import test from 'node:test';
import assert from 'node:assert/strict';
import { cardHtml, derivativesHtml, validationHtml, derivedFromHtml, linkHtml, participantsHtml, textFilesHtml, TEXT_FILE } from '../views/card.js';

const XSS = '<img src=x onerror=alert(1)>';

test('ogni campo del file passa dall\'escape', () => {
    const html = cardHtml({
        present: true,
        description: {
            Name: XSS, BIDSVersion: XSS, License: XSS, Authors: [XSS], Funding: [XSS], Acknowledgements: XSS,
            GeneratedBy: [{ Name: XSS, Version: XSS, Description: XSS, CodeURL: XSS, Container: { Type: XSS, Tag: XSS } }],
            SourceDatasets: [{ URL: XSS, Version: XSS }], ReferencesAndLinks: [XSS],
        },
        participants: { count: 3, columns: [{ name: XSS, LongName: XSS, Description: XSS, kind: 'categorical',
            counts: { [XSS]: 2 }, labels: { [XSS]: XSS }, missing: 1 }] },
    });
    assert.ok(!html.includes('<img'), html);
});

test('link solo http(s) e DOI', () => {
    assert.match(linkHtml('10.18112/openneuro.ds000001.v1.0.0'), /href="https:\/\/doi\.org\/10\.18112/);
    assert.match(linkHtml('https://doi.org/10.1000/xyz'), /doi:10\.1000\/xyz/);
    assert.match(linkHtml('https://github.com/nipreps/mriqc'), /href="https:\/\/github\.com/);
    assert.ok(!linkHtml('javascript:alert(1)').includes('href'));
    assert.ok(!linkHtml('"><script>').includes('<script'));
});

test('derivato: badge, pipeline e senza partecipanti', () => {
    const html = cardHtml({ present: true, readable: true, valid: true,
        description: { Name: 'QC', DatasetType: 'derivative', GeneratedBy: [{ Name: 'MRIQC', Version: '25.1' }] } });
    assert.match(html, /label-info">derivative/);
    assert.match(html, /<strong>MRIQC <span class="g-bids-muted">25\.1<\/span><\/strong>/);
    assert.ok(!html.includes('Participants'));
    assert.ok(!html.includes('g-bids-reindex'));
    assert.match(cardHtml({ present: true, description: {} }, { canIndex: true }), /g-bids-reindex/);
});

test('partecipanti: barre, mediana, colonne non mostrate', () => {
    const html = participantsHtml({ count: 25, columns: [
        { name: 'participant_id', kind: 'text', n: 25 },
        { name: 'sex', LongName: 'Sex', kind: 'categorical', counts: { F: 12, M: 12 }, missing: 1, labels: { F: 'female' } },
        { name: 'age', kind: 'numeric', n: 24, median: 32, q1: 27, q3: 38, Units: 'year' },
        { name: 'notes', kind: 'text', n: 24 },
    ] });
    assert.match(html, /badge">25/);
    assert.ok(!html.includes('participant_id'));
    assert.match(html, /female \(F\)/);
    assert.ok(!html.includes('<code>sex</code>'));  // LongName uguale al nome: niente ripetizione
    assert.match(html, /width:48%/);  // 12 su 25
    assert.match(html, />n\/a</);
    assert.match(html, /<strong>32<\/strong> year/);
    assert.match(html, /IQR 27–38 year/);
    assert.match(html, /24 values \(not shown\)/);
});

test('valori con nomi del prototipo non prendono etichette ereditate', () => {
    const html = participantsHtml({ count: 6, columns: [{ name: 'g', kind: 'categorical', counts: { constructor: 6 }, labels: {} }] });
    assert.ok(!html.includes('native code') && html.includes('>constructor<'));
});

test('file illeggibile', () => {
    assert.match(cardHtml({ present: true, readable: false, description: { DatasetType: 'raw' } }), /unreadable/);
});

test('derivati: solo le cartelle indicizzate, con pipeline e link', () => {
    const html = derivativesHtml([
        { _id: 'a1', name: 'mriqc', bids: { description: { Name: 'DIADEMA MRI QC', GeneratedBy: [{ Name: 'MRIQC', Version: '25.1' }] } } },
        { _id: 'b2', name: 'scratch' },
        { _id: XSS, name: XSS, bids: { description: { Name: XSS, GeneratedBy: [{ Name: XSS }] } } },
    ]);
    assert.match(html, /badge">2/);
    assert.match(html, /href="#folder\/a1">mriqc<\/a>/);
    assert.match(html, /MRIQC 25\.1/);
    assert.ok(!html.includes('scratch') && !html.includes('<img'));
    assert.equal(derivativesHtml([{ _id: 'x', name: 'tmp' }]), '');
    assert.match(derivativesHtml([{ _id: 'a', name: 'a', bids: {} }], true), /among the first 100 folders/);
});

test('derivato: link al dataset di origine', () => {
    assert.match(derivedFromHtml({ _id: 'r1', name: 'raw', bids: { description: { Name: 'Study' } } }),
        /Derived from <a href="#folder\/r1">Study<\/a>/);
    assert.equal(derivedFromHtml(null), '');
    const html = cardHtml({ present: true, description: { DatasetType: 'derivative' } },
        { source: { _id: 'r1', name: 'raw', bids: {} } });
    assert.match(html, /Derived from <a href="#folder\/r1">raw<\/a>/);
});

test('README e CHANGES: testo con escape, README aperto, troppo grande come link', () => {
    const html = textFilesHtml([
        { name: 'README.md', text: `# Study\n${XSS}\n<script>x</script>` },
        { name: 'CHANGES', url: '/api/v1/item/c/download', missing: 'large' },
        { name: 'README.txt', url: '/x', missing: 'multiple' },
    ]);
    assert.ok(!html.includes('<img') && !html.includes('<script'));
    assert.match(html, /<details class="g-bids-section g-bids-textfile" open><summary><h5>README\.md/);
    assert.match(html, /<details class="g-bids-section g-bids-textfile"><summary><h5>CHANGES/);
    assert.match(html, /Too large to show here: <a href="\/api\/v1\/item\/c\/download"/);
    assert.match(html, /more than one file/);
    assert.match(textFilesHtml([{ name: 'README', url: '/x' }]), /Could not be read/);
    assert.ok(['README', 'readme.md', 'CHANGES.txt', 'README.rst'].every((n) => TEXT_FILE.test(n)));
    assert.ok(!['README.html', 'my_README', 'CHANGES.md.bak'].some((n) => TEXT_FILE.test(n)));
});

test('validazione: stati, riassunto con codici, pulsanti solo con permesso', () => {
    assert.equal(validationHtml({}, false), '');
    assert.match(validationHtml({}, true), /Not validated yet.*g-bids-validate"/);
    const running = validationHtml({ status: 'running' }, true);
    assert.match(running, /being validated/);
    assert.match(running, /g-bids-validate-cancel/);
    assert.doesNotMatch(validationHtml({ status: 'running' }, false), /Cancel/);
    const done = validationHtml({ status: 'completed', results: {
        valid: false, errors: 2, warnings: 1, validator_version: 'bids-validator 3.1.1',
        codes: [{ code: 'NIFTI_HEADER_UNREADABLE', severity: 'error', count: 2, message: '<b>x</b>' }] } }, false);
    assert.match(done, /not valid<\/span> 2 errors, 1 warnings/);
    assert.match(done, /&lt;b&gt;x&lt;\/b&gt;/);  // messaggio del validatore escapato
    assert.doesNotMatch(done, /Validate again/);
    assert.match(validationHtml({ status: 'error', error: { message: 'Job finished without results.' } }, true),
        /without results.*Validate/);
});
