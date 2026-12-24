/**
 * Elenco dei tool condiviso da pannello di sessione e pannello batch. Le definizioni statiche
 * (mriqc.js, ...) restano il ripiego; `loadToolManifests()` le sostituisce sul posto con quelle
 * generate dai manifest approvati dall'admin (F1.h). Senza manifest solo MRIQC e' lanciabile: gli
 * altri hanno `unavailable` (nel pannello compaiono solo se la sessione ha gia' un loro stato).
 */

import { restRequest } from '@girder/core/rest';

import { staticTool, toolFromManifest } from '../manifest';
import MriqcTool from './mriqc';
import FreesurferTool from './freesurfer';
import LstaiTool from './lstai';

const STATIC = [MriqcTool, FreesurferTool, LstaiTool];
export const TOOLS = STATIC.map((tool) => staticTool(tool));

let _loading = null;

/** Una sola richiesta per pagina; errore o nessun manifest => restano le definizioni statiche. */
export function loadToolManifests() {
    if (!_loading) {
        _loading = restRequest({ url: 'bids_hive/tools', error: null })
            .then((manifests) => {
                STATIC.forEach((tool, i) => {
                    TOOLS[i] = staticTool(tool, (manifests || {})[tool.id]);
                });
                // tool di sessione descritti solo dal manifest: in coda a quelli storici
                Object.values(manifests || {})
                    .filter((m) => m.level === 'session' && !STATIC.some((t) => t.id === m.tool))
                    .forEach((m) => TOOLS.push(toolFromManifest(m, { icon: 'icon-cog' })));
                return manifests || {};
            }, () => {
                _loading = null;  // si riprova al prossimo montaggio
                return {};
            });
    }
    return _loading;
}
