"""
Configurazione BIDS Hive.

Le impostazioni sono accessibili dall'Admin UI di Girder:
  Impostazioni → (sezione BIDS Hive)
"""

import logging
import re
from datetime import date, datetime, time, timezone

from girder.exceptions import ValidationException
from girder.utility import setting_utilities

logger = logging.getLogger(__name__)


class PluginSettings:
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
    # Lista di id utente; vuota = chiunque abbia READ sulla sessione e WRITE sui derivati. Gli admin sempre.
    LAUNCH_USERS = "diadema.launch_users"

    # ── Worker di calcolo (F1.g): Girder consegna i job a questi URL ──────────
    # Lista di {"name", "url", "tools": [...], "enabled": bool, "secret"}; secret generato se assente
    WORKERS = "diadema.workers"
    # {tool: manifest} approvati dall'admin (F1.h): copia validata di GET {worker}/manifest
    TOOL_MANIFESTS = "diadema.tool_manifests"

    # ── Personalizzazione dell'istanza: banner e collezione di atterraggio ───
    # {"banner": {"text", "enabled", "until"}, "landingCollection"}; letta da tutti con GET bids_hive/instance
    INSTANCE = "diadema.instance"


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


@setting_utilities.default(PluginSettings.WORKERS)
def _default_workers():
    return []


@setting_utilities.default(PluginSettings.TOOL_MANIFESTS)
def _default_tool_manifests():
    return {}


_BANNER_MAX_TEXT = 300


@setting_utilities.default(PluginSettings.INSTANCE)
def _default_instance():
    return {"banner": {"text": "", "enabled": False, "until": None}, "landingCollection": None}


def parse_until(value):
    """Scadenza ISO 8601 come datetime con fuso: la sola data vale fino a fine giornata, senza fuso è UTC."""
    try:
        parsed = datetime.combine(date.fromisoformat(value), time.max)
    except ValueError:
        parsed = datetime.fromisoformat(re.sub("Z$", "+00:00", value))  # "Z": Python < 3.11 non la legge
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ── Validatori ───────────────────────────────────────────────────────────────


@setting_utilities.validator(PluginSettings.WIDGET_ENABLED)
def _validate_widget_enabled(doc):
    from girder.models.setting import Setting

    from .rest import _TOOL_CONFIG

    if not isinstance(doc["value"], dict):
        raise ValidationException("widget_enabled must be a JSON object {tool: bool}", "value")
    known_tools = set(_TOOL_CONFIG) | set(Setting().get(PluginSettings.TOOL_MANIFESTS) or {})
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


_WORKER_NAME_RE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
_WORKER_TOOL_RE = r"^[a-z0-9][a-z0-9_-]{0,31}$"


def _internal_host(host):
    """Nome di servizio Docker (senza punti), Service Kubernetes (*.svc[.cluster.local]), IP privato."""
    import ipaddress

    try:
        ip = ipaddress.ip_address(host)  # prima dei nomi: un IPv6 pubblico non ha punti
    except ValueError:
        return "." not in host or host.endswith((".svc", ".svc.cluster.local"))
    # 6to4 e Teredo risultano "privati" ma incapsulano indirizzi pubblici
    return ip.is_private and getattr(ip, "sixtofour", None) is None and getattr(ip, "teredo", None) is None


