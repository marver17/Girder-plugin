import $ from 'jquery';
import Backbone from 'backbone';
import { getCurrentUser } from '@girder/core/auth';
import { AccessType } from '@girder/core/constants';
import events from '@girder/core/events';
import { restRequest } from '@girder/core/rest';
import { wrap } from '@girder/core/utilities/PluginUtils';

import ItemView from '@girder/core/views/body/ItemView';
import SearchFieldWidget from '@girder/core/views/widgets/SearchFieldWidget';
import GlobalNavView from '@girder/core/views/layout/GlobalNavView';

import router from '@girder/core/router';

import NiftiView from './views/NiftiView';
import LayerView from './views/LayerView';
import ReviewView from './views/ReviewView';
import { VOLUME_RE, compareRoute, isCompareFragment, parseCompareItems, parseViewState } from './utils/layers';
import { panelsFromParams } from './utils/panels';
import { parseReviewParams } from './utils/review';
import ParseNiftiItemTemplate from './templates/parseNiftiItem.pug';

wrap(ItemView, 'render', function (render) {
    // Clean up existing NIfTI viewer before re-rendering
    if (this._niftiViewer) {
        this._niftiViewer.destroy();
        this._niftiViewer = null;
    }
    
    this.once('g:rendered', () => {
        // Add a button to force NIfTI extraction
        if (this.model.get('_accessLevel') >= AccessType.WRITE) {
            this.$('.g-item-actions-menu').prepend(ParseNiftiItemTemplate({
                item: this.model,
                currentUser: getCurrentUser()
            }));
        }

        // If the item has NIfTI data, render the viewer
        if (this.model.has('nifti')) {
            this._niftiViewer = new NiftiView({
                parentView: this,
                item: this.model
            });
            
            this._niftiViewer
                .render()
                .$el.insertAfter(this.$('.g-item-info'));
        } else if (VOLUME_RE.test(this.model.get('name'))) {
            // volumi senza metadati NIfTI (es. .mgz di FreeSurfer): solo il viewer a strati
            $('<a class="btn btn-sm btn-primary g-nifti-open-layers">')
                .attr('href', `#${compareRoute([this.model.id])}`)
                .text('Open in viewer')
                .insertAfter(this.$('.g-item-info'));
        }
    });
    return render.call(this);
});

// voce di menu: il viewer senza immagini chiede di sceglierne una (vedi LayerView._chooseImage)
wrap(GlobalNavView, 'render', function (render) {
    render.call(this);
    if (getCurrentUser()) {
        this.$('.g-global-nav').append(`<li class="g-global-nav-li g-nifti-nav-viewer">
            <a class="g-nav-link" g-target="nifti/compare" g-name="Viewer" href="#nifti/compare">
            <i class="icon-eye"></i><span>Viewer</span></a></li>`);
        // il core evidenzia la voce con il fragment del momento, ma la voce arriva dopo: si evidenzia qui
        if (isCompareFragment(Backbone.history.fragment)) {
            this.$('.g-nifti-nav-viewer').addClass('g-active');
        }
    }
    return this;
});

// `#nifti/compare?items=id1,id2`: nell'URL solo id di item, i permessi li applica il server
router.route('nifti/compare', 'niftiCompare', (params) => {
    // un solo viewer: `panels=` (piu' pannelli) comanda su `items=`/`layers=` (un pannello), come nei link di prima
    events.trigger('g:navigateTo', LayerView, {
        itemIds: parseCompareItems(params.items),
        viewState: parseViewState(params),
        panels: params.panels === undefined ? null : panelsFromParams(params),
    });
});

// `#nifti/review?set=&case=`: revisione QC di un caso; i dati li dà la sorgente registrata (vedi registerReviewSource)
router.route('nifti/review', 'niftiReview', (params) => {
    events.trigger('g:navigateTo', ReviewView, parseReviewParams(params));
});

ItemView.prototype.events['click .g-nifti-parse-item'] = function () {
    restRequest({
        method: 'POST',
        url: `item/${this.model.id}/parseNifti`,
        error: null
    })
        .done(() => {
            // Show success message
            events.trigger('g:alert', {
                icon: 'ok',
                text: 'NIfTI item parsed successfully.',
                type: 'success',
                timeout: 4000
            });
            
            // Reload the item to show the viewer
            this.model.fetch().done(() => {
                this.render();
            });
        })
        .fail((resp) => {
            // Show error message
            events.trigger('g:alert', {
                icon: 'cancel',
                text: resp.responseJSON.message || 'Failed to parse NIfTI item.',
                type: 'danger',
                timeout: 5000
            });
        });
};

