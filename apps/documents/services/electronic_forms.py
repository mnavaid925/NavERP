"""Pure helpers & safe runners for Sub-module 13.15 Electronic Forms & Data Capture.

Security & Honesty Invariants:
- NO `django.template.Template(...)` on user/template content (prevents SSTI).
- NO `eval()` / `exec()` — conditional rules reuse `DocumentRoutingRule.SUPPORTED_OPERATORS`
  with regex length + basic catastrophic-backtracking guards; calculated fields use an
  allowlisted Python `ast` arithmetic evaluator.
- Output formats are honestly limited to `html`, `markdown`, `plain_text`, `json_snapshot`.
- `NULL != 0` for `completion_seconds` and `field_completion_pct`.
"""

import ast
import hashlib
import json
import operator
import re
import statistics
import uuid
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Avg, Count, Max, Min, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify

from apps.documents.models.WorkflowAutomation.DocumentRoutingRules import DocumentRoutingRule

HEX_COLOR_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})\Z")
TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
FIELD_KEY_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NESTED_QUANTIFIER_RE = re.compile(r"\([^)]*[+*][^)]*\)[+*]")
_BACKREF_RE = re.compile(r"\\[1-9]")
_QUANTIFIED_ALT_RE = re.compile(r"\([^)]*\|[^)]*\)[+*?]")
_UNSAFE_HTML_BLOCK_RE = re.compile(r"<\s*(script|iframe|object|embed|style)\b[^>]*>.*?<\s*/\s*\1\s*>", re.IGNORECASE | re.DOTALL)
_UNSAFE_HTML_VOID_RE = re.compile(r"<\s*(script|iframe|object|embed|link|meta)\b[^>]*/?\s*>", re.IGNORECASE)
_UNSAFE_EVENT_ATTR_RE = re.compile(r"\s+on[a-z]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE)
_UNSAFE_URI_RE = re.compile(r"""(href|src|action|formaction)\s*=\s*(["']?)\s*(?:javascript|vbscript|data):[^"'\s>]*\2""", re.IGNORECASE)


def _is_safe_regex_pattern(pattern):
    """Reject ReDoS-prone regex constructs using stdlib checks (no external regex module required)."""
    if not pattern or len(pattern) > MAX_REGEX_LEN:
        return False
    if "{" in pattern or "(?" in pattern:
        return False
    if _BACKREF_RE.search(pattern) or NESTED_QUANTIFIER_RE.search(pattern) or _QUANTIFIED_ALT_RE.search(pattern):
        return False
    return True


def _sanitize_html_fragment(html):
    """Defense-in-depth strip of active HTML tags, inline event handlers, and scriptable URIs."""
    if not html:
        return ""
    cleaned = _UNSAFE_HTML_BLOCK_RE.sub("", str(html))
    cleaned = _UNSAFE_HTML_VOID_RE.sub("", cleaned)
    cleaned = _UNSAFE_EVENT_ATTR_RE.sub("", cleaned)
    cleaned = _UNSAFE_URI_RE.sub(r'\1="#"', cleaned)
    return cleaned

MAX_REGEX_LEN = 200
MAX_FORMULA_LEN = 256
MAX_FORMULA_NODES = 64

SUPPORTED_FIELD_TYPES = (
    "short_text",
    "long_text",
    "email",
    "phone",
    "number",
    "decimal",
    "date",
    "datetime",
    "select",
    "multi_select",
    "radio",
    "checkbox",
    "rating",
    "signature_pad",
    "file_upload",
    "repeating_group",
    "calculated",
    "hidden",
    "heading",
    "consent_check",
)

NON_INPUT_FIELD_TYPES = frozenset({"heading", "calculated"})

LAYOUT_MODE_CHOICES = (
    ("single_page", "Single Page"),
    ("multi_step_wizard", "Multi-Step Wizard"),
    ("conversational_one_by_one", "Conversational (One-by-One)"),
)

SAFE_TRANSFORMS = (
    "none",
    "uppercase",
    "lowercase",
    "title",
    "date_iso",
    "currency_2dp",
    "default_fallback",
)

SUPPORTED_LOGIC_ACTIONS = frozenset({"show", "hide", "require", "skip_to_page", "calculate"})

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS = {
    "round": lambda *args: round(*args) if 1 <= len(args) <= 2 else None,
    "min": lambda *args: min(args) if args else None,
    "max": lambda *args: max(args) if args else None,
    "sum": lambda *args: sum(args[0]) if len(args) == 1 and isinstance(args[0], (list, tuple)) else sum(args),
}


def extract_fields_list(schema_json):
    """Normalize `schema_json` (either list of field dicts or dict{'fields': [...]}) to a list."""
    if isinstance(schema_json, list):
        return [item for item in schema_json if isinstance(item, dict)]
    if isinstance(schema_json, dict) and isinstance(schema_json.get("fields"), list):
        return [item for item in schema_json["fields"] if isinstance(item, dict)]
    return []


def validate_redirect_url(url):
    """Allow blank, single-slash relative path, or http/https URL with netloc. Reject JS/data/protocol-relative."""
    if url is None:
        return True
    text = str(url).strip()
    if not text:
        return True
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return False
    if text.startswith("//"):
        return False
    if text.startswith("/"):
        return "\\" not in text
    parsed = urlparse(text)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


is_safe_public_redirect = validate_redirect_url


def validate_schema_json(schema_json):
    """Validate form schema JSON structure and return (is_valid, errors, normalized_fields)."""
    errors = []
    if schema_json in (None, "", [], {}):
        return True, [], []
    if isinstance(schema_json, dict):
        raw_fields = schema_json.get("fields")
        if raw_fields is None:
            return False, ["Schema object must contain a 'fields' list."], []
        if not isinstance(raw_fields, list):
            return False, ["Schema 'fields' must be a JSON array."], []
    elif isinstance(schema_json, list):
        raw_fields = schema_json
    else:
        return False, ["Schema must be a JSON array of field definitions or an object with 'fields'."], []

    normalized = []
    seen_keys = set()
    valid_types = set(SUPPORTED_FIELD_TYPES)
    for idx, raw in enumerate(raw_fields, start=1):
        if not isinstance(raw, dict):
            errors.append(f"Field #{idx} must be a JSON object.")
            continue
        key = str(raw.get("key") or "").strip()
        label = str(raw.get("label") or "").strip()
        ftype = str(raw.get("type") or "short_text").strip()
        if not FIELD_KEY_RE.match(key):
            errors.append(f"Field #{idx} has invalid key '{key}' (use letters, digits, underscore; start with letter).")
            continue
        if key in seen_keys:
            errors.append(f"Duplicate field key '{key}'.")
            continue
        seen_keys.add(key)
        if not label:
            errors.append(f"Field '{key}' must have a label.")
        if ftype not in valid_types:
            errors.append(f"Field '{key}' has unsupported type '{ftype}'.")
        page = raw.get("page", 1)
        try:
            page = max(1, int(page))
        except (TypeError, ValueError):
            page = 1
        order = raw.get("order", idx * 10)
        try:
            order = int(order)
        except (TypeError, ValueError):
            order = idx * 10
        options = raw.get("options") if isinstance(raw.get("options"), list) else []
        validation = raw.get("validation") if isinstance(raw.get("validation"), dict) else {}
        subfields = raw.get("subfields") if isinstance(raw.get("subfields"), list) else []
        formula = str(raw.get("formula") or "").strip()
        if formula and len(formula) > MAX_FORMULA_LEN:
            errors.append(f"Field '{key}' formula exceeds {MAX_FORMULA_LEN} characters.")
        normalized.append(
            {
                "key": key,
                "label": label or key,
                "type": ftype,
                "page": page,
                "order": order,
                "required": bool(raw.get("required", False)),
                "placeholder": str(raw.get("placeholder") or ""),
                "help_text": str(raw.get("help_text") or ""),
                "options": [str(o) for o in options],
                "validation": validation,
                "formula": formula,
                "subfields": subfields,
            }
        )

    normalized.sort(key=lambda item: (item["page"], item["order"], item["key"]))
    return len(errors) == 0, errors, normalized


def validate_logic_rules_json(logic_rules_json, field_keys=None):
    """Validate conditional logic rules JSON against DocumentRoutingRule.SUPPORTED_OPERATORS."""
    errors = []
    if logic_rules_json in (None, "", []):
        return True, []
    if not isinstance(logic_rules_json, list):
        return False, ["Logic rules must be a JSON array."]
    supported_ops = set(DocumentRoutingRule.SUPPORTED_OPERATORS)
    known = set(field_keys) if field_keys else None

    for idx, rule in enumerate(logic_rules_json, start=1):
        if not isinstance(rule, dict):
            errors.append(f"Logic rule #{idx} must be a JSON object.")
            continue
        action = str(rule.get("action") or "").strip()
        if action not in SUPPORTED_LOGIC_ACTIONS:
            errors.append(f"Logic rule #{idx} has unsupported action '{action}'.")
        logic_mode = str(rule.get("logic") or "all_and").strip()
        if logic_mode not in ("all_and", "any_or"):
            errors.append(f"Logic rule #{idx} logic must be 'all_and' or 'any_or'.")
        conditions = rule.get("conditions")
        if conditions is not None and not isinstance(conditions, list):
            errors.append(f"Logic rule #{idx} conditions must be a list.")
            continue
        for c_idx, cond in enumerate(conditions or [], start=1):
            if not isinstance(cond, dict):
                errors.append(f"Logic rule #{idx} condition #{c_idx} must be an object.")
                continue
            op = str(cond.get("operator") or "eq").strip()
            if op not in supported_ops:
                errors.append(f"Logic rule #{idx} condition #{c_idx} uses unsupported operator '{op}'.")
            if op == "regex_match":
                pattern = str(cond.get("value") or "")
                if len(pattern) > MAX_REGEX_LEN:
                    errors.append(f"Logic rule #{idx} regex exceeds {MAX_REGEX_LEN} characters.")
                elif not _is_safe_regex_pattern(pattern):
                    errors.append(f"Logic rule #{idx} regex pattern rejected (unsafe construct).")
                else:
                    try:
                        re.compile(pattern)
                    except re.error as exc:
                        errors.append(f"Logic rule #{idx} invalid regex: {exc}")
            fkey = str(cond.get("field") or "").strip()
            if known and fkey and fkey not in known:
                errors.append(f"Logic rule #{idx} references unknown field '{fkey}'.")
        if action in ("show", "hide", "require", "calculate"):
            target_field = str(rule.get("target_field") or "").strip()
            if not target_field:
                errors.append(f"Logic rule #{idx} action '{action}' requires target_field.")
            elif known and target_field not in known:
                errors.append(f"Logic rule #{idx} targets unknown field '{target_field}'.")
        if action == "calculate":
            formula = str(rule.get("formula") or "").strip()
            if not formula:
                errors.append(f"Logic rule #{idx} action 'calculate' requires formula.")
            elif len(formula) > MAX_FORMULA_LEN:
                errors.append(f"Logic rule #{idx} formula exceeds {MAX_FORMULA_LEN} characters.")
        if action == "skip_to_page":
            try:
                page = int(rule.get("target_page"))
                if page < 1:
                    raise ValueError
            except (TypeError, ValueError):
                errors.append(f"Logic rule #{idx} action 'skip_to_page' requires positive target_page.")

    return len(errors) == 0, errors


def _to_number(value):
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, Decimal):
        num = float(value)
    else:
        s = str(value).strip().replace(",", "")
        if not s or len(s) > 64:
            return None
        try:
            num = float(s)
        except (TypeError, ValueError):
            return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    return num


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    text = str(value or "").strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    return None


