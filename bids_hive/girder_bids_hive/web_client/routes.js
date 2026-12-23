/**
 * routes.js – Registra la route di configurazione BIDS Hive
 *
 * Aggiunge il link "Configure" nella pagina dei plugin di Girder
 * (Amministrazione → Plugin → BIDS Hive → Configure)
 */

import events from '@girder/core/events';
import router from '@girder/core/router';
import { exposePluginConfig } from '@girder/core/utilities/PluginUtils';

import ConfigView from './views/ConfigView';

exposePluginConfig('bids_hive', 'plugins/bids_hive/config');

router.route('plugins/bids_hive/config', 'diademaConfig', function () {
    events.trigger('g:navigateTo', ConfigView);
});
