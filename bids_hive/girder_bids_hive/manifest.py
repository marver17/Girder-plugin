"""Validazione dei manifest dei tool (F1.h), letti da `GET {worker}/manifest` all'approvazione dell'admin.

Schema chiuso: chiavi e valori sconosciuti sono rifiutati, niente regex libere, niente HTML. Il comando
si valida solo per mostrarlo all'admin: Girder non lo esegue e non lo manda mai al worker.
Parametri: `modality` e `timeout` (li interpreta il server) piu', per i soli tool di sessione, parametri
generici a tipi chiusi: enum, integer, float (entrambi con min e max) e boolean, tutti con un default.
Niente stringhe libere. Nel comando un parametro generico compare solo come argomento a se' stante,
`{nome}` oppure `--opzione={nome}` (solo quest'ultimo se il minimo e' negativo).
Argomenti a flag, appesi in coda al comando dal worker (mai nel comando): chiave `flag` (boolean: il flag se
true; enum e numeri: flag e valore; `optional` = omesso se assente), enum con `as_flag` (i valori sono flag) e
tipo `flags` (un sottoinsieme di `allowed`). Flag solo nella forma `_FLAG_RE`: nessun testo libero in argv.
Tre modi di input: `all_matching` (i NIfTI di una sessione, risultati per input), `roles` (i file di una sessione
assegnati per ruolo, ognuno col suo flag; risultato: la cartella del soggetto, `results.tree`) e `dataset`
(I3: l'intera cartella bersaglio, per esempio uno staging da validare; un report, niente etichette BIDS).
`cli`: nome del comando come lo conosce il ricercatore (serve al client Python). `suite: {id, title, group}`
raggruppa i comandi (solo catalogo e client;
`group` da SUITE_GROUPS); `advanced: true` su un parametro lo mette in secondo piano.
`results.files`: nei nomi `{entities}` (in testa) e `{suffix}` vengono dall'immagine in ingresso.
"""

import hashlib
import json
import math
import re
import string

from girder.exceptions import ValidationException

_TOOL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")  # chiavi di metriche e percorsi nei risultati
_MOD_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")
_GLOB_RE = re.compile(r"^[A-Za-z0-9_.*{}/-]{1,128}$")
_PLACEHOLDERS = {"input_dir", "output_dir", "work_dir", "participant", "session"}
_DATASET_PLACEHOLDERS = {"input_dir", "output_dir", "work_dir"}
_FORMATS = ("0", "0.0", "0.00", "0.000", "0.0000")
_PUBLIC = ("tool", "version", "cli", "name", "title", "description", "inputs", "params", "resources", "display", "suite")
SESSION_MODES = ("all_matching", "roles")
_CLI_RE = re.compile(r"[A-Za-z0-9@][A-Za-z0-9._-]{0,63}")  # come hive_worker.runner
_SUITE_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}")  # come hive_worker.runner
# `suite.group`: il compito, per il catalogo; vocabolario chiuso (copia in hive_worker.runner)
SUITE_GROUPS = ("bias-correction", "brain-extraction", "registration", "segmentation", "diffusion",
                "quality-control", "surface", "lesion", "statistics", "conversion", "other")
_MIN_VERSION_RE = re.compile(r"\d{1,9}(\.\d{1,9}){0,3}")  # come hive_worker.runner
_FLAG_RE = re.compile(r"-{1,2}[A-Za-z0-9][A-Za-z0-9_-]{0,62}")
_ROLE_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
# nomi delle route di lancio che il server sa ricondurre al manifest di freesurfer (vedi rest._push_params);
# per gli altri tool restano riservati: il default della route coprirebbe quello del manifest
_FREESURFER_ROUTE_PARAMS = {"directive", "hemi", "mprage", "wsatlas", "deface"}
_MAX_TREE_MB = 10240
# come sopra, per LST-AI: `threshold` resta riservato agli altri tool (registro §7, #11)
_ROUTE_PARAMS = {"freesurfer": _FREESURFER_ROUTE_PARAMS, "lstai": {"threshold"}}
# results.files: nome BIDS in coda a `sub-<pl>_ses-<sl>_`, oppure con `{entities}_` (entita' dell'input, sub/ses
# comprese) al suo posto; come hive_worker.runner
_OUTPUT_NAME_RE = re.compile(r"(\{entities\}_)?(?:[A-Za-z0-9_-]|\{suffix\}){1,100}"
                             r"\.(nii\.gz|tsv|h5|mat|json|bval|bvec|txt|mgz|stats|annot|label|lta|csv)")