def safe_eval_arithmetic(expression, context):
    """Safely evaluate arithmetic expressions using AST allowlisting only. Never calls eval()."""
    if not expression or not isinstance(expression, str):
        return None
    expr = expression.strip()
    if len(expr) > MAX_FORMULA_LEN:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_FORMULA_NODES:
        return None

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError("Unsupported literal")
        if isinstance(node, ast.Name):
            num = _to_number((context or {}).get(node.id))
            return 0.0 if num is None else num
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
            if node.keywords:
                raise ValueError("Keywords not permitted")
            args = [_eval(arg) for arg in node.args]
            if node.func.id == "round" and len(args) == 2:
                args[1] = max(0, min(6, int(args[1])))
            return _SAFE_FUNCS[node.func.id](*args)
        raise ValueError(f"Unsupported syntax: {type(node).__name__}")

    try:
        result = _eval(tree)
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if result is None:
        return None
    if isinstance(result, float):
        if result != result or result in (float("inf"), float("-inf")):
            return None
        if result.is_integer():
            return int(result)
        return round(result, 4)
    return result


def evaluate_condition(condition, data):
    """Evaluate one condition dict against submission data using DocumentRoutingRule.SUPPORTED_OPERATORS."""
    if not isinstance(condition, dict):
        return False
    field_key = str(condition.get("field") or "").strip()
    op = str(condition.get("operator") or "eq").strip()
    if op not in DocumentRoutingRule.SUPPORTED_OPERATORS or not field_key:
        return False

    actual = (data or {}).get(field_key)
    expected = condition.get("value")

    if op == "is_set":
        return actual is not None and actual != "" and actual != [] and actual is not False
    if op == "is_empty":
        return actual is None or actual == "" or actual == [] or actual is False

    if op == "eq":
        if isinstance(actual, bool) or isinstance(expected, bool):
            a_bool = _to_bool(actual)
            e_bool = _to_bool(expected)
            if a_bool is None or e_bool is None:
                return False
            return a_bool == e_bool
        return str(actual or "").strip().lower() == str(expected or "").strip().lower()
    if op == "ne":
        return not evaluate_condition({"field": field_key, "operator": "eq", "value": expected}, data)

    if op in ("gt", "gte", "lt", "lte"):
        a_num = _to_number(actual)
        e_num = _to_number(expected)
        if a_num is None or e_num is None:
            return False
        if op == "gt":
            return a_num > e_num
        if op == "gte":
            return a_num >= e_num
        if op == "lt":
            return a_num < e_num
        return a_num <= e_num

    if op in ("in", "not_in"):
        if isinstance(expected, (list, tuple, set)):
            pool = {str(item).strip().lower() for item in expected}
        else:
            pool = {part.strip().lower() for part in str(expected or "").split(",") if part.strip()}
        if isinstance(actual, (list, tuple, set)):
            matched = any(str(v).strip().lower() in pool for v in actual)
        else:
            matched = str(actual or "").strip().lower() in pool
        return matched if op == "in" else not matched

    if op == "contains":
        if isinstance(actual, (list, tuple, set)):
            needle = str(expected or "").strip().lower()
            return any(needle in str(item).lower() for item in actual)
        return str(expected or "").strip().lower() in str(actual or "").lower()

    if op == "regex_match":
        pattern = str(expected or "")
        if not _is_safe_regex_pattern(pattern):
            return False
        try:
            target = str(actual or "")[:2000]
            return re.search(pattern, target) is not None
        except re.error:
            return False

    return False


