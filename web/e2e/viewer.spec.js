/** Viewer: strati, superfici, pannelli affiancati, P/N e istogramma, con un dataset e immagini inventati. */
import { Buffer } from 'node:buffer';
import process from 'node:process';
import { gzipSync } from 'node:zlib';

import { expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const N = 32;

/** NIfTI-1 uint8 di N voxel per lato, 1 mm, centrato sull'origine. */
function nifti(value) {
    const b = Buffer.alloc(352 + N ** 3);
    b.writeInt32LE(348, 0);
    [3, N, N, N, 1, 1, 1, 1].forEach((v, i) => b.writeInt16LE(v, 40 + 2 * i));
    b.writeInt16LE(2, 70);
    b.writeInt16LE(8, 72);
    for (let i = 0; i < 4; i++) b.writeFloatLE(1, 76 + 4 * i);
    b.writeFloatLE(352, 108);
    b.writeInt16LE(1, 254); // sform
    [0, 1, 2].forEach((r) => [0, 1, 2, 3].forEach((c) => {
        b.writeFloatLE(c === 3 ? -N / 2 : Number(r === c), 280 + 16 * r + 4 * c);
    }));
    b.write('n+1\0', 344);
    for (let k = 0; k < N; k++) {
        for (let j = 0; j < N; j++) {
            for (let i = 0; i < N; i++) b[352 + i + N * (j + N * k)] = value(Math.hypot(i - N / 2, j - N / 2, k - N / 2));
        }
    }
    return gzipSync(b);
}

/** Ottaedro in formato superficie FreeSurfer, con il `cras` nel footer (coordinate scanner). */
function surface(radius) {
    const points = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
    const faces = [[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]];
    const head = Buffer.from([0xff, 0xff, 0xfe, ...Buffer.from('synthetic\n\n')]);
    const body = Buffer.alloc(8 + 12 * points.length + 12 * faces.length);
    body.writeInt32BE(points.length, 0);
    body.writeInt32BE(faces.length, 4);
    points.flat().forEach((v, i) => body.writeFloatBE(v * radius, 8 + 4 * i));
    faces.flat().forEach((v, i) => body.writeInt32BE(v, 8 + 12 * points.length + 4 * i));
    return Buffer.concat([head, body, Buffer.from('valid = 1\ncras = 0 0 0\n')]);
}

// --- albero sintetico: collezione / dataset / sub / ses / anat e derivatives ---
let serial = 0;
const newId = () => (++serial).toString(16).padStart(24, '0');
const COLLECTION = newId();
const folders = new Map();
const items = new Map();
const folder = (name, parentId, parentCollection = 'folder') => {
    const doc = { _id: newId(), name, parentId, parentCollection };
    folders.set(doc._id, doc);
    return doc._id;
};
const item = (name, folderId, bytes) => {
    const doc = { _id: newId(), name, folderId };
    items.set(doc._id, { doc, bytes });
    return doc._id;
};
const brain = (r) => (r < 14 ? Math.round(200 - 8 * r) : 0);
const DS = folder('Synthetic BIDS', COLLECTION, 'collection');
const DERIVATIVES = folder('derivatives', DS);
const SEGTOOL = folder('synthseg', DERIVATIVES);
const FS = folder('freesurfer', DERIVATIVES);
const T1 = {};
for (const [sub, sessions] of [['sub-01', ['ses-1', 'ses-2']], ['sub-02', ['ses-1']]]) {
    const subject = folder(sub, DS);
    for (const ses of sessions) {
        const anat = folder('anat', folder(ses, subject));
        T1[`${sub} ${ses}`] = item(`${sub}_${ses}_T1w.nii.gz`, anat, nifti(brain));
    }
}
const SEG = item('sub-01_ses-1_aseg.nii.gz', folder('ses-1', folder('sub-01', SEGTOOL)),
    nifti((r) => (r < 5 ? 17 : 0)));
const RECON = folder('sub-01_ses-1', FS);
const SURF = folder('surf', RECON);
const SURFACES = Object.fromEntries(['lh.white', 'rh.white', 'lh.pial', 'rh.pial', 'lh.inflated', 'lh.sphere']
    .map((name) => [name, item(name, SURF, surface(name.endsWith('pial') ? 12 : 9))]));
// volumi FreeSurfer: uno da guardare e uno intermedio (si elencano soltanto)
const MRI = folder('mri', RECON);
for (const name of ['rawavg.mgz', 'T1.mgz']) item(name, MRI, nifti(brain));
const A = T1['sub-01 ses-1'];

// overlay per vertice delle superfici sintetiche (6 vertici) e una LUT scelta a mano
const ints = (...values) => {
    const b = Buffer.alloc(4 * values.length);
    values.forEach((v, i) => b.writeInt32BE(v, 4 * i));
    return b;
};
const curv = (values) => {
    const b = Buffer.alloc(15 + 4 * values.length);
    b.fill(0xff, 0, 3);
    b.writeInt32BE(values.length, 3);
    b.writeInt32BE(1, 11);
    values.forEach((v, i) => b.writeFloatBE(v, 15 + 4 * i));
    return b;
};
const parcel = (i, name, rgb) => [ints(i, name.length + 1), Buffer.from(`${name}\0`), ints(...rgb, 0)];
const annot = Buffer.concat([ints(6), ...[0, 1, 2, 3, 4, 5].map((v) => ints(v, 60 + (20 << 8) + (220 << 16))),
    ints(1, -2, 1, 0, 1), ...parcel(0, 'precentral', [60, 20, 220])]);
item('lh.thickness', SURF, curv([0, 1, 2, 3, 4, 5]));
item('lh.aparc.annot', folder('label', RECON), annot);
item('custom_lut.tsv', folder('ses-1', folder('sub-01', folder('luts', DERIVATIVES))),
    Buffer.from('index\tname\n17\tMy region\n'));

function serve(girder) {
    const query = (request) => new URL(request.url()).searchParams;
    Object.assign(girder.routes, {
        folder: (request) => {
            const q = query(request);
            const all = [...folders.values()].filter((f) => f.parentId === q.get('parentId')
                && (!q.get('name') || f.name === q.get('name'))).sort((a, b) => a.name.localeCompare(b.name));
            const offset = Number(q.get('offset') ?? 0);
            return { json: all.slice(offset, offset + (Number(q.get('limit') ?? 0) || all.length)) };
        },
        item: (request) => ({ json: [...items.values()].map((i) => i.doc)
            .filter((i) => i.folderId === query(request).get('folderId')) }),
        [`collection/${COLLECTION}`]: { _id: COLLECTION, name: 'Synthetic study' },
    });
    for (const doc of folders.values()) {
        girder.routes[`folder/${doc._id}`] = doc;
        girder.routes[`folder/${doc._id}/position`] = () => ({ json: [...folders.values()]
            .filter((f) => f.parentId === doc.parentId).map((f) => f.name).sort((a, b) => a.localeCompare(b))
            .indexOf(doc.name) });
    }
    for (const { doc, bytes } of items.values()) {
        girder.routes[`item/${doc._id}`] = { ...doc, size: bytes.length,
            nifti: doc.name.endsWith('.gz') ? { meta: { dimensions: [N, N, N] } } : undefined };
        girder.routes[`item/${doc._id}/files`] = [{ _id: `f${doc._id}`, name: doc.name, size: bytes.length }];
        girder.routes[`file/f${doc._id}/download`] = () => ({ contentType: 'application/octet-stream', body: bytes });
    }
}

const readouts = (page) => page.getByLabel('Values at the crosshair');
const noScroll = async (page) => expect(await page.evaluate(
    () => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);

test.beforeEach(async ({ page, girder }) => {
    await signedIn(page);
    serve(girder);
});

const SIZES = { desktop: { width: 1440, height: 900 }, 390: { width: 390, height: 844 } };

for (const [size, viewport] of Object.entries(SIZES)) {
    test(`viewer at ${size}: overlay with its LUT, surfaces, side by side`, async ({ page }) => {
        const urls = [];
        page.on('request', (request) => urls.push(request.url()));
        await page.setViewportSize(viewport);
        await page.goto(`#/nifti/compare?items=${A}`);
        await expect(readouts(page)).toContainText('T1w.nii.gz: ');
        // tutta la larghezza
        expect((await page.locator('.ng-v').boundingBox()).width).toBeGreaterThan(viewport.width - 140);

        const openImage = page.getByRole('button', { name: 'Open image…' });
        const dialog = page.getByRole('dialog', { name: 'Open image…' });
        // ogni vista dice di chi e'
        await expect(page.locator('.ng-pane-title')).toHaveText('sub-01 ses-1 · T1w.nii.gz');
        await openImage.click();
        // elenco raggruppato, nome BIDS a pezzi, tipo, matrice e peso
        await expect(dialog.locator('legend')).toHaveText(['FreeSurfer (recon-all)', 'synthseg', 'Surfaces']);
        // gli intermedi di FreeSurfer stanno in un gruppo chiuso
        await expect(dialog.getByText('rawavg', { exact: true })).toBeHidden();
        await dialog.getByText('Other files (1)').click();
        await expect(dialog.getByText('rawavg', { exact: true })).toBeVisible();
        const row = (name) => dialog.locator('label.ng-picker-row', { hasText: name });
        await expect(row('aseg.nii.gz')).toContainText('Segmentation');
        await expect(row('aseg.nii.gz')).toContainText('32 × 32 × 32');
        await dialog.getByLabel('Search images').fill('synthseg aseg');
        await row('aseg.nii.gz').click();
        await page.screenshot({ path: `${DIR}/s3-picker-${size}.png` });
        await dialog.getByRole('button', { name: 'Add as overlay' }).click();
        await expect(readouts(page)).toContainText('aseg.nii.gz: 17 Left-Hippocampus');
        await expect(page.getByText('Research results, not a diagnosis.')).toBeVisible();

        // superfici: spente col rendering software, si accendono a mano; inflated solo in 3D; sphere non si elenca
        const panel = page.getByRole('complementary', { name: 'Sidebar' });
        await expect(panel.getByRole('heading', { name: 'Surfaces' })).toBeVisible();
        await expect(panel.locator('.ng-surfaces li')).toHaveCount(3);
        await expect(panel.getByRole('checkbox', { name: 'lh.pial' })).not.toBeChecked();
        await panel.getByRole('button', { name: 'Show white + pial' }).click();
        await expect(page).toHaveURL(new RegExp(`surfaces=[^&]*${SURFACES['lh.pial']}`));
        await expect(panel.getByRole('checkbox', { name: 'lh.inflated' })).not.toBeChecked();
        // un interruttore per la coppia e uno per lato
        await panel.getByRole('checkbox', { name: 'white, both sides' }).uncheck();
        await expect(panel.getByRole('checkbox', { name: 'rh.white' })).not.toBeChecked();
        await panel.getByRole('checkbox', { name: 'lh.white' }).check();
        await expect(panel.getByRole('checkbox', { name: 'white, both sides' })).toBeChecked({ indeterminate: true });
        await panel.getByRole('checkbox', { name: 'lh.inflated' }).check();
        await expect(panel.getByText('Inflated surfaces are drawn in the 3D view only.')).toBeVisible();
        await panel.getByLabel('Opacity of pial').fill('0.5');
        await panel.getByLabel('Color of white').fill('#00ff00');
        await expect(panel.getByText('Could not show')).toHaveCount(0);
        await page.screenshot({ path: `${DIR}/s3-surfaces-${size}.png`, fullPage: true });

        // pannello nuovo con un'altra sessione dello stesso soggetto
        await openImage.click();
        await dialog.getByLabel('Session', { exact: true }).selectOption('ses-2');
        await expect(dialog.locator('legend')).toHaveText(['Raw data']);
        await dialog.locator('label.ng-picker-row', { hasText: 'ses-2_T1w' }).click();
        await dialog.getByRole('button', { name: 'Open side by side' }).click();
        await expect(readouts(page)).toHaveCount(2);
        await expect(page).toHaveURL(/panels=/);
        await expect(page.getByText(/different sessions of sub-01/)).toBeVisible();
        await expect(page.getByRole('button', { name: '3D only', exact: true })).toBeDisabled();
        await expect(page.locator('.ng-pane-title').nth(1)).toContainText('2 · sub-01 ses-2 · T1w.nii.gz');
        await openImage.click();
        await expect(dialog.getByRole('button', { name: 'Add as overlay on view 2', exact: true })).toBeVisible();
        await dialog.getByRole('button', { name: 'Cancel' }).click();
        if (size === 'desktop') {
            await page.locator('.ng-pane-title').first().click();
            await page.getByLabel('Go to coordinates').fill('3 2 1');
            await page.getByRole('button', { name: 'Go', exact: true }).click();
            for (const i of [0, 1]) await expect(readouts(page).nth(i)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
            await page.getByRole('button', { name: 'Zoom in' }).click();
        }
        await expect(page.locator('.ng-pane-state')).toHaveCount(0);
        await page.screenshot({ path: `${DIR}/s3-panels-${size}.png`, fullPage: true });
        await noScroll(page);

        // il link a due pannelli si riapre
        await page.reload();
        await expect(readouts(page)).toHaveCount(2);
        await expect(readouts(page).nth(1)).toContainText('sub-01_ses-2_T1w.nii.gz');
        await expect(panel.getByRole('checkbox', { name: 'lh.pial' })).toBeChecked();
        await page.getByRole('button', { name: 'Close view 2' }).click();
        await expect(readouts(page)).toHaveCount(1);
        await expect(page).toHaveURL(/compare\?items=/);
        expect(urls.filter((u) => /token/i.test(u))).toEqual([]);
    });
}

test('P and N move through sessions and subjects, Back returns', async ({ page }) => {
    await page.goto(`#/nifti/compare?items=${A}`);
    await expect(page.getByLabel('Subject', { exact: true })).toHaveValue('sub-01');
    await expect(readouts(page)).toContainText('sub-01_ses-1_T1w');
    await page.locator('canvas').focus();
    await page.keyboard.press('n');
    await expect(readouts(page)).toContainText('sub-01_ses-2_T1w');
    await expect(page).toHaveURL(new RegExp(T1['sub-01 ses-2']));
    // un cambio alla volta: si aspetta la fine di quello in corso
    const idle = () => expect(page.locator('.ng-subjects [role=status]')).toHaveText('');
    await idle();
    await page.getByRole('button', { name: 'Next subject or session' }).click();
    await expect(readouts(page)).toContainText('sub-02_ses-1_T1w');
    await expect(page.getByLabel('Subject', { exact: true })).toHaveValue('sub-02');
    await idle();
    await page.keyboard.press('n');
    await expect(page.getByText('Last subject')).toBeVisible();
    await page.goBack();
    await expect(readouts(page)).toContainText('sub-01_ses-2_T1w');
    await page.getByLabel('Session', { exact: true }).selectOption('ses-1');
    await expect(readouts(page)).toContainText('sub-01_ses-1_T1w');
});

test('histogram: handles, typed values and presets drive window and level', async ({ page }) => {
    await page.goto(`#/nifti/compare?items=${A}`);
    const number = (name) => page.getByRole('spinbutton', { name, exact: true });
    await expect(page.getByRole('img', { name: /Intensity histogram.*logarithmic/ })).toBeVisible();
    // contrasto iniziale robusto: lo sfondo a 0 non conta
    expect(Number(await number('Min').inputValue())).toBeGreaterThan(50);
    await number('Min').fill('20');
    await number('Min').press('Tab');
    await number('Max').fill('120');
    await number('Max').press('Tab');
    await expect(number('Window')).toHaveValue('100');
    await expect(number('Level')).toHaveValue('70');
    await expect(page).toHaveURL(/layers=gray(,|%2C)100(,|%2C)70/);
    const min = page.getByRole('slider', { name: 'Window minimum' });
    await min.focus();
    await min.press('PageUp');
    expect(Number(await number('Min').inputValue())).toBeGreaterThan(20);
    const max = page.getByRole('slider', { name: 'Window maximum' });
    const before = Number(await number('Max').inputValue());
    const box = await max.boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + 40, box.y + box.height / 2, { steps: 5 });
    await page.mouse.up();
    expect(Number(await number('Max').inputValue())).toBeGreaterThan(before);
    await page.getByRole('button', { name: 'Min–max' }).click();
    await expect(number('Min')).toHaveValue('0');
    await page.getByRole('checkbox', { name: 'Log' }).uncheck();
    await expect(page.getByRole('img', { name: /linear/ })).toBeVisible();
    // Shift+trascina sull'immagine
    const level = await number('Level').inputValue();
    const canvas = await page.locator('canvas').boundingBox();
    await page.keyboard.down('Shift');
    await page.mouse.move(canvas.x + 100, canvas.y + 100);
    await page.mouse.down();
    await page.mouse.move(canvas.x + 130, canvas.y + 160, { steps: 3 });
    await page.mouse.up();
    await page.keyboard.up('Shift');
    await expect(number('Level')).not.toHaveValue(level);
    // le lettere di orientamento restano un interruttore, con il tasto L
    const letters = page.getByRole('button', { name: 'Orientation letters' });
    await letters.click();
    await expect(letters).toHaveAttribute('aria-pressed', 'false');
    await page.keyboard.press('l');
    await expect(letters).toHaveAttribute('aria-pressed', 'true');
});

test('viewer shows the server message when an item is forbidden, and an empty state', async ({ page, girder }) => {
    girder.routes[`item/${A}`] = () => ({ status: 403, json: { message: 'Read access denied for item.' } });
    await page.goto(`#/nifti/compare?items=${A}`);
    await expect(page.getByRole('alert')).toContainText('Read access denied for item.');
    await page.goto('#/nifti/compare');
    await expect(page.getByRole('heading', { name: 'No image open' })).toBeVisible();
});

test('a three-panel link opens on the axial plane, and linking can be turned off', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?panels=${Object.values(T1).join(':|')}:`);
    await expect(readouts(page)).toHaveCount(3);
    await expect(page.getByRole('button', { name: 'Axial' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByText(/with 3 or more views open/)).toBeVisible();
    await expect(page.getByText(/is another subject/)).toBeVisible();
    const linked = page.getByRole('button', { name: 'Link cursor and zoom' });
    await linked.click();
    await expect(linked).toHaveAttribute('aria-pressed', 'false');
    await page.locator('.ng-pane-title').first().click();
    await page.getByLabel('Go to coordinates').fill('3 2 1');
    await page.getByRole('button', { name: 'Go', exact: true }).click();
    await expect(readouts(page).nth(0)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
    await expect(readouts(page).nth(1)).toContainText('mm (RAS) -0.5, -0.5, -0.5');
    await page.keyboard.press('o');
    await expect(page.getByRole('dialog', { name: 'Open image…' })).toBeVisible();
});

test('labels: list, search, hide, only, and the label under the crosshair', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?items=${A},${SEG}`);
    const panel = page.getByRole('complementary', { name: 'Sidebar' });
    const list = panel.locator('.ng-labels-list li');
    await expect(list).toHaveCount(1);
    await expect(list).toContainText('Left-Hippocampus');
    await expect(list).toHaveAttribute('aria-current', 'true');
    await expect(panel.locator('.ng-labels-current')).toContainText('Left-Hippocampus (17)');
    await list.getByRole('checkbox').uncheck();
    await expect(panel.getByText('0 of 1 shown')).toBeVisible();
    await panel.locator('.ng-labels-bulk').getByRole('button', { name: 'Show all' }).click();
    await expect(list.getByRole('checkbox')).toBeChecked();
    await panel.getByRole('button', { name: 'Solo Left-Hippocampus' }).click();
    await expect(panel.getByRole('button', { name: 'Solo Left-Hippocampus' })).toHaveAttribute('aria-pressed', 'true');
    const search = panel.getByLabel('Search labels by name or number');
    await search.fill('ventricle');
    await expect(list).toHaveCount(0);
    await search.fill('17');
    await expect(list).toHaveCount(1);
    await page.getByLabel('Go to coordinates').fill('12 0 0');
    await page.getByRole('button', { name: 'Go', exact: true }).click();
    await expect(panel.getByText('Click the image to find a label')).toBeVisible();
    const download = page.waitForEvent('download');
    await panel.getByRole('button', { name: 'Export label table (TSV)' }).click();
    expect((await download).suggestedFilename()).toBe('sub-01_ses-1_labelvolumes.tsv');
    // nulla esce dalla colonna
    expect(await panel.evaluate((el) => {
        const edge = el.getBoundingClientRect().right;
        return [...el.querySelectorAll('input, select, button')]
            .filter((c) => c.getBoundingClientRect().right > edge).length;
    })).toBe(0);
    await page.screenshot({ path: `${DIR}/s3-labels-desktop.png` });
});

