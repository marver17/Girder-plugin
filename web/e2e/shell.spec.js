/** Guscio "console": barra laterale, login con etichette, elenco sullo schermo piccolo. */
import process from 'node:process';

import { COLLECTIONS, expect, signedIn, test } from './girder.js';

const DIR = process.env.SHOTS || 'node_modules/.e2e-shots';
const shot = (page, name) => page.screenshot({ path: `${DIR}/b-final-${name}.png`, animations: 'disabled' });
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
const LONG = `Synthetic ${'very long description '.repeat(12)}`;

test('sidebar: admin group, expanded state remembered', async ({ page, girder }) => {
    girder.routes['user/me'] = { _id: 'u1', login: 'ada', admin: true };
    await signedIn(page);
    await page.goto('');
    const nav = page.getByRole('navigation', { name: 'Sections' });
    await expect(nav.getByRole('link')).toHaveCount(14);
    await expect(nav.getByText('Admin')).toBeVisible();
    await expect(nav.getByRole('link', { name: 'Datasets' })).toHaveCSS('font-size', '13px');
    await nav.getByRole('button', { name: 'Expand' }).click();
    await expect(nav.getByRole('button', { name: 'Collapse' })).toHaveAttribute('aria-expanded', 'true');
    await page.reload();
    await expect(nav.getByRole('button', { name: 'Collapse' })).toBeVisible();
    await page.waitForLoadState('networkidle');
    await shot(page, 'sidebar-wide');
});

test('a regular user has no admin group', async ({ page, girder }) => {
    await signedIn(page);
    await page.goto('');
    const nav = page.getByRole('navigation', { name: 'Sections' });
    await expect(nav.getByRole('link')).toHaveCount(8);
    await expect(nav.getByText('Admin')).toHaveCount(0);
});

for (const [size, viewport] of Object.entries({ desktop: { width: 1280, height: 800 }, 390: { width: 390, height: 844 } })) {
    test(`pages at ${size}: login, collections, customize, coming soon`, async ({ page, girder }) => {
        await page.setViewportSize(viewport);
        await page.goto('');
        for (const label of ['Login or email', 'Password']) {
            await expect(page.locator('label', { hasText: label })).toBeVisible();
        }
        await page.waitForLoadState('networkidle');
        await shot(page, `login-${size}`);

        girder.routes['user/me'] = { _id: 'u1', login: 'ada', admin: true };
        girder.routes.collection = [{ ...COLLECTIONS[0], description: LONG }, COLLECTIONS[1]];
        girder.routes['system/setting'] = { 'core.brand_name': 'Girder' };
        await signedIn(page);
        await page.goto('#/collections');
        await page.reload();
        const first = page.getByRole('row').nth(1);
        await expect(first).toBeVisible();
        if (size === 'desktop') {
            await expect(first.locator('.ng-cut')).toHaveAttribute('title', LONG);
            for (const row of [first, page.getByRole('row').nth(2)]) {
                expect((await row.boundingBox()).height).toBeLessThanOrEqual(41);
            }
        } else {
            await expect(first.locator('.ng-meta')).toHaveText(/Private\s*1\.2 GB\s*20 Dec 2026/);
        }
        expect(await overflow(page)).toBeLessThanOrEqual(0);
        await shot(page, `collections-${size}`);

        await page.goto('#/admin/customize');
        await expect(page.getByLabel('Brand name')).toBeVisible();
        await page.waitForLoadState('networkidle');
        await expect.poll(() => overflow(page)).toBeLessThanOrEqual(0);
        await shot(page, `customize-${size}`);

        await page.goto('#/bids_hive/qc');
        await expect(page.getByText('Coming soon.')).toBeVisible();
        await shot(page, `coming-soon-${size}`);
    });
}

test('a chunk that no longer exists asks to reload instead of doing nothing', async ({ page, girder }) => {
    await signedIn(page);
    await page.route('**/assets/DatasetView-*.js', (route) => route.fulfill({ status: 404, body: '' }));
    await page.goto('');
    await expect(page.getByRole('heading', { name: 'Datasets' })).toBeVisible();
    await page.evaluate(() => { window.location.hash = '#/folder/x'; });
    await expect(page.getByText('A new version is available.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Reload' })).toBeVisible();
    girder.consoleErrors.length = 0;
});
