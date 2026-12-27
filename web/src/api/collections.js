import { restRequest } from './rest.js';

export const PAGE_SIZE = 50;

/** Una pagina di collezioni; `more` dice se conviene chiedere la successiva. */
export async function fetchCollections(offset = 0) {
    const items = await restRequest({
        url: 'collection',
        // uno in piu' del necessario: dice se c'e' un'altra pagina
        data: { limit: PAGE_SIZE + 1, offset, sort: 'name', sortdir: 1 },
        error: null,
    });
    return { items: items.slice(0, PAGE_SIZE), more: items.length > PAGE_SIZE };
}