def evaluate_conditions(rule_or_list, data, default_logic="all_and"):
    """Evaluate a rule dict ({logic, conditions}) or a list of condition dicts. Empty => True."""
    if not rule_or_list:
        return True
    if isinstance(rule_or_list, dict):
        conditions = rule_or_list.get("conditions")
        if conditions is None:
            if "field" in rule_or_list and "operator" in rule_or_list:
                return evaluate_condition(rule_or_list, data)
            return True
        logic_mode = str(rule_or_list.get("logic") or default_logic).strip()
    elif isinstance(rule_or_list, list):
        conditions = rule_or_list
        logic_mode = default_logic
    else:
        return False

    if not conditions:
        return True
    results = [evaluate_condition(c, data) for c in conditions]
    if logic_mode == "any_or":
        return any(results)
    return all(results)


def evaluate_form_logic(schema_json, logic_rules_json, response_data):
    """Determine visible/hidden/required/skipped fields, computed values, and skip-to-page target."""
    fields = extract_fields_list(schema_json)
    data = dict(response_data) if isinstance(response_data, dict) else {}
    rules = logic_rules_json if isinstance(logic_rules_json, list) else []

    visible_set = {f["key"] for f in fields if f.get("key")}
    required_set = {f["key"] for f in fields if f.get("key") and f.get("required")}
    hidden_set = set()
    computed = {}
    skip_to_page = None

    # Pre-seed explicit show targets as hidden until a show rule matches
    for rule in rules:
        if isinstance(rule, dict) and rule.get("action") == "show":
            target = str(rule.get("target_field") or "").strip()
            if target:
                visible_set.discard(target)
                hidden_set.add(target)

    # First evaluate calculated formulas declared directly on fields
    eval_context = dict(data)
    for f in fields:
        if f.get("type") == "calculated" and f.get("formula"):
            val = safe_eval_arithmetic(f["formula"], eval_context)
            if val is not None:
                computed[f["key"]] = val
                eval_context[f["key"]] = val

    # Evaluate dynamic logic rules in declared order
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        matched = evaluate_conditions(rule, eval_context)
        action = str(rule.get("action") or "").strip()
        target_field = str(rule.get("target_field") or "").strip()
        if not matched:
            continue
        if action == "show" and target_field:
            hidden_set.discard(target_field)
            visible_set.add(target_field)
        elif action == "hide" and target_field:
            visible_set.discard(target_field)
            hidden_set.add(target_field)
            required_set.discard(target_field)
        elif action == "require" and target_field:
            if target_field in visible_set:
                required_set.add(target_field)
        elif action == "skip_to_page":
            try:
                page = int(rule.get("target_page"))
                if page >= 1:
                    skip_to_page = page
            except (TypeError, ValueError):
                pass
        elif action == "calculate" and target_field and rule.get("formula"):
            val = safe_eval_arithmetic(str(rule["formula"]), eval_context)
            if val is not None:
                computed[target_field] = val
                eval_context[target_field] = val

    return {
        "visible_fields": [f["key"] for f in fields if f.get("key") in visible_set],
        "hidden_fields": sorted(hidden_set),
        "required_fields": sorted(required_set & visible_set),
        "skipped_fields": sorted(hidden_set),
        "computed_values": computed,
        "skip_to_page": skip_to_page,
    }