test('from the dialog: a surface is switched on, an image replaces the current one', async ({ page }) => {
    await page.goto(`#/nifti/compare?items=${A}`);
    const dialog = page.getByRole('dialog', { name: 'Open image…' });
    const row = (name) => dialog.locator('label.ng-picker-row', { hasText: name });
    await page.getByRole('button', { name: 'Open image…' }).click();
    await row('lh.pial').click();
    await dialog.getByRole('button', { name: 'Show surface' }).click();
    await expect(page.getByRole('checkbox', { name: 'lh.pial' })).toBeChecked();
    // il mirino resta dov'era quando si sostituisce l'immagine
    await page.getByLabel('Go to coordinates').fill('3 2 1');
    await page.getByRole('button', { name: 'Go', exact: true }).click();
    await expect(readouts(page)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
    await page.getByRole('button', { name: 'Open image…' }).click();
    await row('aseg.nii.gz').click();
    await dialog.getByRole('button', { name: 'Replace current image' }).click();
    await expect(readouts(page)).toContainText('aseg.nii.gz');
    await expect(readouts(page)).not.toContainText('T1w');
    await expect(readouts(page)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
    await expect(page).toHaveURL(new RegExp(`items=${SEG}&`));
});

test('right-drag zooms around the pointer, the mouse wheel changes slice', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?items=${A}&view=0`);
    const readout = readouts(page);
    await expect(readout).toContainText('T1w.nii.gz: ');
    const box = await page.locator('canvas').boundingBox();
    const point = { x: box.x + box.width / 2 + 40, y: box.y + box.height / 2 + 25 };
    const mm = async () => (await readout.textContent()).match(/mm \(RAS\) ([-\d.]+), ([-\d.]+), ([-\d.]+)/)
        .slice(1).map(Number);
    await page.mouse.click(point.x, point.y);
    await expect(readout).not.toContainText('mm (RAS) -0.5, -0.5, -0.5');
    const before = await mm();
    await page.mouse.move(point.x, point.y);
    await page.mouse.down({ button: 'right' });
    for (let i = 1; i <= 8; i++) await page.mouse.move(point.x, point.y - i * 15);
    await page.mouse.up({ button: 'right' });
    await page.waitForTimeout(200);
    // lo zoom non sposta il mirino
    expect(await mm()).toEqual(before);
    // lo stesso pixel resta sullo stesso punto
    await page.mouse.click(point.x + 3, point.y);
    await page.mouse.click(point.x, point.y);
    for (const [i, value] of (await mm()).entries()) expect(Math.abs(value - before[i])).toBeLessThan(0.6);
    // ... e uno vicino al bordo ora e' molto piu' vicino in mm: si e' ingrandito
    await page.mouse.click(point.x + 100, point.y);
    const zoomed = Math.abs((await mm())[0] - before[0]);
    await page.getByRole('button', { name: 'Reset zoom' }).click();
    await page.mouse.click(point.x + 100, point.y);
    const plain = Math.abs((await mm())[0] - before[0]);
    expect(zoomed).toBeLessThan(plain * 0.75);
    const slice = (await mm())[2];
    await page.mouse.wheel(0, -120);
    await expect.poll(async () => (await mm())[2]).not.toBe(slice);
});

test('replacing an image in a linked view keeps it on the same point', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?panels=${A}:|${T1['sub-01 ses-2']}:`);
    await expect(readouts(page)).toHaveCount(2);
    await expect(page.locator('.ng-pane-state')).toHaveCount(0);
    await page.locator('.ng-pane-title').first().click();
    await page.getByLabel('Go to coordinates').fill('3 2 1');
    await page.getByRole('button', { name: 'Go', exact: true }).click();
    await expect(readouts(page).nth(1)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
    await page.locator('.ng-pane-title').nth(1).click();
    await page.getByRole('button', { name: 'Open image…' }).click();
    const dialog = page.getByRole('dialog', { name: 'Open image…' });
    await dialog.getByLabel('Session', { exact: true }).selectOption('ses-1');
    await dialog.locator('label.ng-picker-row', { hasText: 'ses-1_T1w' }).click();
    await dialog.getByRole('button', { name: 'Replace current image' }).click();
    await expect(readouts(page).nth(1)).toContainText('sub-01_ses-1_T1w');
    await expect(readouts(page).nth(1)).toContainText('mm (RAS) 3.0, 2.0, 1.0');
});

test('the sidebar is resizable and keeps its width', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?items=${A}`);
    await expect(readouts(page)).toContainText('T1w');
    const split = page.getByRole('separator', { name: 'Resize sidebar' });
    const width = async () => Math.round((await page.getByRole('complementary', { name: 'Sidebar' }).boundingBox()).width);
    expect(await width()).toBe(360);
    await split.press('ArrowLeft');
    expect(await width()).toBe(376);
    const box = await split.boundingBox();
    await page.mouse.move(box.x + 4, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x - 96, box.y + box.height / 2, { steps: 4 });
    await page.mouse.up();
    const wide = await width();
    expect(wide).toBeGreaterThan(460);
    await page.reload();
    await expect(readouts(page)).toContainText('T1w');
    expect(await width()).toBe(wide);
    await noScroll(page);
});

test('surface overlays: annot and thickness of the same reconstruction, with range', async ({ page }) => {
    await page.setViewportSize(SIZES.desktop);
    await page.goto(`#/nifti/compare?items=${A}&view=4`);
    const panel = page.getByRole('complementary', { name: 'Sidebar' });
    await panel.getByRole('checkbox', { name: 'lh.pial' }).check();
    const overlay = panel.getByLabel('Overlay');
    await expect(overlay.locator('option')).toHaveText(['None (surface color)', 'aparc.annot', 'thickness']);
    const shot = () => page.locator('canvas').screenshot();
    await page.waitForTimeout(500);
    const plain = await shot();
    await overlay.selectOption('aparc.annot');
    await expect.poll(async () => (await shot()).equals(plain)).toBe(false);
    const annotated = await shot();
    await overlay.selectOption('thickness');
    await expect(panel.getByRole('spinbutton', { name: 'Min' }).first()).toHaveValue('1');
    await expect.poll(async () => (await shot()).equals(annotated)).toBe(false);
    await panel.getByRole('spinbutton', { name: 'Max' }).first().fill('5');
    await panel.getByRole('spinbutton', { name: 'Max' }).first().press('Tab');
    await expect(panel.getByText('Could not show')).toHaveCount(0);
    await page.screenshot({ path: `${DIR}/s3-overlay.png` });
});

