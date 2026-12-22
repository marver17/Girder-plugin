"""
Configurazione DIADEMA Pipeline.

Le impostazioni sono accessibili dall'Admin UI di Girder:
  Impostazioni → (sezione DIADEMA Pipeline)

Ordine di priorità per le directory:
  1. Valore in Settings (questa configurazione)
  2. Variabile d'ambiente nel container (DIADEMA_MRIQC_OUTPUT_DIR, ecc.)
  3. Default hardcoded (/data/diadema/...)
"""

import logging

from girder.exceptions import ValidationException
from girder.utility import setting_utilities

logger = logging.getLogger(__name__)


class PluginSettings:
    # ── Directory di output per ogni tool ───────────────────────────────────
    # Se vuoto, viene usata la variabile d'ambiente o il default hardcoded.
    MRIQC_OUTPUT_DIR = "diadema.mriqc_output_dir"
    SUBJECTS_DIR = "diadema.subjects_dir"
    LSTAI_OUTPUT_DIR = "diadema.lstai_output_dir"

    # ── Visibilità tool nel widget ───────────────────────────────────────────
    # Dict {"mriqc": bool, "freesurfer": bool, "lstai": bool}
    WIDGET_ENABLED = "diadema.widget_enabled"

    # ── Campi da visualizzare nel widget MRIQC ────────────────────────────────
    # Lista di chiavi IQM dall'output MRIQC (es. ["snr_total", "cnr", ...])
    WIDGET_FIELDS_MRIQC = "diadema.widget_fields_mriqc"

    # ── Strutture da visualizzare nel widget FreeSurfer ───────────────────────
    # Lista di chiavi presenti in stats.subcortical o stats.global
    WIDGET_FIELDS_FREESURFER = "diadema.widget_fields_freesurfer"

    # ── Comparsa del pannello DIADEMA per livello BIDS ────────────────────────
    # Dict {"dataset"|"subject"|"session"|"item": "open"|"collapsed"|"hidden"}
    PANEL_MODES = "diadema.panel_modes"

    # ── Utenti abilitati a lanciare, annullare e resettare i tool ─────────────
    # Lista di id utente; vuota = chiunque abbia WRITE sulla sessione. Gli admin sempre.
    LAUNCH_USERS = "diadema.launch_users"


# ── Default ──────────────────────────────────────────────────────────────────

_DEFAULT_WIDGET_ENABLED = {
    "mriqc": True,
    "freesurfer": True,
    "lstai": True,  # task e widget risultati implementati
}

_DEFAULT_WIDGET_FIELDS_MRIQC = [
    "snr_total",
    "cnr",
    "fwhm_avg",
    "efc",
    "fber",
    "qi_1",
    "qi_2",
    "inu_range",
    "wm2max",
]

_DEFAULT_WIDGET_FIELDS_FREESURFER = [
    "Left-Hippocampus",
    "Right-Hippocampus",
    "Left-Amygdala",
    "Right-Amygdala",
    "Left-Thalamus-Proper",
    "Right-Thalamus-Proper",
    "BrainSegVol",
    "EstimatedTotalIntraCranialVol",
]

_PANEL_LEVELS = ("dataset", "subject", "session", "item")
_PANEL_MODE_VALUES = ("open", "collapsed", "hidden")
_DEFAULT_PANEL_MODES = {
    "dataset": "open",
    "subject": "collapsed",
    "session": "collapsed",
    "item": "hidden",  # dall'item non si lancia: i risultati sono nel widget del viewer NIfTI
}


@setting_utilities.default(PluginSettings.MRIQC_OUTPUT_DIR)
def _default_mriqc_output_dir():
    return ""


@setting_utilities.default(PluginSettings.SUBJECTS_DIR)
def _default_subjects_dir():
    return ""


@setting_utilities.default(PluginSettings.LSTAI_OUTPUT_DIR)
def _default_lstai_output_dir():
    return ""


@setting_utilities.default(PluginSettings.WIDGET_ENABLED)
def _default_widget_enabled():
    return dict(_DEFAULT_WIDGET_ENABLED)


@setting_utilities.default(PluginSettings.WIDGET_FIELDS_MRIQC)
def _default_widget_fields_mriqc():
    return list(_DEFAULT_WIDGET_FIELDS_MRIQC)