_LABEL_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def digest(manifest):
    """Impronta del manifest come lo serve il worker (stesso calcolo in hive_worker.runner.digest)."""
    params = manifest.get("params")
    if isinstance(params, dict):  # `advanced` e' solo dell'interfaccia: non cambia argv ne' l'impronta
        manifest = {**manifest, "params": {
            name: {k: v for k, v in p.items() if k != "advanced"} if isinstance(p, dict) else p
            for name, p in params.items()}}
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _fail(tool, msg):
    raise ValidationException(f"Manifest {tool}: {msg}", "value")


def _text(tool, value, field, limit=200, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "<" in value:
        _fail(tool, f"{field} must be a plain text of at most {limit} characters")
    return value


def _keys(tool, obj, allowed, where):
    if not isinstance(obj, dict):
        _fail(tool, f"{where} must be an object")
    extra = set(obj) - set(allowed)
    if extra:
        _fail(tool, f"unknown keys in {where}: {', '.join(sorted(extra))}")


def _advanced(tool, p, where):
    """{"advanced": True} o niente: la chiave assente resta assente."""
    if "advanced" not in p:
        return {}
    if p["advanced"] is not True:
        _fail(tool, f"{where}.advanced must be true or absent")
    return {"advanced": True}


def _number(tool, value, field, optional=True, integer=False):
    kinds = (int,) if integer else (int, float)
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, kinds):
        _fail(tool, f"{field} must be a number")
    return value


def _glob(g):
    return isinstance(g, str) and _GLOB_RE.match(g) and ".." not in g and not g.startswith("/")


_SPECIAL_PARAMS = ("modality", "timeout")
_PARAM_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# nomi gia' presi dalle route di lancio e dai segnaposto del worker (le route camelCase sono escluse dalla regex)
_RESERVED_PARAMS = {"force", "directive", "hemi", "mprage", "wsatlas", "deface", "threshold", "params", "token",
                    "participant", "session", "input_dir", "output_dir", "work_dir", "variant", "replace", "selection"}
# niente spazi ne' trattino iniziale: un valore enum non puo' diventare un'opzione del comando
_ENUM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def _is_flag(value):
    return isinstance(value, str) and bool(_FLAG_RE.fullmatch(value))


def _flag_list(value):
    return isinstance(value, list) and bool(value) and all(map(_is_flag, value)) and len(set(value)) == len(value)


