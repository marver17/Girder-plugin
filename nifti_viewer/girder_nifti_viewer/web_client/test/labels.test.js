// Test (node --test) della logica pura delle etichette (`utils/labels.js`): statistiche, LUT, legenda.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
    labelStats, labelVolumeMm3, labelCentroidVoxel, nearestLabelVoxel,
    parseLut, legendTsv, legendFileName,
    displayRgb, hideInLut, maskLabels, legendEntries, matchesQuery, hiddenExcept,
} from '../utils/labels.js';

const IDENTITY = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];

test('labelStats: conteggi e centroidi su un volume a blocchi', () => {
    // dims [nx, ny, nz] = [4, 3, 2]; etichetta 1 per i < 2, etichetta 2 in (3,0,0) e (3,2,1).
    const dims = [4, 3, 2];
    const img = new Uint8Array(24);
    for (let k = 0; k < 2; k++) for (let j = 0; j < 3; j++) for (let i = 0; i < 2; i++) img[i + 4 * (j + 3 * k)] = 1;
    img[3 + 4 * (0 + 3 * 0)] = 2;
    img[3 + 4 * (2 + 3 * 1)] = 2;

    const { stats, outOfRange } = labelStats(img, dims, 0, 1, 0);
    assert.equal(stats.get(0).voxels, 10);
    assert.deepEqual(stats.get(1), { voxels: 12, si: 6, sj: 12, sk: 6 });
    assert.deepEqual(stats.get(2), { voxels: 2, si: 6, sj: 2, sk: 1 });
    assert.equal(stats.size, 3);
    assert.deepEqual(outOfRange, { voxels: 0, values: [] });

    assert.deepEqual(labelCentroidVoxel(stats.get(1)), { i: 0.5, j: 1, k: 0.5 });
    assert.deepEqual(labelCentroidVoxel(stats.get(2)), { i: 3, j: 1, k: 0.5 });
});

test('labelStats: il frame 4D giusto, con offset frame * nx*ny*nz', () => {
    const dims = [2, 2, 2];
    const img = new Uint16Array(16);
    img.fill(1, 0, 8);
    img.fill(7, 8, 16);
    const f0 = labelStats(img, dims, 0, 1, 0).stats;
    const f1 = labelStats(img, dims, 1, 1, 0).stats;
    assert.deepEqual([...f0.keys()], [1]);
    assert.equal(f0.get(1).voxels, 8);
    assert.deepEqual([...f1.keys()], [7]);
    assert.equal(f1.get(7).voxels, 8);
});

test('labelStats: frame fuori dal volume errore', () => {
    assert.throws(() => labelStats(new Uint8Array(8), [2, 2, 2], 1, 1, 0), RangeError);
});

test('labelStats: float con slope e inter, arrotondati', () => {
    // 0.4*2+0.5=1.3 -> 1; 2.6*2+0.5=5.7 -> 6; 1.2*2+0.5=2.9 -> 3; -0.6*2+0.5=-0.7 -> -1 (fuori)
    const img = new Float32Array([0.4, 2.6, 1.2, -0.6]);
    const { stats, outOfRange } = labelStats(img, [4, 1, 1], 0, 2, 0.5);
    assert.deepEqual([...stats.keys()].sort((a, b) => a - b), [1, 3, 6]);
    assert.deepEqual(outOfRange, { voxels: 1, values: [-1] });
});

test('labelStats: slope 0 o NaN contano come 1, inter NaN come 0', () => {
    const img = new Uint16Array([3, 3, 5]);
    for (const [s, b] of [[0, 0], [NaN, NaN], [1, 0]]) {
        const { stats } = labelStats(img, [3, 1, 1], 0, s, b);
        assert.equal(stats.get(3).voxels, 2);
        assert.equal(stats.get(5).voxels, 1);
    }
});

test('labelStats: negativi e > 65535 fuori dalla Map, contati in outOfRange', () => {
    const img = new Int32Array([-1, 0, 65535, 65536, -5, 65536]);
    const { stats, outOfRange } = labelStats(img, [6, 1, 1], 0, 1, 0);
    assert.deepEqual([...stats.keys()], [0, 65535]);
    assert.deepEqual(outOfRange, { voxels: 4, values: [-5, -1, 65536] });
});

test('labelStats: valori fuori range distinti limitati a 50, conteggio completo', () => {
    const img = new Int32Array(60);
    for (let n = 0; n < 60; n++) img[n] = 65536 + n;
    const { stats, outOfRange } = labelStats(img, [60, 1, 1], 0, 1, 0);
    assert.equal(stats.size, 0);
    assert.equal(outOfRange.voxels, 60);
    assert.equal(outOfRange.values.length, 50);
});