test('surface overlay with another vertex count is refused', async ({ page, girder }) => {
    const bad = [...items.values()].find((i) => i.doc.name === 'lh.thickness').doc._id;
    girder.routes[`file/f${bad}/download`] = () => ({ contentType: 'application/octet-stream', body: curv([1, 2]) });
    await page.goto(`#/nifti/compare?items=${A}`);
    const panel = page.getByRole('complementary', { name: 'Sidebar' });
    await panel.getByRole('checkbox', { name: 'lh.pial' }).check();
    await panel.getByLabel('Overlay').selectOption('thickness');
    await expect(panel.getByText('Could not show lh.thickness (vertex count differs from the surface).')).toBeVisible();
});

test('Viewer menu: pick an image from Girder, then a label table for its segmentation', async ({ page, girder }) => {
    girder.routes.collection = [{ _id: COLLECTION, name: 'Synthetic study' }];
    await page.goto('#/datasets');
    await page.getByRole('link', { name: 'Viewer' }).click();
    await page.getByRole('button', { name: 'Choose an image…' }).click();
    const picker = page.getByRole('dialog', { name: 'Choose an image…' });
    for (const name of ['Synthetic study', 'Synthetic BIDS', 'derivatives', 'synthseg', 'sub-01', 'ses-1']) {
        await picker.getByRole('button', { name, exact: true }).click();
    }
    await picker.getByRole('button', { name: 'sub-01_ses-1_aseg.nii.gz' }).click();
    await expect(page).toHaveURL(new RegExp(`items=${SEG}`));
    await expect(readouts(page)).toContainText('aseg.nii.gz');
    const panel = page.getByRole('complementary', { name: 'Sidebar' });
    await panel.getByRole('button', { name: 'Choose label table…' }).click();
    const lut = page.getByRole('dialog', { name: 'Choose a label table' });
    // parte dalla cartella dell'immagine
    for (const name of ['derivatives', 'luts', 'sub-01', 'ses-1']) {
        await lut.getByRole('button', { name, exact: true }).click();
    }
    await lut.getByRole('button', { name: 'custom_lut.tsv' }).click();
    await expect(panel.getByText('Labels from custom LUT file')).toBeVisible();
    await expect(readouts(page)).toContainText('17 My region');
    const chosen = [...items.values()].find((i) => i.doc.name === 'custom_lut.tsv').doc._id;
    await expect(page).toHaveURL(new RegExp(chosen));
});

