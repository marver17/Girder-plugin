/**
 * Un solo disegno per fotogramma mentre si trascina (#77): NiiVue 0.65 chiama drawScene circa 4 volte per ogni
 * mousemove, ognuna sincrona (gl.finish), e la rotazione del 3D scatta. Fuori dal trascinamento resta immediato:
 * chi legge screenSlices subito dopo drawScene (allineamento dei pannelli) lo trova aggiornato.
 * Ritorna la funzione che annulla il fotogramma in attesa (da chiamare quando il pannello si chiude).
 */
export function coalesceDraws(nv, raf = requestAnimationFrame, caf = cancelAnimationFrame) {
    const draw = nv.drawScene.bind(nv);
    let frame = 0;
    nv.drawScene = () => {
        // pan col destro: NiiVue lo applica dentro il disegno, e gli altri pannelli lo leggono subito dopo
        if (!nv.uiData?.mousedown || nv.uiData.mouseButtonRightDown) {
            return draw();
        }
        frame = frame || raf(() => {
            frame = 0;
            draw();
        });
        return undefined;
    };
    return () => {
        caf(frame);
        frame = 0;
    };
}
