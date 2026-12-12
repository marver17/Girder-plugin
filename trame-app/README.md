# trame-app (spike T0)

Viewer trame-slicer per i derivati DIADEMA. Spike: file locali, nessun Girder (`src/diadema_trame/data/` e' vuoto).

## Prototipi, non per produzione

Tutto il contenuto di questa cartella è un prototipo degli spike T0 e TS (vedi `docs/piano-alfa.md`, traccia T):
- il viewer T0 legge file locali senza autenticazione;
- `spikes/ts/` gira solo contro lo stack dev locale: `setup_data.py` crea utenti e una collection,
  `cors.py` cambia le impostazioni CORS globali di Girder e va sempre seguito da `cors.py restore`,
  `a/app_b.py` espone un trigger di debug (`dbg_revoke`);
- le credenziali si leggono solo da variabili d'ambiente (`GIRDER_ADMIN_*`, `TS_*`) o dal `users.env`
  generato fuori dal repo; dati solo sintetici.

```bash
docker build -t diadema-trame:spike -f docker/Dockerfile .          # contesto = trame-app/
# dati sintetici (fuori dal repo)
docker run --rm --entrypoint python3 -v $PWD/scripts:/app/scripts:ro -v /percorso/dati:/data \
  --user $(id -u):$(id -g) diadema-trame:spike /app/scripts/make_synthetic.py /data
# FreeSurferColorLUT.txt va messa in /percorso/dati (non e' in trame-slicer ne' nel repo)
# CPU (OSMesa)
docker run --rm -p 8080:8080 --init -e VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow \
  -v /percorso/dati:/data:ro diadema-trame:spike --data-dir /data --lut /data/FreeSurferColorLUT.txt --server
# GPU (EGL): --runtime=nvidia -e VTK_DEFAULT_OPENGL_WINDOW=vtkEGLRenderWindow (serve nvidia-container-toolkit)
```

Misure: `scripts/headless_bench.py` (nel container) e `scripts/browser_bench.py` (Playwright).
