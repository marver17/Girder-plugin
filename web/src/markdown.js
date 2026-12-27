/**
 * Markdown scritto dall'amministratore: il server non lo ripulisce, quindi arriva al DOM solo da qui.
 * Lista chiusa di tag e attributi: niente script, style, iframe, form, immagini, attributi `on*`, id o class.
 */
import DOMPurify from 'dompurify';
import { marked } from 'marked';

const CONFIG = {
    ALLOWED_TAGS: ['p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'strong', 'em', 'del', 'code', 'pre',
        'blockquote', 'ul', 'ol', 'li', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td'],
    ALLOWED_ATTR: ['href', 'title', 'start'],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
};

// DOMPurify lascerebbe anche http e percorsi relativi: restano solo https e mailto
DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    if (node.nodeName !== 'A' || !node.hasAttribute('href')) return;
    const href = node.getAttribute('href');
    if (!/^(https:\/\/|mailto:)/i.test(href)) {
        node.removeAttribute('href');
    } else if (/^https:/i.test(href)) {
        node.setAttribute('target', '_blank');
        node.setAttribute('rel', 'noopener noreferrer');
    }
});

export const renderMarkdown = (text) => DOMPurify.sanitize(marked.parse(String(text ?? ''), { async: false }), CONFIG);