def _flags_value(spec, raw):
    """Lista nativa (batch) o stringa JSON (query string); ordine di `allowed`, senza doppioni."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    if not isinstance(raw, list) or not all(isinstance(v, str) and v in spec["allowed"] for v in raw):
        raise ValueError(f"must be a JSON list with values among {', '.join(spec['allowed'])}")
    return [f for f in spec["allowed"] if f in raw]


def param_value(spec, raw):
    """Valore di un parametro generico (query string o JSON) secondo `spec`; assente o "" = default.
    ValueError con un messaggio leggibile se non valido."""
    if raw is None or raw == "":
        return spec.get("default")  # None: parametro optional assente
    kind = spec["type"]
    if kind == "flags":
        return _flags_value(spec, raw)
    if kind == "enum":
        if raw not in spec["values"]:
            raise ValueError(f"must be one of {', '.join(spec['values'])}")
        return raw
    if kind == "boolean":
        if str(raw).lower() not in ("true", "false"):
            raise ValueError("must be true or false")
        return str(raw).lower() == "true"
    caster = int if kind == "integer" else float
    try:
        # bool e' un int, e int(2.5) troncherebbe in silenzio
        if isinstance(raw, bool) or (kind == "integer" and isinstance(raw, float)):
            raise ValueError
        value = caster(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"must be {'an integer' if kind == 'integer' else 'a number'}") from None
    if not spec["min"] <= value <= spec["max"]:  # falso anche per nan
        raise ValueError(f"must be between {spec['min']} and {spec['max']}")
    return value


def _generic_param(tool, name, p):
    where = f"params.{name}"
    reserved = _RESERVED_PARAMS - _ROUTE_PARAMS.get(tool, set())
    if not _PARAM_NAME_RE.match(name) or name in reserved:
        _fail(tool, f"{where}: reserved or invalid parameter name")
    kind = p.get("type") if isinstance(p, dict) else None
    if kind not in ("enum", "integer", "float", "boolean", "flags"):
        _fail(tool, f"{where}: type must be enum, integer, float, boolean or flags")
    extra = {"enum": ("values", "flag", "as_flag", "optional"), "integer": ("min", "max", "flag", "optional", "limit"),
             "float": ("min", "max", "flag", "optional", "limit"), "boolean": ("flag",), "flags": ("allowed", "variant_false")}[kind]
    _keys(tool, p, ("type", "default", "label", "hint", "variant", "advanced", *extra), where)
    spec = {"type": kind, "label": _text(tool, p.get("label"), "label", 64),
            "hint": _text(tool, p.get("hint"), "hint", optional=True), **_advanced(tool, p, where)}
    # le chiavi assenti non entrano nella forma normalizzata: il client e la rivalidazione si basano su questo
    if "flag" in p:
        if not _is_flag(p["flag"]):
            _fail(tool, f"{where}.flag must look like -x or --name")
        spec["flag"] = p["flag"]
    for key in ("as_flag", "optional"):
        if key in p:
            if p[key] is not True:
                _fail(tool, f"{where}.{key} must be true or absent")
            spec[key] = True
    # `variant: false`: fase, selezione o esecuzione; non entra nell'identita' della variante (F4)
    if "variant" in p:
        if p["variant"] is not False:
            _fail(tool, f"{where}.variant must be false or absent")
        spec["variant"] = False
    if "limit" in p:  # default e tetto dalle risorse del contenitore del worker (hive_worker/limits.py)
        if p["limit"] not in {"integer": ("cpus",), "float": ("memory_gb",)}[kind] or "flag" not in p:
            _fail(tool, f"{where}.limit must be cpus (integer) or memory_gb (float), on a flag parameter")
        spec["limit"] = p["limit"]
    if spec.get("as_flag") and "flag" in spec:
        _fail(tool, f"{where}: flag and as_flag are exclusive")
    if spec.get("optional") and not ("flag" in spec or spec.get("as_flag")):
        _fail(tool, f"{where}: only a flag parameter can be optional")
    if kind == "flags":
        if not _flag_list(p.get("allowed")):
            _fail(tool, f"{where}: allowed must be a list of distinct flags")
        spec["allowed"] = p["allowed"]
        if "variant_false" in p:  # i flag che non definiscono la variante
            if not _flag_list(p["variant_false"]) or not set(p["variant_false"]) <= set(p["allowed"]):
                _fail(tool, f"{where}.variant_false must be a list of flags among allowed")
            spec["variant_false"] = p["variant_false"]
        default = p.get("default", [])
        if not isinstance(default, list):
            _fail(tool, f"{where}.default must be a list")
    elif kind == "enum":
        values = p.get("values")
        if spec.get("as_flag"):
            if not _flag_list(values):
                _fail(tool, f"{where}: with as_flag the values must be distinct flags")
        elif not isinstance(values, list) or not values or not all(
                isinstance(v, str) and _ENUM_RE.match(v) for v in values):
            _fail(tool, f"{where}: values must be a list of simple words")
        spec["values"] = values
    elif kind != "boolean":
        for k in ("min", "max"):
            v = _number(tool, p.get(k), f"{where}.{k}", False, kind == "integer")
            if not math.isfinite(v):
                _fail(tool, f"{where}.{k} must be finite")
            spec[k] = v
    if kind != "flags":
        default = p.get("default")
        if default is None and spec.get("optional"):
            return spec
        if default is None or default == "" or (kind != "enum" and isinstance(default, str)):
            _fail(tool, f"{where}: a default of the right type is required")
    try:
        spec["default"] = param_value({**spec, "default": None}, default)
    except ValueError as exc:
        _fail(tool, f"{where}.default {exc}")
    return spec


def _params(tool, params, dataset=False):
    if dataset or not isinstance(params, dict):
        _keys(tool, params, ("timeout",), "params")
    out = {name: _generic_param(tool, name, p) for name, p in params.items() if name not in _SPECIAL_PARAMS}
    if "modality" in params:
        p = params["modality"]
        _keys(tool, p, ("type", "values", "optional", "multiple", "label", "hint", "advanced"), "params.modality")
        values = p.get("values")
        if p.get("type") != "enum" or not isinstance(values, list) or not values or not all(
            isinstance(v, str) and _MOD_RE.match(v) for v in values
        ):
            _fail(tool, "params.modality must be an enum with a list of modalities")
        out["modality"] = {"type": "enum", "values": values, "optional": p.get("optional") is True,
                           "label": _text(tool, p.get("label"), "label", 64),
                           "hint": _text(tool, p.get("hint"), "hint", optional=True),
                           # piu' modalita' insieme (lista JSON o CSV); la chiave assente resta assente
                           **({"multiple": True} if p.get("multiple") is True else {}),
                           **_advanced(tool, p, "params.modality")}
    if "timeout" in params:
        p = params["timeout"]
        _keys(tool, p, ("type", "default", "min", "max", "label", "hint", "advanced"), "params.timeout")
        lo, hi, default = (_number(tool, p.get(k), f"params.timeout.{k}", False, True)
                           for k in ("min", "max", "default"))
        if p.get("type") != "integer" or not 0 < lo <= default <= hi <= 7 * 86400:
            # tetto di 7 giorni: la scadenza del job (timeout + 1 h) resta calcolabile
            _fail(tool, "params.timeout must be an integer with 0 < min <= default <= max <= 604800")
        out["timeout"] = {"type": "integer", "default": default, "min": lo, "max": hi,
                          "label": _text(tool, p.get("label"), "label", 64),
                          "hint": _text(tool, p.get("hint"), "hint", optional=True),
                          **_advanced(tool, p, "params.timeout")}
    return out


def _display(tool, display):
    if not isinstance(display, list):
        _fail(tool, "display must be a list")
    out = []
    for w in display:
        kind = w.get("widget") if isinstance(w, dict) else None
        if kind == "metrics":
            _keys(tool, w, ("widget", "title", "fields", "others", "disclaimer"), "display.metrics")
            fields = []
            for f in w.get("fields") or []:
                _keys(tool, f, ("key", "label", "format", "unit", "better", "warn_above", "warn_below"),
                      "display.metrics.fields")
                if not isinstance(f.get("key"), str) or not _KEY_RE.match(f["key"]):
                    _fail(tool, "display.metrics.fields.key is not valid")
                # `or`: un manifest gia' normalizzato ha None per i campi assenti e viene rivalidato
                # quando si approva un altro tool (il setting si valida per intero)
                if (f.get("format") or "0.0000") not in _FORMATS or (f.get("better") or "higher") not in ("higher", "lower"):
                    _fail(tool, f"display.metrics.fields: format one of {_FORMATS}, better higher|lower")
                fields.append({
                    "key": f["key"], "label": _text(tool, f.get("label"), "label", 64),
                    "format": f.get("format"), "unit": _text(tool, f.get("unit"), "unit", 16, True),
                    "better": f.get("better"),
                    "warn_above": _number(tool, f.get("warn_above"), "warn_above"),
                    "warn_below": _number(tool, f.get("warn_below"), "warn_below"),
                })
            disclaimer = _text(tool, w.get("disclaimer"), "disclaimer", optional=True)
            out.append({"widget": "metrics", "title": _text(tool, w.get("title"), "title", 64),
                        "fields": fields, "others": w.get("others") is True,
                        **({"disclaimer": disclaimer} if disclaimer else {})})
        elif kind == "files":
            _keys(tool, w, ("widget", "label", "suffix"), "display.files")
            suffix = w.get("suffix")
            if not isinstance(suffix, str) or not re.match(r"^\.[A-Za-z0-9.]{1,15}$", suffix):
                _fail(tool, "display.files.suffix must be a file extension such as .html")
            out.append({"widget": "files", "label": _text(tool, w.get("label"), "label", 64),
                        "suffix": suffix})
        else:
            _fail(tool, f"unknown widget {kind!r} (supported: metrics, files)")
    return out


def validate_manifest(m, tool=None):
    """Manifest normalizzato; ValidationException con un messaggio leggibile dall'admin."""
    name = m.get("tool") if isinstance(m, dict) else None
    if not isinstance(name, str) or not _TOOL_RE.match(name) or (tool and name != tool):
        raise ValidationException(f"Manifest {tool or '?'}: tool must be {tool or 'a valid tool name'}", "value")
    _keys(name, m, (*_PUBLIC, "runner", "command", "version_command", "min_version", "exit_codes", "results",
                  "digest", "qc"),
          "the manifest")
    minimum = m.get("min_version")  # il confronto lo fa il worker all'avvio
    if minimum is not None and not (isinstance(minimum, str) and _MIN_VERSION_RE.fullmatch(minimum)
                                    and m.get("version_command")):
        _fail(name, "min_version must be a version such as 8.1.0 (a quoted string) and needs version_command")
    cli = m.get("cli")
    if cli is not None and not (isinstance(cli, str) and _CLI_RE.fullmatch(cli)):
        _fail(name, "cli must be a command name such as recon-all")
    suite = m.get("suite")
    if suite is not None:
        _keys(name, suite, ("id", "title", "group"), "suite")
        if not (isinstance(suite.get("id"), str) and _SUITE_RE.fullmatch(suite["id"])):
            _fail(name, "suite.id must be a lowercase name such as ants")
        _text(name, suite.get("title"), "suite.title", 64)
        if "group" in suite and suite["group"] not in SUITE_GROUPS:
            _fail(name, f"suite.group must be one of {', '.join(SUITE_GROUPS)}")
    exit_codes = m.get("exit_codes", [0])
    if not isinstance(exit_codes, list) or not exit_codes or not all(
            isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in exit_codes):
        _fail(name, "exit_codes must be a list of exit codes (0-255)")
    if m.get("digest") is not None and not re.match(r"^[0-9a-f]{64}$", str(m["digest"])):
        _fail(name, "digest is not valid")
    version = _number(name, m.get("version"), "version", False, True)
    if version < 1:
        _fail(name, "version must be >= 1")
    if m.get("runner", "generic") not in ("generic", "python"):
        _fail(name, "runner must be generic or python")

    inputs = m.get("inputs")
    dataset = isinstance(inputs, dict) and inputs.get("mode") == "dataset"
    roles = isinstance(inputs, dict) and inputs.get("mode") == "roles"
    if roles:
        norm_inputs = _roles(name, inputs)
    elif dataset:
        _keys(name, inputs, ("mode", "layout", "exclude", "derivative"), "inputs")
        exclude = inputs.get("exclude", [])
        if inputs.get("layout") != "bids" or not isinstance(exclude, list) or not all(map(_glob, exclude)):
            _fail(name, "inputs: mode dataset, layout bids and exclude as a list of relative globs")
        norm_inputs = {"mode": "dataset", "layout": "bids", "exclude": exclude}
        derivative = inputs.get("derivative")  # pipeline letta e scritta (analisi di gruppo)
        if derivative is not None:
            if not isinstance(derivative, str) or not _TOOL_RE.match(derivative):
                _fail(name, "inputs.derivative must be a pipeline name")
            norm_inputs["derivative"] = derivative
    else:
        _keys(name, inputs, ("mode", "modalities", "layout"), "inputs")
        mods = inputs.get("modalities")
        if inputs.get("mode") != "all_matching" or inputs.get("layout") != "bids" or not isinstance(mods, list) \
                or not mods or not all(isinstance(v, str) and _MOD_RE.match(v) for v in mods):
            _fail(name, "inputs: mode all_matching, roles or dataset, layout bids and a list of modalities")
        norm_inputs = {"mode": "all_matching", "modalities": mods, "layout": "bids"}
    allowed = _DATASET_PLACEHOLDERS if dataset else (_PLACEHOLDERS | {"subject"}) if roles else _PLACEHOLDERS
    params = _params(name, m.get("params") or {}, dataset)
    generic = set(params) - set(_SPECIAL_PARAMS)
    # quelli a flag non sono segnaposto: nel comando sarebbero "unknown placeholders"
    generic -= {n for n in generic if params[n]["type"] == "flags" or "flag" in params[n] or "as_flag" in params[n]}

    for field in ("command", "version_command"):
        cmd = m.get(field)
        if cmd is None and field == "version_command":
            continue
        if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) and a for a in cmd):
            _fail(name, f"{field} must be a list of arguments")
        for a in cmd:
            try:
                used = {f for _, f, _, _ in string.Formatter().parse(a) if f is not None}
            except ValueError:
                _fail(name, f"{field}: unbalanced braces in {a!r}")
            if used & generic and field == "command":
                if not any(re.fullmatch(rf"(--?[A-Za-z0-9][A-Za-z0-9_-]*=)?\{{{p}\}}", a) for p in used):
                    _fail(name, f"{field}: a parameter must be an argument of its own, not {a!r}")
                # `-5` da solo sarebbe letto come un'opzione
                if any(a == f"{{{p}}}" and params[p].get("min", 0) < 0 for p in used & generic):
                    _fail(name, f"{field}: a parameter that can be negative needs the form --option={{name}}")
                used -= generic
            if used - allowed:
                _fail(name, f"{field}: unknown placeholders {sorted(used - allowed)}")

    resources = m.get("resources") or {}
    _keys(name, resources, ("cpu", "memory_gb", "gpu"), "resources")
    for k in ("cpu", "memory_gb"):
        if (_number(name, resources.get(k), f"resources.{k}") or 0) < 0:
            _fail(name, f"resources.{k} must be positive")
    if not isinstance(resources.get("gpu", False), bool):
        _fail(name, "resources.gpu must be true or false")

    results = m.get("results")
    if dataset:
        # un report per il dataset; `summary` e' il nome di un parser registrato nel worker
        _keys(name, results, ("dataset",), "results")
        out_results = results.get("dataset")
        _keys(name, out_results, ("report", "summary"), "results.dataset")
        summary = out_results.get("summary")
        if not _glob(out_results.get("report")) or "{" in out_results["report"] or (
                summary is not None and not (isinstance(summary, str) and _TOOL_RE.match(summary))):
            _fail(name, "results.dataset: report must be a relative glob, summary a parser name")
        out_results = {"dataset": {"report": out_results["report"], "summary": summary}}
    elif roles:
        # l'albero della cartella prodotta, oppure singoli file con nomi BIDS
        if isinstance(results, dict) and "files" in results:
            out_results = {"files": _files(name, results)}
        else:
            out_results = {"tree": _tree(name, results)}
    else:
        out_results = {"per_input": _per_input(name, results)}

    qc = m.get("qc")
    if qc is not None:
        from .qc_manifest import validate_qc  # qui: qc_manifest importa gli helper di questo modulo

        qc = validate_qc(name, qc, norm_inputs, out_results)

    return {
        "tool": name, "version": version, "runner": m.get("runner", "generic"),
        **({"cli": cli} if cli else {}),
        **({"suite": suite} if suite else {}),
        **({"min_version": minimum} if minimum else {}),
        "name": _text(name, m.get("name") or name, "name", 64),
        "title": _text(name, m.get("title"), "title", 64),
        "description": _text(name, m.get("description"), "description", 300, True),
        "inputs": norm_inputs,
        "params": params,
        "command": m["command"], "version_command": m.get("version_command"), "exit_codes": exit_codes,
        "resources": resources, "results": out_results,
        "display": _display(name, m.get("display") or []),
        "digest": m.get("digest"),  # impronta del manifest grezzo approvato (la mette approveManifest)
        **({"qc": qc} if qc is not None else {}),
    }