test('item page: BIDS name, header, allowed sidecar fields only, links', async ({ page, girder }) => {
    const json = 'e'.repeat(24);
    const sidecar = { EchoTime: 0.003, InstitutionName: 'Nowhere hospital' };
    const doc = items.get(A).doc;
    girder.routes.item = () => ({ json: [doc,
        { _id: json, name: doc.name.replace('.nii.gz', '.json'), folderId: doc.folderId }] });
    girder.routes[`item/${json}/files`] = [{ _id: 'j1', name: 'sub-01_ses-1_T1w.json', size: 80 }];
    girder.routes['file/j1/download'] = sidecar;
    girder.routes[`item/${A}`] = { ...doc, size: 1000, nifti: { meta: { dimensions: [N, N, N] } } };
    await page.goto(`#/item/${A}`);
    await expect(page.getByRole('heading', { name: doc.name })).toBeVisible();
    const meta = page.getByRole('region', { name: 'Image metadata' });
    await expect(meta).toContainText('32 × 32 × 32');
    await expect(meta).toContainText('EchoTime');
    await expect(meta).not.toContainText('Nowhere');
    await expect(page.getByRole('link', { name: 'Session sub-01 ses-1' })).toHaveAttribute('href', /\?unit=/);
    await expect(page.getByRole('link', { name: 'Dataset Synthetic BIDS' })).toHaveAttribute('href', `#/folder/${DS}`);
    await page.screenshot({ path: `${DIR}/s3-item.png` });
    await page.getByRole('link', { name: 'Open in viewer' }).click();
    await expect(readouts(page)).toContainText('T1w.nii.gz');
});