test('labelVolumeMm3: voxel per |det| della 3x3 dell affine', () => {
    const aff = [[2, 0, 0, 0], [0, 3, 0, 0], [0, 0, 4, 0], [0, 0, 0, 1]];
    assert.equal(labelVolumeMm3(10, aff), 240);
    // Orientamento invertito: il volume resta positivo.
    const flip = [[-2, 0, 0, 0], [0, 3, 0, 0], [0, 0, 4, 0], [0, 0, 0, 1]];
    assert.equal(labelVolumeMm3(10, flip), 240);
    assert.equal(labelVolumeMm3(5, IDENTITY), 5);
});

test('nearestLabelVoxel: il voxel dell etichetta piu vicino, nel frame giusto', () => {
    const dims = [5, 1, 1];
    const img = new Uint8Array([0, 1, 0, 0, 1]);
    assert.deepEqual(nearestLabelVoxel(img, dims, 0, 1, { i: 3, j: 0, k: 0 }), { i: 4, j: 0, k: 0 });
    assert.deepEqual(nearestLabelVoxel(img, dims, 0, 1, { i: 0, j: 0, k: 0 }), { i: 1, j: 0, k: 0 });
    assert.equal(nearestLabelVoxel(img, dims, 0, 9, { i: 0, j: 0, k: 0 }), null);
    const four = new Uint8Array([0, 0, 0, 0, 0, 1, 0, 0, 0, 0]);
    assert.deepEqual(nearestLabelVoxel(four, dims, 1, 1, { i: 0, j: 0, k: 0 }), { i: 0, j: 0, k: 0 });
});

test('nearestLabelVoxel: stessa scala di labelStats (slope)', () => {
    const img = new Float32Array([0.4, 0.2]);
    assert.deepEqual(nearestLabelVoxel(img, [2, 1, 1], 0, 1, { i: 1, j: 0, k: 0 }, 2, 0), { i: 0, j: 0, k: 0 });
});

test('parseLut: dseg.tsv con colori, colore invalido -> rgb null', () => {
    const text = 'index\tname\tcolor\n0\tbackground\t#000000\n1\tLeft-Hippocampus\t#d68c4d\n2\tRight\tnotahex\n';
    const r = parseLut(text);
    assert.equal(r.format, 'bids');
    assert.deepEqual(r.table.get(1), { name: 'Left-Hippocampus', rgb: [214, 140, 77] });
    assert.deepEqual(r.table.get(0).rgb, [0, 0, 0]);
    assert.equal(r.table.get(2).rgb, null);
    assert.deepEqual(r.errors, []);
});

test('parseLut: dseg.tsv senza colonna color, righe malformate segnalate', () => {
    const text = 'index\tname\nx\tBad\n3\n4\tOk\n';
    const r = parseLut(text);
    assert.equal(r.format, 'bids');
    assert.deepEqual([...r.table.keys()], [4]);
    assert.deepEqual(r.errors.map((e) => e.line), [2, 3]);
});

test('parseLut: ITK-SNAP con commento, VIS ignorato, errori con numero di riga', () => {
    const lines = [
        '# ITK-SnAP Label Description',
        '################################################',
        '#IDX   -R-  -G-  -B-  -A--  VIS MSH  LABEL',
        '    0     0    0    0        0    0    0    "Clear Label"',
        '    1   255    0    0        0    1    0    "Left-Hippocampus"',
        '    2   0  300    0        1    1    0    "bad colour"',
        '    3     0    0    1        1    1    0    "Dup"',
        '    1     0    0    1        1    1    0    "again"',
        '    4     1    2    3        1    1    0    unquoted',
    ];
    const r = parseLut(lines.join('\n'));
    assert.equal(r.format, 'itk');
    assert.deepEqual([...r.table.keys()], [0, 1, 3]);
    assert.deepEqual(r.table.get(1), { name: 'Left-Hippocampus', rgb: [255, 0, 0] });
    const at = (s) => lines.findIndex((l) => l.includes(s)) + 1;
    assert.deepEqual(r.errors, [
        { line: at('bad colour'), reason: 'colore non valido' },
        { line: at('again'), reason: 'indice duplicato' },
        { line: at('unquoted'), reason: 'riga non riconosciuta' },
    ]);
});

test('parseLut: FreeSurferColorLUT con commenti e righe malformate', () => {
    const text = [
        '# $Id$',
        '#No. Label Name:  R   G   B   A',
        '  0   Unknown           0   0   0   0',
        '  2   Left-Cerebral-White-Matter  245 245 245 0',
        '  x   Bad  1 2 3 4',
        '  5   Name  256 0 0 0',
        '',
    ].join('\n');
    const r = parseLut(text);
    assert.equal(r.format, 'freesurfer');
    assert.deepEqual(r.table.get(2), { name: 'Left-Cerebral-White-Matter', rgb: [245, 245, 245] });
    assert.deepEqual(r.errors.map((e) => e.line), [5, 6]);
    assert.equal(r.table.has(5), false);
});

