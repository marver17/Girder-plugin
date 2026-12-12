/** Markup puro (nessun import girder): testabile con `node --test`. */

/** Escape minimale per i valori interpolati in testo e attributi HTML. */
export function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

/** Alert di errore con titolo e messaggio resi come testo. */
export function errorAlertHtml(title, message) {
    return `
                    <div class="alert alert-danger">
                        <i class="icon-cancel"></i>
                        <strong>${esc(title)}</strong>
                        <p>${esc(message)}</p>
                    </div>
                `;
}
