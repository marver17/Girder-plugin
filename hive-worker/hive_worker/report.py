"""Report HTML autosufficienti: le figure locali (`src`/`data` relativi) incorporate come data URI.

I report dei tool (es. MRIQC) richiamano le figure in file separati (`./sub-x/figures/*.svg`); caricato
da solo tra i derivati, il report scaricato da Girder resterebbe senza immagini. Si incorporano solo
file dentro la cartella di output (niente `..`, niente percorsi assoluti) con un tipo d'immagine noto.
"""

import base64
import logging
import os
import re
from pathlib import Path

log = logging.getLogger("hive_worker")

# sotto il limite dei derivati di Girder (100 MiB, rest._MAX_DERIVATIVE_BYTES), con margine
MAX_REPORT_BYTES = 90 * 1024 * 1024
_MIME = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif"}
# solo src/data: un href a un data URI e' bloccato dai browser e raddoppierebbe il peso del report
_REF = re.compile(r'\b(src|data)="(\./[^"#?]+|[A-Za-z0-9_][^":#?]*)"')


_LINK = re.compile(r'\b(?:src|data|href)="([^":#?]+)"')


def linked_images(html_paths, root):
    """Figure richiamate dai report con percorsi relativi (`src`, `data`, `href`) che esistono sotto `root`.
    Da leggere prima di `inline_assets`."""
    root, out = Path(root).resolve(), {}
    for html in map(Path, html_paths):
        if html.suffix.lower() != ".html":
            continue
        for ref in _LINK.findall(html.read_text(encoding="utf-8", errors="replace")):
            target = (html.parent / ref).resolve()
            if target.suffix.lower() in _MIME and target.is_relative_to(root) and target.is_file():
                out[target] = None
    return list(out)


def inline_assets(html_path, root):
    """Riscrive `html_path` sul posto; ritorna il numero di figure incorporate (le mancanti restano link)."""
    html_path, root = Path(html_path), Path(root).resolve()
    text = html_path.read_text(encoding="utf-8", errors="replace")
    cache, count = {}, 0

    def repl(m):
        nonlocal count
        ref = m.group(2)
        target = (html_path.parent / ref).resolve()
        mime = _MIME.get(target.suffix.lower())
        if not mime or not target.is_relative_to(root) or not target.is_file():
            return m.group(0)
        if target not in cache:
            cache[target] = f"data:{mime};base64,{base64.b64encode(target.read_bytes()).decode()}"
        count += 1
        return f'{m.group(1)}="{cache[target]}"'

    data = _REF.sub(repl, text).encode("utf-8")
    if len(data) > MAX_REPORT_BYTES:  # oltre il limite di upload il job fallirebbe dopo tutto il calcolo
        log.warning("report too large with embedded figures (%d figures): kept without figures", count)
        return 0
    tmp = html_path.with_name(html_path.name + ".tmp")  # niente report troncato se la scrittura si interrompe
    tmp.write_bytes(data)
    os.replace(tmp, html_path)
    return count


def inline_html_reports(paths, root):
    """`inline_assets` su ogni .html della lista; un errore lascia il report com'era (solo nel log)."""
    for p in paths:
        if str(p).lower().endswith(".html"):
            try:
                inline_assets(p, root)
            except (OSError, ValueError) as e:
                log.warning("report figures not embedded: %s", type(e).__name__)