test('parseLut: indici 0..65535, notDrawable oltre 16383', () => {
    const text = 'index\tname\n16383\ta\n16384\tb\n65535\tc\n65536\td\n-1\te\n';
    const r = parseLut(text);
    assert.deepEqual([...r.table.keys()], [16383, 16384, 65535]);
    assert.deepEqual(r.notDrawable, [16384, 65535]);
    assert.deepEqual(r.errors.map((e) => e.line), [5, 6]);
});

test('parseLut: duplicati, vale la prima', () => {
    const r = parseLut('index\tname\n1\ta\n1\tb\n');
    assert.equal(r.table.get(1).name, 'a');
    assert.equal(r.errors.length, 1);
    assert.equal(r.errors[0].line, 3);
    assert.equal(r.errors[0].reason, 'indice duplicato');
});

test('parseLut: nomi senza caratteri di controllo e tagliati a 128', () => {
    const r = parseLut(`index\tname\n1\tCe\u0001rv\u007fo\n2\t${'x'.repeat(200)}\n`);
    assert.equal(r.table.get(1).name, 'Cervo');
    assert.equal(r.table.get(2).name.length, 128);
});

test('parseLut: file troppo grande o con troppe righe, nessuna tabella', () => {
    const big = parseLut(`#${'x'.repeat(1024 * 1024)}`);
    assert.equal(big.format, null);
    assert.equal(big.table.size, 0);
    assert.equal(big.errors[0].line, 0);
    const many = parseLut('# riga\n'.repeat(20001));
    assert.equal(many.format, null);
    assert.equal(many.errors[0].line, 0);
});

test('parseLut: formato non riconosciuto -> format null e un errore', () => {
    const r = parseLut('hello world\nfoo bar\n');
    assert.equal(r.format, null);
    assert.equal(r.table.size, 0);
    assert.equal(r.errors.length, 1);
    assert.equal(parseLut('').format, null);
});

test('legendTsv: intestazione, nomi protetti da formule, tab e a capo sostituiti', () => {
    const rows = [
        { index: 1, name: '=HYPERLINK("x")', voxels: 10, volume_mm3: 2.5 },
        { index: 2, name: 'a\tb\nc', voxels: 3, volume_mm3: 0.5 },
        { index: 3, name: '-x', voxels: 1, volume_mm3: 1 },
        { index: 4, name: '@a', voxels: 1, volume_mm3: 1 },
    ];
    assert.equal(legendTsv(rows), [
        'index\tname\tvoxels\tvolume_mm3',
        '1\t\'=HYPERLINK("x")\t10\t2.5',
        '2\ta b c\t3\t0.5',
        '3\t\'-x\t1\t1',
        '4\t\'@a\t1\t1',
        '',
    ].join('\n'));
});

test('legendTsv: formula protetta anche con virgolette iniziali', () => {
    const out = legendTsv([{ index: 1, name: '"=HYPERLINK("x")', voxels: 1, volume_mm3: 1 }, { index: 2, name: ' "+1', voxels: 1, volume_mm3: 1 }]);
    assert.equal(out.split('\n')[1].split('\t')[1], '\'"=HYPERLINK("x")');
    assert.equal(out.split('\n')[2].split('\t')[1], '\' "+1');
    assert.equal(legendTsv([{ index: 3, name: 'a"b=c', voxels: 1, volume_mm3: 1 }]).split('\n')[1].split('\t')[1], 'a"b=c');
});

test('legendFileName: solo entita alfanumeriche valide', () => {
    assert.equal(legendFileName({ sub: 'sub-01', ses: 'ses-02' }, 'lesion'), 'sub-01_ses-02_desc-lesion_labelvolumes.tsv');
    assert.equal(legendFileName({ sub: 'sub-01' }, undefined), 'sub-01_labelvolumes.tsv');
    assert.equal(legendFileName({ sub: 'sub-01', ses: null }, null), 'sub-01_labelvolumes.tsv');
    assert.equal(legendFileName({ sub: 'sub-01/../x' }, undefined), 'labelvolumes.tsv');
    assert.equal(legendFileName({ sub: 'sub-01', ses: 'ses-02;rm' }, undefined), 'labelvolumes.tsv');
    assert.equal(legendFileName({ sub: 'sub-01' }, 'a b'), 'labelvolumes.tsv');
    assert.equal(legendFileName(undefined, undefined), 'labelvolumes.tsv');
});