def _is_answered(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    if isinstance(value, bool):
        return value
    return True


def validate_submission_payload(schema_json, logic_rules_json, response_data, *, uploaded_file=None):
    """Validate response data against schema & branching logic; return honest metrics (NULL != 0)."""
    fields = extract_fields_list(schema_json)
    data = response_data if isinstance(response_data, dict) else {}
    logic_state = evaluate_form_logic(fields, logic_rules_json, data)
    visible_keys = set(logic_state["visible_fields"])
    required_keys = set(logic_state["required_fields"])

    errors = []
    answerable_count = 0
    answered_count = 0

    for f in fields:
        key = f.get("key")
        ftype = f.get("type", "short_text")
        if not key or key not in visible_keys or ftype in NON_INPUT_FIELD_TYPES:
            continue
        answerable_count += 1
        val = data.get(key)
        if ftype == "file_upload" and uploaded_file is not None and not _is_answered(val):
            val = getattr(uploaded_file, "name", "")
        answered = _is_answered(val)
        if answered:
            answered_count += 1

        if key in required_keys and not answered:
            errors.append({"field": key, "code": "required", "message": f"{f.get('label', key)} is required."})
            continue
        if not answered:
            continue

        rules = f.get("validation") if isinstance(f.get("validation"), dict) else {}
        if ftype == "email" and not EMAIL_RE.match(str(val).strip()):
            errors.append({"field": key, "code": "email", "message": f"{f.get('label', key)} must be a valid email address."})
        elif ftype in ("number", "decimal", "rating"):
            num = _to_number(val)
            if num is None:
                errors.append({"field": key, "code": "number", "message": f"{f.get('label', key)} must be a valid number."})
            else:
                if rules.get("min") is not None:
                    min_v = _to_number(rules["min"])
                    if min_v is not None and num < min_v:
                        errors.append({"field": key, "code": "min", "message": f"{f.get('label', key)} must be at least {min_v}."})
                if rules.get("max") is not None:
                    max_v = _to_number(rules["max"])
                    if max_v is not None and num > max_v:
                        errors.append({"field": key, "code": "max", "message": f"{f.get('label', key)} must be at most {max_v}."})
        elif ftype in ("short_text", "long_text"):
            text = str(val)
            if rules.get("min_length"):
                min_l = _to_number(rules["min_length"])
                if min_l is not None and len(text) < int(min_l):
                    errors.append({"field": key, "code": "min_length", "message": f"{f.get('label', key)} must be at least {int(min_l)} characters."})
            if rules.get("max_length"):
                max_l = _to_number(rules["max_length"])
                if max_l is not None and len(text) > int(max_l):
                    errors.append({"field": key, "code": "max_length", "message": f"{f.get('label', key)} must be at most {int(max_l)} characters."})
            if rules.get("pattern"):
                pat = str(rules["pattern"])
                if _is_safe_regex_pattern(pat):
                    try:
                        if re.search(pat, text[:2000]) is None:
                            errors.append({"field": key, "code": "pattern", "message": f"{f.get('label', key)} does not match the required format."})
                    except re.error:
                        pass
        elif ftype in ("select", "radio") and f.get("options"):
            if str(val) not in [str(o) for o in f["options"]]:
                errors.append({"field": key, "code": "invalid_choice", "message": f"{f.get('label', key)} has an invalid choice."})
        elif ftype == "multi_select" and f.get("options"):
            vals = val if isinstance(val, list) else [val]
            allowed = {str(o) for o in f["options"]}
            if any(str(v) not in allowed for v in vals):
                errors.append({"field": key, "code": "invalid_choice", "message": f"{f.get('label', key)} contains an invalid choice."})

    if answerable_count == 0:
        pct = None
    else:
        pct = (Decimal(answered_count) * Decimal("100") / Decimal(answerable_count)).quantize(Decimal("0.01"))

    validation_status = "invalid" if errors else "valid"
    return {
        "validation_status": validation_status,
        "errors": errors,
        "computed_values": logic_state["computed_values"],
        "total_visible_fields": answerable_count,
        "answered_fields_count": answered_count,
        "field_completion_pct": pct,
        "skipped_fields": logic_state["skipped_fields"],
        "visible_fields": logic_state["visible_fields"],
        "skip_to_page": logic_state["skip_to_page"],
    }


def canonical_submission_hash(response_data):
    """Deterministic SHA-256 hex digest over sorted compact JSON representation."""
    payload = json.dumps(
        response_data if response_data is not None else {},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def apply_transform(value, transform="none", default_value=""):
    """Apply safe formatting transforms to a merged template value."""
    if value is None or value == "":
        if transform == "default_fallback" or default_value:
            return str(default_value or "")
        return ""
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(item) for item in value)
    elif isinstance(value, bool):
        text = "Yes" if value else "No"
    else:
        text = str(value)

    if transform == "uppercase":
        return text.upper()
    if transform == "lowercase":
        return text.lower()
    if transform == "title":
        return text.title()
    if transform == "date_iso":
        if isinstance(value, (datetime, date)):
            return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
        return text[:10]
    if transform == "currency_2dp":
        try:
            return f"{Decimal(text.replace(',', '')):,.2f}"
        except (InvalidOperation, ValueError):
            return text
    return text


def render_template_tokens(template_text, values, *, output_format="html", default_fallback=""):
    """Explicit {{token}} substitution without invoking Django Template engine (NO SSTI)."""
    if not template_text:
        return ""
    mapping = values or {}

    def _replace(match):
        key = match.group(1)
        val = mapping.get(key, default_fallback)
        if val is None:
            val = default_fallback
        text = str(val)
        return escape(text) if output_format == "html" else text

    return TOKEN_RE.sub(_replace, str(template_text))


def build_merge_values(rule, submission):
    """Build merged token dictionary from submission data, computed values, and built-ins."""
    raw = {}
    if isinstance(submission.response_data_json, dict):
        raw.update(submission.response_data_json)
    if isinstance(submission.computed_values_json, dict):
        for k, v in submission.computed_values_json.items():
            if isinstance(v, (dict, list)):
                continue
            raw[k] = v

    raw.setdefault("form_number", submission.form.number)
    raw.setdefault("form_title", submission.form.title)
    raw.setdefault("submission_number", submission.number)
    raw.setdefault("submitted_at", submission.submitted_at.isoformat() if submission.submitted_at else "")
    raw.setdefault("submitter_name", submission.submitter_name or "")
    raw.setdefault("submitter_email", submission.submitter_email or "")
    raw.setdefault("submission_channel", submission.get_submission_channel_display())

    merged = {k: apply_transform(v, "none") for k, v in raw.items()}
    field_mapping = rule.field_mapping_json if rule else None
    if isinstance(field_mapping, dict):
        for token, spec in field_mapping.items():
            if isinstance(spec, str):
                merged[token] = apply_transform(raw.get(spec), "none")
            elif isinstance(spec, dict):
                source_key = spec.get("field_key") or spec.get("field") or token
                transform = str(spec.get("transform") or "none")
                default_val = spec.get("default", "")
                if transform not in SAFE_TRANSFORMS:
                    transform = "none"
                merged[token] = apply_transform(raw.get(source_key), transform, default_val)
    elif isinstance(field_mapping, list):
        for item in field_mapping:
            if not isinstance(item, dict):
                continue
            token = item.get("token")
            source_key = item.get("field_key") or token
            transform = str(item.get("transform") or "none")
            default_val = item.get("default", "")
            if token:
                if transform not in SAFE_TRANSFORMS:
                    transform = "none"
                merged[token] = apply_transform(raw.get(source_key), transform, default_val)
    return merged


def _build_default_summary(submission, output_format):
    """Fallback document body when a FormDocumentRule has no linked DocumentTemplate."""
    data = submission.response_data_json if isinstance(submission.response_data_json, dict) else {}
    if output_format == "json_snapshot":
        return json.dumps(
            {
                "form_number": submission.form.number,
                "form_title": submission.form.title,
                "submission_number": submission.number,
                "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
                "responses": data,
                "computed": submission.computed_values_json,
            },
            indent=2,
            sort_keys=True,
            default=str,
        )
    if output_format == "html":
        rows = "".join(
            f"<tr><th>{escape(str(k))}</th><td>{escape(apply_transform(v, 'none'))}</td></tr>"
            for k, v in data.items()
        )
        return (
            f"<h1>{escape(submission.form.title)}</h1>"
            f"<p>Submission: {escape(submission.number)}</p>"
            f"<table><tbody>{rows}</tbody></table>"
        )
    if output_format == "markdown":
        lines = [f"# {submission.form.title}", f"Submission: {submission.number}", ""]
        for k, v in data.items():
            lines.append(f"- **{k}**: {apply_transform(v, 'none')}")
        return "\n".join(lines)
    lines = [submission.form.title, f"Submission: {submission.number}", ""]
    for k, v in data.items():
        lines.append(f"{k}: {apply_transform(v, 'none')}")
    return "\n".join(lines)


def assemble_document_content(rule, submission, *, preloaded_sections=None):
    """Assemble safe merged document content & conditional TemplateSection clauses (NO SSTI)."""
    from apps.documents.models.DocumentAuthoring.TemplateSections import TemplateSection

    merge_values = build_merge_values(rule, submission)
    output_format = rule.output_format or "html"
    title = render_template_tokens(
        rule.title_pattern or "{{form_title}} - {{submission_number}}",
        merge_values,
        output_format="plain_text",
    )[:255]

    data = submission.response_data_json if isinstance(submission.response_data_json, dict) else {}
    included_sections = []
    skipped_sections = []

    if output_format == "json_snapshot":
        content = json.dumps(
            {
                "title": title,
                "form_number": submission.form.number,
                "submission_number": submission.number,
                "merged_tokens": merge_values,
                "responses": data,
            },
            indent=2,
            sort_keys=True,
            default=str,
        )
        return {
            "title": title,
            "content": content,
            "output_format": output_format,
            "included_sections": included_sections,
            "skipped_sections": skipped_sections,
            "merge_values": merge_values,
        }

    parts = []
    if rule.template_id and rule.template.tenant_id == rule.tenant_id:
        body_tpl = rule.template.content or ""
        if output_format == "html":
            body_tpl = _sanitize_html_fragment(body_tpl)
        parts.append(render_template_tokens(body_tpl, merge_values, output_format=output_format))
        if preloaded_sections is not None:
            sections = preloaded_sections.get(rule.template_id, [])
        else:
            sections = list(
                TemplateSection.objects.filter(tenant=rule.tenant, template=rule.template).order_by("order", "id")
            )
        cond_map = {}
        if isinstance(rule.conditional_sections_json, dict):
            cond_map = {str(k): v for k, v in rule.conditional_sections_json.items()}
        elif isinstance(rule.conditional_sections_json, list):
            for entry in rule.conditional_sections_json:
                if isinstance(entry, dict) and entry.get("section_id") is not None:
                    cond_map[str(entry["section_id"])] = entry

        for sec in sections:
            cond = cond_map.get(str(sec.pk))
            if sec.is_mandatory or cond is None or evaluate_conditions(cond, data):
                included_sections.append(sec.title)
                sec_tpl = _sanitize_html_fragment(sec.content or "") if output_format == "html" else (sec.content or "")
                sec_body = render_template_tokens(sec_tpl, merge_values, output_format=output_format)
                if output_format == "html":
                    parts.append(f"<section><h2>{escape(sec.title)}</h2>{sec_body}</section>")
                elif output_format == "markdown":
                    parts.append(f"\n## {sec.title}\n{sec_body}")
                else:
                    parts.append(f"\n{sec.title}\n{sec_body}")
            else:
                skipped_sections.append(sec.title)
        content = "\n".join(parts)
    else:
        content = _build_default_summary(submission, output_format)

    return {
        "title": title,
        "content": content,
        "output_format": output_format,
        "included_sections": included_sections,
        "skipped_sections": skipped_sections,
        "merge_values": merge_values,
    }


def _map_draft_doc_type(doc_type):
    from apps.documents.models.DocumentAuthoring.DocumentDrafts import DOCUMENT_TYPE_CHOICES

    allowed = {choice[0] for choice in DOCUMENT_TYPE_CHOICES}
    return doc_type if doc_type in allowed else "other"


def _map_draft_content_format(output_format):
    from apps.documents.models.DocumentAuthoring.DocumentDrafts import CONTENT_FORMAT_CHOICES

    allowed = {choice[0] for choice in CONTENT_FORMAT_CHOICES}
    if output_format in allowed:
        return output_format
    if output_format == "json_snapshot":
        return "plain_text"
    return "html"


def _populate_metadata_for_doc(rule, submission, document, version, actor):
    from apps.documents.models.MetadataIndexing.DocumentMetadataValues import DocumentMetadataValue

    mapping = rule.metadata_mapping_json if isinstance(rule.metadata_mapping_json, dict) else {}
    if not mapping:
        return 0
    data = submission.response_data_json if isinstance(submission.response_data_json, dict) else {}
    entries = []
    for schema_key, form_key in mapping.items():
        if not schema_key or not isinstance(form_key, str):
            continue
        raw_val = data.get(form_key)
        if raw_val is None or raw_val == "":
            continue
        entries.append((str(schema_key)[:100], apply_transform(raw_val, "none")[:2000]))
    if not entries:
        return 0

    field_names = [fn for fn, _ in entries]
    if version is not None:
        existing_qs = DocumentMetadataValue.objects.filter(
            tenant=rule.tenant,
            document=document,
            version=version,
            field_name__in=field_names,
        )
    else:
        existing_qs = DocumentMetadataValue.objects.filter(
            tenant=rule.tenant,
            document=document,
            version__isnull=True,
            field_name__in=field_names,
        )
    existing_map = {row.field_name: row for row in existing_qs}

    schema_obj = (
        rule.metadata_schema
        if rule.metadata_schema_id and rule.metadata_schema.tenant_id == rule.tenant_id
        else None
    )
    actor_obj = actor if actor and getattr(actor, "is_authenticated", False) else None
    to_update = []
    created_or_updated = 0
    for fn, val_text in entries:
        label = fn.replace("_", " ").title()[:150]
        if fn in existing_map:
            row = existing_map[fn]
            row.schema = schema_obj
            row.field_label = label
            row.data_type = "text"
            row.value_text = val_text
            row.source = "template_inherited"
            row.validation_status = "valid"
            row.updated_by = actor_obj
            to_update.append(row)
        else:
            DocumentMetadataValue.objects.create(
                tenant=rule.tenant,
                document=document,
                version=version,
                field_name=fn,
                schema=schema_obj,
                field_label=label,
                data_type="text",
                value_text=val_text,
                source="template_inherited",
                validation_status="valid",
                updated_by=actor_obj,
            )
        created_or_updated += 1
    if to_update:
        DocumentMetadataValue.objects.bulk_update(
            to_update,
            ["schema", "field_label", "data_type", "value_text", "source", "validation_status", "updated_by"],
        )
    return created_or_updated


def run_document_rule(rule, submission, *, actor=None, request=None, preloaded_sections=None):
    """Execute one FormDocumentRule safely inside transaction.atomic(). Honest: no PDF/DOCX binary."""
    from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
    from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
    from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
    from apps.documents.models.VersionControl.Documents import Document
    from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
    from apps.documents.models.WorkflowAutomation.DocumentProcessInstances import DocumentProcessInstance
    from apps.documents.services._ef_audit import record_form_audit

    if rule.tenant_id != submission.tenant_id or rule.form_id != submission.form_id:
        return {"ok": False, "skipped": True, "reason": "Rule tenant/form mismatch."}
    data = submission.response_data_json if isinstance(submission.response_data_json, dict) else {}
    if rule.condition_json and not evaluate_conditions(rule.condition_json, data):
        return {"ok": True, "skipped": True, "reason": "Condition not matched."}

    acting_user = actor if actor and getattr(actor, "is_authenticated", False) else None
    fallback_owner = acting_user or submission.form.owner
    if fallback_owner is None:
        return {"ok": False, "skipped": True, "reason": "No owner available for generated artifact."}

    tenant = submission.tenant
    assembled = assemble_document_content(rule, submission, preloaded_sections=preloaded_sections)
    ext_map = {"html": "html", "markdown": "md", "plain_text": "txt", "json_snapshot": "json"}
    mime_map = {
        "html": "text/html",
        "markdown": "text/markdown",
        "plain_text": "text/plain",
        "json_snapshot": "application/json",
    }
    ext = ext_map.get(assembled["output_format"], "txt")
    mime = mime_map.get(assembled["output_format"], "text/plain")
    content_bytes = assembled["content"].encode("utf-8")
    content_sha = hashlib.sha256(content_bytes).hexdigest()

    draft = None
    document = None
    version = None
    metadata_count = 0
    record_decl = None
    approval_wf = None
    process_inst = None
    sub_update_fields = []

    with transaction.atomic():
        if rule.output_mode == "create_draft":
            draft = DocumentDraft.objects.create(
                tenant=tenant,
                title=assembled["title"],
                document_type=_map_draft_doc_type(rule.target_document_type),
                template=rule.template if rule.template_id and rule.template.tenant_id == rule.tenant_id else None,
                status="draft",
                content=assembled["content"],
                content_format=_map_draft_content_format(assembled["output_format"]),
                author=fallback_owner,
                department=submission.form.department,
                related_party=submission.submitter_party,
            )
            submission.generated_draft = draft
            sub_update_fields.append("generated_draft")

        elif rule.output_mode == "create_document":
            tags = render_template_tokens(
                rule.naming_tags_pattern or "",
                assembled["merge_values"],
                output_format="plain_text",
            )[:500]
            base_slug = slugify(assembled["title"])[:220] or f"form-{submission.number.lower()}"
            document = Document.objects.create(
                tenant=tenant,
                title=assembled["title"],
                slug=f"{base_slug}-{submission.number.lower()}"[:255],
                description=f"Generated from {submission.form.number} / {submission.number} via {rule.number}.",
                document_type=rule.target_document_type or "general",
                classification=rule.target_classification or "internal",
                status="draft",
                owner=fallback_owner,
                department=submission.form.department,
                tags=tags,
            )
            safe_fname = f"{uuid.uuid4().hex}-{submission.number}.{ext}"
            version = DocumentVersion(
                tenant=tenant,
                document=document,
                version_label="1.0",
                major_number=1,
                minor_number=0,
                patch_number=0,
                version_type="major",
                file_name=safe_fname,
                file_size=len(content_bytes),
                file_hash=content_sha,
                mime_type=mime,
                change_summary=f"Generated by rule {rule.number} from submission {submission.number}.",
                extracted_text=assembled["content"][:50000],
                is_official=False,
                status="draft",
                author=fallback_owner,
            )
            version.file.save(safe_fname, ContentFile(content_bytes), save=False)
            version.save()
            submission.generated_document = document
            submission.generated_version = version
            sub_update_fields.extend(["generated_document", "generated_version"])

        elif rule.output_mode == "create_version":
            target_doc_ref = (
                submission.generated_document
                if submission.generated_document_id and submission.generated_document.tenant_id == rule.tenant_id
                else (
                    rule.target_document
                    if rule.target_document_id and rule.target_document.tenant_id == rule.tenant_id
                    else None
                )
            )
            if not target_doc_ref:
                return {"ok": False, "skipped": True, "reason": "No target document configured for create_version."}
            target_doc = Document.objects.select_for_update().get(pk=target_doc_ref.pk, tenant=tenant)
            latest = target_doc.versions.filter(tenant=tenant).order_by("-major_number", "-minor_number", "-patch_number", "-id").first()
            major = latest.major_number if latest else 1
            minor = (latest.minor_number + 1) if latest else 0
            label = f"{major}.{minor}"
            safe_fname = f"{uuid.uuid4().hex}-{submission.number}-v{label}.{ext}"
            version = DocumentVersion(
                tenant=tenant,
                document=target_doc,
                version_label=label,
                major_number=major,
                minor_number=minor,
                patch_number=0,
                version_type="minor",
                file_name=safe_fname,
                file_size=len(content_bytes),
                file_hash=content_sha,
                mime_type=mime,
                change_summary=f"Appended by rule {rule.number} from submission {submission.number}.",
                extracted_text=assembled["content"][:50000],
                is_official=False,
                status="draft",
                author=fallback_owner,
            )
            version.file.save(safe_fname, ContentFile(content_bytes), save=False)
            version.save()
            document = target_doc
            submission.generated_document = target_doc
            submission.generated_version = version
            sub_update_fields.extend(["generated_document", "generated_version"])

        elif rule.output_mode == "populate_metadata_only":
            document = (
                submission.generated_document
                if submission.generated_document_id and submission.generated_document.tenant_id == rule.tenant_id
                else (
                    rule.target_document
                    if rule.target_document_id and rule.target_document.tenant_id == rule.tenant_id
                    else None
                )
            )
            if not document:
                return {"ok": False, "skipped": True, "reason": "No target document available for populate_metadata_only."}

        if document is not None:
            metadata_count = _populate_metadata_for_doc(rule, submission, document, version, acting_user)

            if rule.auto_declare_record and rule.retention_schedule_id and rule.retention_schedule.tenant_id == rule.tenant_id:
                record_decl = RecordDeclaration.objects.create(
                    tenant=tenant,
                    document=document,
                    version=version,
                    retention_schedule=rule.retention_schedule,
                    declared_by=fallback_owner,
                    declaration_mode="automatic_rule",
                    version_hash_snapshot=content_sha,
                    notes=f"Auto-declared from form rule {rule.number} / submission {submission.number}.",
                )
                submission.record_declaration = record_decl
                sub_update_fields.append("record_declaration")

            if rule.auto_start_approval:
                approval_wf = DocumentApprovalWorkflow.objects.create(
                    tenant=tenant,
                    document=document,
                    version=version,
                    title=f"Form Approval: {assembled['title']}"[:255],
                    workflow_type="sequential",
                    status="pending",
                    initiator=fallback_owner,
                    department=submission.form.department,
                )
                submission.approval_workflow = approval_wf
                sub_update_fields.append("approval_workflow")

            if rule.auto_start_process and rule.process_definition_id and rule.process_definition.tenant_id == rule.tenant_id:
                process_inst = DocumentProcessInstance.objects.create(
                    tenant=tenant,
                    process_definition=rule.process_definition,
                    document=document,
                    version=version,
                    approval_workflow=approval_wf,
                    department=submission.form.department,
                    initiated_by=fallback_owner,
                    status="queued",
                )
                submission.process_instance = process_inst
                sub_update_fields.append("process_instance")

        if sub_update_fields:
            deduped_fields = list(dict.fromkeys(sub_update_fields))
            deduped_fields.append("updated_at")
            submission.save(update_fields=deduped_fields)

        record_form_audit(
            request,
            tenant=tenant,
            document=document,
            version=version,
            action_type="form_doc_generated",
            actor_override=acting_user,
            fallback_email=submission.submitter_email,
            details={
                "rule_number": rule.number,
                "submission_number": submission.number,
                "output_mode": rule.output_mode,
                "output_format": rule.output_format,
                "draft_number": draft.number if draft else None,
                "metadata_count": metadata_count,
                "record_declaration": record_decl.number if record_decl else None,
            },
        )

    return {
        "ok": True,
        "skipped": False,
        "reason": "",
        "draft": draft,
        "document": document,
        "version": version,
        "metadata_created": metadata_count,
        "record_declaration": record_decl,
        "approval_workflow": approval_wf,
        "process_instance": process_inst,
    }


def preload_template_sections(tenant, rules):
    """Batch-fetch TemplateSection rows for all templates referenced by a list of rules."""
    from apps.documents.models.DocumentAuthoring.TemplateSections import TemplateSection

    template_ids = {r.template_id for r in rules if r.template_id and r.template.tenant_id == tenant.pk}
    if not template_ids:
        return {}
    grouped = {}
    for sec in (
        TemplateSection.objects.filter(tenant=tenant, template_id__in=template_ids)
        .order_by("template_id", "order", "id")
    ):
        grouped.setdefault(sec.template_id, []).append(sec)
    return grouped


def run_matching_document_rules(submission, trigger_event, *, trigger_events=None, actor=None, request=None):
    """Run all active FormDocumentRules matching trigger_event(s) ordered by priority."""
    from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule

    qs = FormDocumentRule.objects.filter(
        tenant=submission.tenant,
        form=submission.form,
        is_active=True,
    )
    if trigger_events is not None:
        qs = qs.filter(trigger_event__in=list(trigger_events))
    else:
        qs = qs.filter(trigger_event=trigger_event)

    rules = list(
        qs.select_related(
            "template",
            "target_folder",
            "target_document",
            "metadata_schema",
            "retention_schedule",
            "process_definition",
        ).order_by("priority", "id")
    )
    if not rules:
        return []
    sections_by_tpl = preload_template_sections(submission.tenant, rules)
    return [
        run_document_rule(rule, submission, actor=actor, request=request, preloaded_sections=sections_by_tpl)
        for rule in rules
    ]


def is_submission_step_overdue(submission, step, now=None):
    """Read-time SLA check only (honest: no background SLA daemon)."""
    if not step or not step.sla_hours or submission.status not in ("pending_approval", "changes_requested"):
        return False
    ref_time = submission.submitted_at or submission.created_at
    if isinstance(submission.step_history_json, list):
        for entry in reversed(submission.step_history_json):
            if isinstance(entry, dict) and entry.get("entered_at"):
                try:
                    ref_time = datetime.fromisoformat(str(entry["entered_at"]).replace("Z", "+00:00"))
                    break
                except ValueError:
                    pass
    if ref_time is None:
        return False
    if timezone.is_naive(ref_time):
        ref_time = timezone.make_aware(ref_time, dt_timezone.utc)
    current = now or timezone.now()
    return current > ref_time + timedelta(hours=int(step.sla_hours))


def compute_form_analytics(tenant, *, form=None, date_from=None, date_to=None):
    """Compute submission volumes, completion rates, drop-off, and response times (NULL != 0)."""
    from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
    from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import ElectronicFormSubmission

    form_qs = ElectronicForm.objects.filter(tenant=tenant)
    sub_qs = ElectronicFormSubmission.objects.filter(tenant=tenant)
    if form is not None:
        form_qs = form_qs.filter(pk=form.pk)
        sub_qs = sub_qs.filter(form=form)

    tz = timezone.get_current_timezone()
    is_date_filtered = date_from is not None or date_to is not None
    if date_from is not None:
        start_dt = timezone.make_aware(datetime.combine(date_from, time.min), tz)
        sub_qs = sub_qs.filter(created_at__gte=start_dt)
    if date_to is not None:
        end_dt = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz)
        sub_qs = sub_qs.filter(created_at__lt=end_dt)

    form_rows = list(form_qs.only("id", "view_count", "start_count", "submission_count"))
    total_views = sum(f.view_count for f in form_rows)
    total_starts = sum(f.start_count for f in form_rows)

    agg = sub_qs.aggregate(
        total_count=Count("id"),
        avg_seconds=Avg("completion_seconds", filter=Q(completion_seconds__isnull=False)),
        min_seconds=Min("completion_seconds", filter=Q(completion_seconds__isnull=False)),
        max_seconds=Max("completion_seconds", filter=Q(completion_seconds__isnull=False)),
        avg_completion_pct=Avg("field_completion_pct", filter=Q(field_completion_pct__isnull=False)),
        completed_count=Count("id", filter=Q(status__in=["approved", "completed"])),
        draft_count=Count("id", filter=Q(status="draft")),
        submitted_count=Count("id", filter=~Q(status__in=["draft", "spam", "withdrawn"])),
    )
    total_recorded_submissions = agg["total_count"] or 0

    status_counts = {
        row["status"]: row["c"]
        for row in sub_qs.values("status").annotate(c=Count("id"))
    }
    channel_counts = {
        row["submission_channel"]: row["c"]
        for row in sub_qs.values("submission_channel").annotate(c=Count("id"))
    }
    dropoff_counts = {
        row["last_field_interacted"]: row["c"]
        for row in sub_qs.filter(status="draft")
        .exclude(last_field_interacted="")
        .values("last_field_interacted")
        .annotate(c=Count("id"))
    }
    trend_rows = [
        {"date": row["day"].isoformat(), "count": row["c"]}
        for row in (
            sub_qs.annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(c=Count("id"))
            .order_by("-day")[:30]
        )
        if row["day"] is not None
    ]
    trend_rows.reverse()

    # Pull bounded subset strictly for median & per-field completion analysis
    recent_subs = list(
        sub_qs.only(
            "id",
            "schema_snapshot_json",
            "response_data_json",
            "computed_values_json",
            "completion_seconds",
        ).order_by("-created_at")[:500]
    )

    durations = [s.completion_seconds for s in recent_subs if s.completion_seconds is not None]
    median_seconds = round(float(statistics.median(durations)), 1) if durations else None

    field_stats = {}
    for s in recent_subs:
        snapshot_fields = extract_fields_list(s.schema_snapshot_json)
        skipped = set()
        if isinstance(s.computed_values_json, dict) and isinstance(s.computed_values_json.get("skipped_fields"), list):
            skipped = set(s.computed_values_json["skipped_fields"])
        resp = s.response_data_json if isinstance(s.response_data_json, dict) else {}
        for f in snapshot_fields:
            fkey = f.get("key")
            ftype = f.get("type", "short_text")
            if not fkey or ftype in NON_INPUT_FIELD_TYPES or fkey in skipped:
                continue
            bucket = field_stats.setdefault(fkey, {"key": fkey, "label": f.get("label", fkey), "eligible": 0, "answered": 0})
            bucket["eligible"] += 1
            if _is_answered(resp.get(fkey)):
                bucket["answered"] += 1

    field_completion_rows = []
    for bucket in field_stats.values():
        rate = round((bucket["answered"] / bucket["eligible"]) * 100, 1) if bucket["eligible"] > 0 else None
        field_completion_rows.append(
            {
                "key": bucket["key"],
                "label": bucket["label"],
                "eligible": bucket["eligible"],
                "answered": bucket["answered"],
                "completion_pct": rate,
            }
        )
    field_completion_rows.sort(key=lambda r: (r["completion_pct"] is None, r["completion_pct"] or 0))

    dropoff_rows = [
        {"field": k, "count": v}
        for k, v in sorted(dropoff_counts.items(), key=lambda pair: -pair[1])
    ]
    status_label_map = dict(ElectronicFormSubmission.STATUS_CHOICES)
    channel_label_map = dict(ElectronicFormSubmission.CHANNEL_CHOICES)
    status_rows = [
        {"code": k, "label": status_label_map.get(k, k), "count": v, "badge": ElectronicFormSubmission.STATUS_CSS.get(k, "badge-slate")}
        for k, v in sorted(status_counts.items(), key=lambda pair: -pair[1])
    ]
    channel_rows = [
        {"code": k, "label": channel_label_map.get(k, k), "count": v, "badge": ElectronicFormSubmission.CHANNEL_CSS.get(k, "badge-slate")}
        for k, v in sorted(channel_counts.items(), key=lambda pair: -pair[1])
    ]

    # Avoid dividing date-filtered submissions by all-time start_count (NULL != fabricated ratio).
    conversion_pct = (
        round(((agg["submitted_count"] or 0) / total_starts) * 100, 1)
        if (total_starts > 0 and not is_date_filtered)
        else None
    )

    return {
        "total_forms": len(form_rows),
        "total_views": total_views,
        "total_starts": total_starts,
        "total_submissions": total_recorded_submissions,
        "submitted_count": agg["submitted_count"] or 0,
        "draft_count": agg["draft_count"] or 0,
        "completed_count": agg["completed_count"] or 0,
        "conversion_pct": conversion_pct,
        "conversion_suppressed_by_date": bool(is_date_filtered and total_starts > 0),
        "avg_completion_seconds": round(float(agg["avg_seconds"]), 1) if agg["avg_seconds"] is not None else None,
        "median_completion_seconds": median_seconds,
        "min_completion_seconds": agg["min_seconds"],
        "max_completion_seconds": agg["max_seconds"],
        "avg_field_completion_pct": round(float(agg["avg_completion_pct"]), 1) if agg["avg_completion_pct"] is not None else None,
        "sampled_count": len(recent_subs),
        "sample_capped": total_recorded_submissions > 500,
        "status_rows": status_rows,
        "channel_rows": channel_rows,
        "field_completion_rows": field_completion_rows,
        "dropoff_rows": dropoff_rows,
        "trend_rows": trend_rows,
    }