def _roles(name, inputs):
    """inputs.mode roles: {ruolo: {modalities, min, max, auto?, flag, after?}} e, facoltativo, `resume`.
    `auto`: file scelti senza indicazioni dell'utente (default `max`). Due ruoli con `after` si escludono
    a vicenda: lo controllano il lancio e il worker."""
    _keys(name, inputs, ("mode", "layout", "roles", "resume"), "inputs")
    roles = inputs.get("roles")
    if inputs.get("layout") != "bids" or not isinstance(roles, dict) or not roles:
        _fail(name, "inputs: mode roles needs layout bids and at least a role")
    out = {}
    for role, r in roles.items():
        where = f"inputs.roles.{role}"
        if not _ROLE_RE.fullmatch(str(role)):
            _fail(name, f"{where}: invalid role name")
        _keys(name, r, ("modalities", "min", "max", "auto", "flag", "after"), where)
        mods = r.get("modalities")
        lo, hi = r.get("min", 0), r.get("max", 1)
        if not isinstance(mods, list) or not mods or not all(isinstance(v, str) and _MOD_RE.match(v) for v in mods):
            _fail(name, f"{where}: a list of modalities is required")
        if not all(type(v) is int for v in (lo, hi)) or not 0 <= lo <= hi or not 1 <= hi <= 20:
            _fail(name, f"{where}: 0 <= min <= max and 1 <= max <= 20")
        auto = r.get("auto", hi)
        if type(auto) is not int or not lo <= auto <= hi:
            _fail(name, f"{where}: auto must be between min and max")
        if not _is_flag(r.get("flag")) or (r.get("after") is not None and not _is_flag(r["after"])):
            _fail(name, f"{where}: flag (and after) must be flags")
        out[role] = {"modalities": mods, "min": lo, "max": hi, "auto": auto, "flag": r["flag"],
                     **({"after": r["after"]} if r.get("after") else {})}
    if not any(r["min"] for r in out.values()):
        _fail(name, "inputs.roles: at least a role needs min >= 1")
    norm = {"mode": "roles", "layout": "bids", "roles": out}
    resume = inputs.get("resume")
    if resume is not None:
        _keys(name, resume, ("flags", "skip_roles"), "inputs.resume")
        skip = resume.get("skip_roles", [])
        if not _flag_list(resume.get("flags")) or not isinstance(skip, list) or not set(map(str, skip)) <= set(out):
            _fail(name, "inputs.resume: a list of flags and skip_roles among the roles")
        norm["resume"] = {"flags": resume["flags"], "skip_roles": skip}
    return norm