test('parseLut: dseg.tsv con colonna colore (sostituisce il vecchio parseDsegTsv)', () => {
    const table = parseLut('index\tname\tcolor\r\n0\tbackground\tn/a\r\n3\tLesion\t#ff0000\r\n\r\nx\tbad\t\n').table;
    assert.deepEqual(table.get(3), { name: 'Lesion', rgb: [255, 0, 0] });
    assert.equal(table.get(0).rgb, null);
    assert.equal(table.size, 2);
    assert.equal(parseLut('foo\tbar\n1\t2\n').table.size, 0);
});

test('displayRgb: un nero o assente diventa un colore visibile, gli altri restano', () => {
    assert.deepEqual(displayRgb({ rgb: [200, 10, 10] }, 7), [200, 10, 10]);
    const black = displayRgb({ rgb: [0, 0, 0] }, 7);
    assert.ok(Math.max(...black) >= 128);
    assert.deepEqual(displayRgb(null, 7), black);
});

test('hideInLut: alpha 0 solo per le etichette nascoste presenti nella LUT', () => {
    const lut = { I: [0, 1, 2], A: [0, 255, 255], R: [0, 1, 2], G: [0, 1, 2], B: [0, 1, 2] };
    hideInLut(lut, new Set([2, 99]));
    assert.deepEqual(lut.A, [0, 255, 0]);
});

test('maskLabels: copia con le nascoste a 0, l originale intatto, stesso tipo', () => {
    const img = Int16Array.from([0, 1, 2, 3, 2, -4]);
    const out = maskLabels(img, new Set([2, 70000]));
    assert.ok(out instanceof Int16Array);
    assert.deepEqual([...out], [0, 1, 0, 3, 0, -4]);
    assert.deepEqual([...img], [0, 1, 2, 3, 2, -4]);
});

test('maskLabels con scala: confronta il valore scalato arrotondato, come labelStats', () => {
    // uint8 con slope 2 e inter 1: grezzi 0,1,2 -> etichette 1,3,5. Nascondere 3 deve togliere il grezzo 1.
    const raw = Uint8Array.from([0, 1, 2]);
    assert.deepEqual([...labelStats(raw, [3, 1, 1], 0, 2, 1).stats.keys()], [1, 3, 5]);
    const out = maskLabels(raw, new Set([3]), 2, 1);
    assert.ok(out instanceof Float64Array); // il grezzo di 0 (-0.5) non sta in uint8: copia nella scala
    assert.deepEqual([...out], [1, 0, 5]);
    assert.deepEqual([...raw], [0, 1, 2]);
});

test('maskLabels con scala float: 0.4*2 arrotonda a 1 e si nasconde', () => {
    const out = maskLabels(Float32Array.from([0.4, 1]), new Set([1]), 2, 0);
    assert.deepEqual([...out], [0, 2]);
});

test('maskLabels senza scala: il tipo del volume resta, anche per uint8', () => {
    const out = maskLabels(Uint8Array.from([0, 1, 2]), new Set([2]));
    assert.ok(out instanceof Uint8Array);
    assert.deepEqual([...out], [0, 1, 0]);
    assert.ok(maskLabels(Int16Array.from([2]), new Set([2]), 1, 0) instanceof Int16Array);
});

test('legendEntries: esclude lo sfondo, mm3 dall affine, sconosciute solo con una LUT', () => {
    const stats = new Map([[0, { voxels: 9 }], [3, { voxels: 4 }], [5, { voxels: 2 }]]);
    const table = new Map([[3, { name: 'Left-Hippocampus', rgb: [1, 2, 3] }]]);
    const rows = legendEntries(stats, table, [[2, 0, 0, 0], [0, 2, 0, 0], [0, 0, 2, 0], [0, 0, 0, 1]]);
    assert.deepEqual(rows.map((r) => [r.index, r.name, r.voxels, r.mm3, r.unknown]), [
        [3, 'Left-Hippocampus', 4, 32, false],
        [5, null, 2, 16, true],
    ]);
    // senza LUT ogni etichetta e' nascondibile (nessuna sconosciuta)
    assert.equal(legendEntries(stats, null, [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]).every((r) => !r.unknown), true);
});

test('matchesQuery: sottostringa senza maiuscole, o indice esatto', () => {
    const left = { index: 17, name: 'Left-Hippocampus' };
    const right = { index: 53, name: 'Right-Hippocampus' };
    assert.equal(matchesQuery(left, 'hippocampus'), true);
    assert.equal(matchesQuery(right, 'HIPPO'), true);
    assert.equal(matchesQuery(left, '17'), true);
    assert.equal(matchesQuery(left, '1'), false);
    assert.equal(matchesQuery(right, '   '), true);
});

test('hiddenExcept: isola una etichetta, le sconosciute restano visibili', () => {
    const rows = [
        { index: 1, name: 'a', unknown: false },
        { index: 2, name: 'b', unknown: false },
        { index: 9, name: null, unknown: true },
    ];
    assert.deepEqual([...hiddenExcept(rows, new Set([2]))], [1]);
});