@setting_utilities.validator(PluginSettings.WORKERS)
def _validate_workers(doc):
    import re
    import secrets
    from urllib.parse import urlparse

    from girder.models.setting import Setting

    value = doc["value"]
    if not isinstance(value, list) or not all(isinstance(w, dict) for w in value):
        raise ValidationException("workers must be a list of objects", "value")
    saved = {(w["name"], w.get("mode", "push"), w.get("url")): w.get("secret") for w in Setting().get(PluginSettings.WORKERS) or []}
    out, names = [], set()
    for w in value:
        mode = w.get("mode", "push")
        name, url, tools = w.get("name"), w.get("url"), w.get("tools")
        if not isinstance(name, str) or not re.match(_WORKER_NAME_RE, name):
            raise ValidationException(f"Invalid worker name: {name!r}", "value")
        if name in names:
            raise ValidationException(f"Duplicate worker name: {name}", "value")
        names.add(name)
        if mode not in ("push", "pull"):
            raise ValidationException(f"Worker {name}: mode must be push or pull", "value")
        if mode == "pull":
            url = ""  # chiama il worker: un URL rimasto nella pagina non si conserva
        else:
            parsed = urlparse(url) if isinstance(url, str) else None
            if not parsed or parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValidationException(f"Worker {name}: the URL must be http(s)://host[:port]", "value")
            if parsed.scheme == "http" and not _internal_host(parsed.hostname):
                # job token, secret e immagini viaggerebbero in chiaro
                raise ValidationException(
                    f"Worker {name}: plain http is allowed only inside a Docker/Kubernetes network or a "
                    "private network; use https", "value")
        if not isinstance(tools, list) or not tools or not all(
            isinstance(t, str) and re.match(_WORKER_TOOL_RE, t) for t in tools
        ):
            raise ValidationException(f"Worker {name}: tools must be a non-empty list of names", "value")
        # assente o vuoto: resta quello salvato solo per lo stesso worker (nome, modo, URL): non va a un altro host
        secret = None if w.get("regenerate") else w.get("secret") or saved.get((name, mode, url.rstrip("/")))
        if secret is not None and (not isinstance(secret, str) or len(secret) < 32):
            raise ValidationException(f"Worker {name}: the secret must be at least 32 characters", "value")
        out.append({
            "name": name,
            "mode": mode,
            "url": url.rstrip("/"),
            "tools": list(dict.fromkeys(tools)),
            "enabled": w.get("enabled", True) is not False,
            "secret": secret or secrets.token_urlsafe(32),
        })
    for w in out:  # il secret identifica il worker pull
        if w["mode"] == "pull" and sum(o["secret"] == w["secret"] for o in out) > 1:
            raise ValidationException(f"Worker {w['name']}: the secret of a pull worker must be unique", "value")
    doc["value"] = out


@setting_utilities.validator(PluginSettings.TOOL_MANIFESTS)
def _validate_tool_manifests(doc):
    from .manifest import SESSION_MODES, validate_manifest

    value = doc["value"]
    if not isinstance(value, dict):
        raise ValidationException("tool_manifests must be an object {tool: manifest}", "value")
    doc["value"] = {tool: validate_manifest(m, tool) for tool, m in value.items()}
    from .rest import _TOOL_CONFIG

    # i tool di sessione leggono inputs.modalities (lancio, client, worker): un manifest dataset li romperebbe
    for tool, m in doc["value"].items():
        if tool in _TOOL_CONFIG and m["inputs"]["mode"] not in SESSION_MODES:
            raise ValidationException(f"Manifest {tool}: a session tool needs inputs.mode all_matching or roles",
                                      "value")


@setting_utilities.validator(PluginSettings.INSTANCE)
def _validate_instance(doc):
    from bson import ObjectId
    from girder.models.collection import Collection

    value = doc["value"]
    if not isinstance(value, dict) or set(value) != {"banner", "landingCollection"}:
        raise ValidationException("instance must have exactly the keys banner and landingCollection", "value")
    banner, landing = value["banner"], value["landingCollection"]
    if not isinstance(banner, dict) or set(banner) != {"text", "enabled", "until"}:
        raise ValidationException("banner must have exactly the keys text, enabled and until", "value")
    text, enabled, until = banner["text"], banner["enabled"], banner["until"]
    # testo semplice: nessun controllo HTML, il client lo mostra come testo
    if not isinstance(text, str) or len(text.strip()) > _BANNER_MAX_TEXT:
        raise ValidationException(f"banner.text must be a string of at most {_BANNER_MAX_TEXT} characters", "value")
    if not isinstance(enabled, bool):
        raise ValidationException("banner.enabled must be true or false", "value")
    if until is not None:
        try:
            # forma normalizzata con fuso: il browser la legge uguale al server (la sola data diventa fine giornata UTC)
            until = parse_until(until).isoformat()
        except (TypeError, ValueError):
            raise ValidationException("banner.until must be an ISO 8601 date or null", "value")
    if landing is not None and not (
        isinstance(landing, str) and ObjectId.is_valid(landing) and Collection().load(landing, force=True)
    ):  # force: basta che esista, chi può leggerla si decide alla lettura
        raise ValidationException("landingCollection must be the id of an existing collection or null", "value")
    doc["value"] = {"banner": {"text": text.strip(), "enabled": enabled, "until": until}, "landingCollection": landing}