def _tree(name, results):
    """results.tree: la cartella del soggetto, con esclusioni, tetto in MB e riassunto registrato nel worker."""
    _keys(name, results, ("tree",), "results")
    tree = results.get("tree")
    _keys(name, tree, ("exclude", "max_mb", "summary", "require_summary"), "results.tree")
    exclude, max_mb, summary = tree.get("exclude", []), tree.get("max_mb"), tree.get("summary")
    if not isinstance(exclude, list) or not all(map(_glob, exclude)) or type(max_mb) is not int \
            or not 0 < max_mb <= _MAX_TREE_MB \
            or (summary is not None and not (isinstance(summary, str) and _TOOL_RE.match(summary))):
        _fail(name, f"results.tree: exclude as relative globs, max_mb up to {_MAX_TREE_MB}, summary a parser name")
    required = tree.get("require_summary")
    if required is not None and not (summary and _flag_list(required)):
        _fail(name, "results.tree.require_summary: a list of flags, with a summary")
    return {"exclude": exclude, "max_mb": max_mb, "summary": summary,
            **({"require_summary": required} if required else {})}


def _files(name, results):
    """results.files: file prodotti (percorso esatto, senza glob) e nome BIDS del derivato; `labels` per le
    segmentazioni discrete (valori 1..n); `summary`: parser registrato nel worker."""
    _keys(name, results, ("files",), "results")
    files = results.get("files")
    _keys(name, files, ("outputs", "summary"), "results.files")
    summary, outputs = files.get("summary"), files.get("outputs")
    if not isinstance(outputs, list) or not outputs \
            or (summary is not None and not (isinstance(summary, str) and _TOOL_RE.match(summary))):
        _fail(name, "results.files: a list of outputs, summary a parser name")
    out = []
    for o in outputs:
        _keys(name, o, ("path", "name", "required", "description", "labels"), "results.files.outputs")
        path, target, labels = o.get("path"), o.get("name"), o.get("labels")
        if not _glob(path) or set(path) & set("*{}"):
            _fail(name, "results.files.outputs.path must be a relative file path")
        if not isinstance(target, str) or not _OUTPUT_NAME_RE.fullmatch(target):
            _fail(name, "results.files.outputs.name must end with .nii.gz, .tsv, .csv, .json, .txt, .h5, .mat, .bval, "
                        ".bvec, .mgz, .stats, .annot, .label or .lta; placeholders {entities} (at the start) and {suffix}")
        if labels is not None and not (isinstance(labels, list) and labels and all(
                isinstance(v, str) and _LABEL_NAME_RE.fullmatch(v) for v in labels)):
            _fail(name, "results.files.outputs.labels must be a list of simple names")
        _text(name, o.get("description"), "description", optional=True)
        out.append(dict(o))
    if len({o["name"] for o in out}) != len(out):
        _fail(name, "results.files.outputs: two outputs have the same name")
    return {"outputs": out, "summary": summary}


