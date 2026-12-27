/** Formati comuni a elenchi e schede. */
export function size(bytes) {
    if (bytes === undefined || bytes === null) return '';
    const units = ['B', 'kB', 'MB', 'GB', 'TB'];
    const i = bytes ? Math.min(Math.floor(Math.log10(bytes) / 3), units.length - 1) : 0;
    return `${(bytes / 1000 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
}

export const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { dateStyle: 'medium' }) : '');

export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