test('image review: layers of the case, outcomes, reasons, flicker and next case', async ({ page, girder }) => {
    const saved = [];
    const layers = [{ itemId: SEG, name: 'aseg.nii.gz', role: 'labels' },
        { itemId: A, name: 'T1w.nii.gz', role: 'base' }];
    const found = { revision: 'r1', setStatus: 'open', layers, myOutcome: null, sub: 'sub-01', ses: 'ses-1' };
    girder.routes['bids_hive/qc/s1/cases'] = [{ id: 'c1', order: 1 }, { id: 'c2', order: 2 }];
    girder.routes['bids_hive/qc/s1/case/c1'] = found;
    girder.routes['bids_hive/qc/s1/case/c2'] = found;
    girder.routes['bids_hive/qc/s1/case/c1/outcome'] = (request) => {
        saved.push(request.postDataJSON());
        return { json: { ...saved.at(-1), stale: false } };
    };
    await page.setViewportSize(SIZES.desktop);
    await page.goto('#/nifti/review?set=s1');
    const panel = page.getByRole('region', { name: 'Review' });
    await expect(panel.getByRole('heading', { name: 'Case 1 of 2' })).toBeVisible();
    await expect(panel).toContainText('Labels aseg.nii.gz · loaded');
    await expect(page.getByRole('button', { name: 'Open image…' })).toHaveCount(0);
    await page.keyboard.press('2');
    await expect(panel.getByRole('alert')).toContainText('A fail needs at least one reason.');
    await panel.getByRole('checkbox', { name: 'Motion' }).check();
    // con una bozza non salvata non si cambia caso
    await page.locator('canvas').focus();
    await page.keyboard.press(' ');
    await expect(panel.getByRole('alert')).toContainText('not saved');
    await page.locator('canvas').focus();
    await page.keyboard.press('2');
    await expect(panel.getByText('Saved: Fail')).toBeVisible();
    expect(saved[0]).toMatchObject({ outcome: 'fail', revision: 'r1' });
    await page.keyboard.press('f');
    await expect(panel.getByRole('button', { name: 'Flicker overlays (F)' })).toHaveAttribute('aria-pressed', 'true');
    await page.screenshot({ path: `${DIR}/s3-review.png` });
    await page.keyboard.press(' ');
    await expect(panel.getByRole('heading', { name: 'Case 2 of 2' })).toBeVisible();
    await expect(panel.getByText('No outcome yet.')).toBeVisible();
    await expect(readouts(page)).toContainText('aseg.nii.gz');
    await page.keyboard.press('z');
    await expect(panel.getByRole('heading', { name: 'Case 1 of 2' })).toBeVisible();
});