@setting_utilities.default(PluginSettings.WIDGET_FIELDS_FREESURFER)
def _default_widget_fields_freesurfer():
    return list(_DEFAULT_WIDGET_FIELDS_FREESURFER)


@setting_utilities.default(PluginSettings.PANEL_MODES)
def _default_panel_modes():
    return dict(_DEFAULT_PANEL_MODES)


@setting_utilities.default(PluginSettings.LAUNCH_USERS)
def _default_launch_users():
    return []


# ── Validatori ───────────────────────────────────────────────────────────────


@setting_utilities.validator(PluginSettings.MRIQC_OUTPUT_DIR)
def _validate_mriqc_output_dir(doc):
    if not isinstance(doc["value"], str):
        raise ValidationException("mriqc_output_dir must be a string", "value")


@setting_utilities.validator(PluginSettings.SUBJECTS_DIR)
def _validate_subjects_dir(doc):
    if not isinstance(doc["value"], str):
        raise ValidationException("subjects_dir must be a string", "value")


@setting_utilities.validator(PluginSettings.LSTAI_OUTPUT_DIR)
def _validate_lstai_output_dir(doc):
    if not isinstance(doc["value"], str):
        raise ValidationException("lstai_output_dir must be a string", "value")


@setting_utilities.validator(PluginSettings.WIDGET_ENABLED)
def _validate_widget_enabled(doc):
    if not isinstance(doc["value"], dict):
        raise ValidationException(
            "widget_enabled must be a JSON object "
            '{"mriqc": bool, "freesurfer": bool, "lstai": bool}',
            "value",
        )
    known_tools = {"mriqc", "freesurfer", "lstai"}
    for k, v in doc["value"].items():
        if k not in known_tools:
            raise ValidationException(
                f"Unknown tool in widget_enabled: '{k}'. "
                f"Allowed values: {sorted(known_tools)}",
                "value",
            )
        if not isinstance(v, bool):
            raise ValidationException(
                f"The value for '{k}' in widget_enabled must be true or false",
                "value",
            )


@setting_utilities.validator(PluginSettings.WIDGET_FIELDS_MRIQC)
def _validate_widget_fields_mriqc(doc):
    if not isinstance(doc["value"], list):
        raise ValidationException(
            "widget_fields_mriqc must be a JSON list of strings", "value"
        )


@setting_utilities.validator(PluginSettings.WIDGET_FIELDS_FREESURFER)
def _validate_widget_fields_freesurfer(doc):
    if not isinstance(doc["value"], list):
        raise ValidationException(
            "widget_fields_freesurfer must be a JSON list of strings", "value"
        )


@setting_utilities.validator(PluginSettings.PANEL_MODES)
def _validate_panel_modes(doc):
    value = doc["value"]
    if not isinstance(value, dict) or set(value) != set(_PANEL_LEVELS):
        raise ValidationException(
            f"panel_modes must have exactly the keys {list(_PANEL_LEVELS)}", "value"
        )
    for level, mode in value.items():
        if mode not in _PANEL_MODE_VALUES:
            raise ValidationException(
                f"Invalid mode for '{level}': {mode!r}. Allowed values: {list(_PANEL_MODE_VALUES)}",
                "value",
            )


@setting_utilities.validator(PluginSettings.LAUNCH_USERS)
def _validate_launch_users(doc):
    from bson import ObjectId
    from girder.models.user import User

    value = doc["value"]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValidationException("launch_users must be a list of user ids", "value")
    bad = [v for v in value if not ObjectId.is_valid(v)]
    if bad:
        raise ValidationException(f"Invalid user id: {bad[0]}", "value")
    # Utenti cancellati dopo l'inserimento: si scartano, altrimenti ogni salvataggio darebbe 400
    kept = [uid for uid in dict.fromkeys(value) if User().load(uid, force=True, fields=["_id"])]
    # lista non vuota che diventa vuota: toglierebbe la restrizione senza che l'admin lo chieda
    if value and not kept:
        raise ValidationException(
            "All users in launch_users no longer exist: remove the restriction explicitly "
            "(empty list) or add an existing user",
            "value",
        )
    doc["value"] = kept