SearchFieldWidget.addMode(
    'nifti',
    ['item'],
    'NIfTI metadata search',
    `You are searching for text in NIfTI metadata. Only Girder items which have been preprocessed to
        extract NIfTI metadata will be searched. The search performs case-insensitive substring matching across:
        - NIfTI header fields (orientation, datatype, dimensions, pixel spacing, units, etc.)
        - BIDS JSON metadata (ProtocolName, Manufacturer, SeriesDescription, etc.)
        - File names

        Example searches: "T1", "MPRAGE", "Siemens", "RAS", "256", "3.0"`
);

/**
 * Global Widget Registry for NIfTI Viewer Extensions
 * 
 * Allows plugins to register custom widgets that will be displayed
 * in the NIfTI viewer metadata panel.
 */
class NiftiWidgetRegistry {
    constructor() {
        this.widgets = new Map();
        this.reviewSource = null;
    }

    /**
     * Sorgente della revisione QC, tutte Promise: `cases(setId)` -> [{id, order, myOutcome, sub?, ses?}];
     * `case(setId, caseId)` -> {id, order, sub, ses, unit, revision, setStatus ('open'|'closed'), layers: [{role, itemId,
     * name, contour, opacity, optional}], reasons?: [{id, label}], outcomes?, myOutcome}; `save(setId, caseId, body)` con
     * body {outcome, reasons, note, revision} -> myOutcome. La registra bids_hive; il viewer non fa REST verso bids_hive.
     * Un errore si rifiuta con {status, message}: 409 = i file del caso sono cambiati (revision), 400 = insieme chiuso;
     * la vista mostra il message del server.
     */
    registerReviewSource(source) {
        if (!source || !['cases', 'case', 'save'].every((key) => typeof source[key] === 'function')) {
            throw new Error('Review source must have cases, case and save functions');
        }
        this.reviewSource = source;
        console.log('[NIfTI Viewer] Registered review source');
    }

    /** La sorgente della revisione, o null se nessun plugin l'ha registrata. */
    getReviewSource() {
        return this.reviewSource;
    }
    
    /**
     * Register a widget component
     * 
     * @param {Object} config - Widget configuration
     * @param {string} config.id - Unique widget identifier
     * @param {string} config.title - Display title
     * @param {Function} config.component - View class that renders the widget
     * @param {number} [config.priority=50] - Display order (lower = first)
     * @param {Function} [config.shouldRender] - Function(item) returning boolean
     * @param {Function} [config.fetchData] - Function(item) returning Promise<data>
     */
    register(config) {
        if (!config.id || !config.component) {
            throw new Error('Widget must have id and component');
        }
        
        this.widgets.set(config.id, {
            id: config.id,
            title: config.title || config.id,
            component: config.component,
            priority: config.priority !== undefined ? config.priority : 50,
            shouldRender: config.shouldRender || (() => true),
            fetchData: config.fetchData || null
        });
        
        console.log(`[NIfTI Viewer] Registered widget: ${config.id}`);
    }
    
    /**
     * Get all widgets that should render for given context
     * 
     * @param {Object} context - Girder Item model
     * @returns {Array} Sorted array of widget configs
     */
    getWidgets(context) {
        return Array.from(this.widgets.values())
            .filter(w => w.shouldRender(context))
            .sort((a, b) => a.priority - b.priority);
    }
    
    /**
     * Unregister a widget
     * 
     * @param {string} widgetId - Widget ID to remove
     */
    unregister(widgetId) {
        this.widgets.delete(widgetId);
    }
    
    /**
     * Get count of registered widgets
     */
    count() {
        return this.widgets.size;
    }
}

// Create global registry instance
const widgetRegistry = new NiftiWidgetRegistry();

// Expose globally for other plugins
window.GirderPlugins = window.GirderPlugins || {};
window.GirderPlugins.NiftiWidgetRegistry = widgetRegistry;

// Trigger event to allow plugins to register their widgets
// Plugins should listen: events.on('nifti_viewer:widgets:register', ({ registry }) => {...})
events.trigger('nifti_viewer:widgets:register', { registry: widgetRegistry });

// Mark registry as ready so plugins that load after this can register immediately
// without relying on the event (which has already fired)
window.GirderPlugins._niftiWidgetRegistryReady = true;

console.log('[NIfTI Viewer] Widget registry initialized');

export { widgetRegistry };
