/** Numero di slice per orientamento, letto da dimsRAS (le dims grezze dipendono dall'acquisizione). */
export function computeMaxSlices(vol) {
    return {
        axial: vol.dimsRAS[3] || 1,
        coronal: vol.dimsRAS[2] || 1,
        sagittal: vol.dimsRAS[1] || 1,
    };
}