test('a failed overlay removes the one that was drawn before', async ({ page, girder }) => {
    await page.setViewportSize(SIZES.desktop);
    const bad = [...items.values()].find((i) => i.doc.name === 'lh.thickness').doc._id;
    girder.routes[`file/f${bad}/download`] = () => ({ contentType: 'application/octet-stream', body: curv([1, 2]) });
    await page.goto(`#/nifti/compare?items=${A}&view=4`);
    const panel = page.getByRole('complementary', { name: 'Sidebar' });
    await panel.getByRole('checkbox', { name: 'lh.pial' }).check();
    const shot = () => page.locator('canvas').screenshot();
    await page.waitForTimeout(500);
    const plain = await shot();
    await panel.getByLabel('Overlay').selectOption('aparc.annot');
    await expect.poll(async () => (await shot()).equals(plain)).toBe(false);
    await panel.getByLabel('Overlay').selectOption('thickness');
    await expect(panel.getByText('Could not show lh.thickness')).toBeVisible();
    await expect.poll(async () => (await shot()).equals(plain)).toBe(true);
});

test('image review: a changed case (409) keeps the note, surfaces are announced, a closed set is locked',
    async ({ page, girder }) => {
        const layers = [{ itemId: A, name: 'T1w.nii.gz', role: 'base' },
            { itemId: SURFACES['lh.pial'], name: 'lh.pial', role: 'surface' }];
        const found = { revision: 'r1', setStatus: 'open', layers, myOutcome: null };
        girder.routes['bids_hive/qc/s1/cases'] = [{ id: 'c1', order: 1 }];
        girder.routes['bids_hive/qc/s1/case/c1'] = found;
        girder.routes['bids_hive/qc/s1/case/c1/outcome'] = () => ({ status: 409,
            json: { message: 'The files of this case changed.' } });
        await page.goto('#/nifti/review?set=s1&case=c1');
        const panel = page.getByRole('region', { name: 'Review' });
        await expect(panel.getByText('Surfaces are not shown in review yet.')).toBeVisible();
        await expect(panel.getByRole('button', { name: '1 Pass' })).toBeEnabled();
        await panel.getByLabel('Note for this case').fill('synthetic note');
        await panel.getByRole('button', { name: '1 Pass' }).click();
        await expect(panel.getByRole('alert')).toContainText('The files of this case changed.');
        found.setStatus = 'closed';
        await panel.getByRole('button', { name: 'Reload case (keeps your note)' }).click();
        await expect(panel.getByText('This review set is closed.')).toBeVisible();
        await expect(panel.getByRole('button', { name: '1 Pass' })).toBeDisabled();
        await expect(panel.getByLabel('Note for this case')).toHaveValue('synthetic note');
    });