def _per_input(name, results):
    _keys(name, results, ("per_input",), "results")
    per = results.get("per_input")
    _keys(name, per, ("derivatives", "metrics"), "results.per_input")
    globs = list(per.get("derivatives") or []) + ([per["metrics"]] if per.get("metrics") else [])
    if not per.get("derivatives") or not all(map(_glob, globs)):
        _fail(name, "results.per_input: derivatives and metrics must be relative globs")
    for g in globs:
        try:
            used = {f for _, f, _, _ in string.Formatter().parse(g) if f is not None}
        except ValueError:
            _fail(name, f"results: unbalanced braces in {g!r}")
        if used - {"modality", "stem"}:
            _fail(name, f"results: only {{modality}} and {{stem}} are allowed in {g!r}")
    return per


def public_outputs(m):
    """Riassunto di `results` per il catalogo: [{name, description?, optional?}] (nomi o pattern dei file
    prodotti, senza percorsi del worker); per un albero il nome e' `*`."""
    results = m["results"]
    if "files" in results:
        return [{"name": o["name"], **({"description": o["description"]} if o.get("description") else {}),
                 **({} if o.get("required") else {"optional": True})} for o in results["files"]["outputs"]]
    if "tree" in results:
        return [{"name": "*", "description": "The whole output folder of the subject, with the names of the tool."}]
    if "dataset" in results:
        return [{"name": results["dataset"]["report"], "description": "Report of the whole dataset."}]
    return [{"name": g} for g in results["per_input"]["derivatives"]]


def public_view(m):
    """Quello che serve all'interfaccia: senza comando ne' risultati del worker."""
    return {k: m[k] for k in _PUBLIC if k in m}
