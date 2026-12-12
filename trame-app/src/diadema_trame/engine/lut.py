"""Parser della FreeSurferColorLUT (nessuna dipendenza da Slicer o trame).

trame-slicer 2.1.1 NON include la color table FreeSurfer (le sue ColorFiles hanno solo le
tabelle generiche di Slicer): la LUT va fornita dall'esterno (FREESURFER_HOME della
freesurfer-worker, oppure un file montato nel container).
"""
from pathlib import Path


def parse_freesurfer_lut(path: str | Path) -> dict[int, tuple[str, tuple[int, int, int]]]:
    """Ritorna {indice: (nome, (r, g, b))} con r, g, b in 0-255. La colonna alpha e' ignorata:
    nella LUT FreeSurfer vale 0 per quasi tutte le righe e non significa "trasparente"."""
    lut = {}
    for riga in Path(path).read_text().splitlines():
        riga = riga.strip()
        if not riga or riga.startswith("#"):
            continue
        campi = riga.split()
        if len(campi) < 5:
            continue
        lut[int(campi[0])] = (campi[1], (int(campi[2]), int(campi[3]), int(campi[4])))
    return lut
