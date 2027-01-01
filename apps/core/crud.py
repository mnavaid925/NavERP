"""Reusable, tenant-safe CRUD helpers shared by every foundation app.

Centralizing list/create/edit/detail/delete here fixes the recurring traps once for
all modules: search, the int-FK filter guard (L11), pagination (L9 — Paginator pages
guard prev/next), tenant scoping, and audit logging. Per-model views stay thin and
declare only their own search fields + filter spec.

Context-var contract (pinned, L7):
  * list  -> ``object_list`` + ``page_obj`` + ``q`` (+ the view's filter choices)
  * detail/edit object -> ``obj``
  * form  -> ``form`` + ``is_edit``
"""
from django.contrib import messages
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .utils import write_audit_log


def paginate(request, qs, per_page=15):
    page = Paginator(qs, per_page).get_page(request.GET.get("page"))
    # Windowed page list (1 … n-2 n-1 [n] n+1 n+2 … last); None marks an ellipsis gap.
    n, total = page.number, page.paginator.num_pages
    nums = sorted(set([1, total] + list(range(max(1, n - 2), min(total, n + 2) + 1))))
    window, prev = [], 0
    for x in nums:
        if x - prev > 1:
            window.append(None)
        window.append(x)
        prev = x
    page.window = window
    return page


def apply_search(qs, q, fields):
    if q and fields:
        cond = Q()
        for field in fields:
            cond |= Q(**{f"{field}__icontains": q})
        qs = qs.filter(cond)
    return qs


#: Largest value a signed 64-bit integer column can hold. Django range-VALIDATES an IntegerField on
#: a form, but it does not range-check a LOOKUP value: it hands the int straight to the driver, and
#: the driver is where an over-range one dies (SQLite raises ``OverflowError: Python int too large
#: to convert to SQLite INTEGER``). No row can ever have such a pk, so this is not a narrowing rule
#: — it is the same L11 guard as ``isdecimal()``, one column-width further along.
MAX_DB_INT = 9223372036854775807

#: 9223372036854775807 is 19 digits. Checked before ``int()`` so a megabyte of digits in the query
#: string costs a length test rather than an arbitrary-precision parse (and so this stays correct on
#: Python 3.11+, where ``int()`` refuses a string over 4300 digits outright).
_MAX_DB_INT_DIGITS = len(str(MAX_DB_INT))


def as_db_int(value):
    """A GET value as an int an integer column can actually hold, or ``None``.

    L11, completed: ``?vendor=abc`` and ``?vendor=²`` are refused by ``isdecimal()``, but
    ``?vendor=999999999999999999999`` passes it, converts cleanly, and then 500s inside the database
    driver. All three are the same thing — a value that is not a pk — and all three must skip the
    filter rather than raise on a URL anybody can type into the address bar.
    """
    value = (value or "").strip()
    if not value.isdecimal() or len(value) > _MAX_DB_INT_DIGITS:
        return None
    number = int(value)
    return number if number <= MAX_DB_INT else None


def _is_pk_lookup(lookup):
    """True when ``lookup`` compares against a primary key.

    Deliberately narrow. ``vendor_id`` / ``invoice_id`` / ``pk`` / ``id`` name a pk; ``year`` and
    ``is_active`` — the two non-pk int filters in the app — do not, and 0 is a perfectly good
    value for either, so neither may be caught by the zero guard in ``crud_list``.
    """
    return lookup in ("pk", "id") or lookup.endswith("_id")


def _enum_values(model, lookup):
    """The valid CHOICES values for ``lookup``, or ``None`` when the enum guard does not apply.

    Deliberately narrow — every bail-out below leaves the filter behaving exactly as it did before
    this guard existed, so the only value it can ever suppress is one that could not have matched a
    row anyway:

    * a ``__`` in the lookup — a relation hop (``vendor__status``) or a lookup suffix (``__in``,
      ``__icontains``). Resolving those correctly is a different job; out of scope.
    * a field that is not on the model, so nothing can be introspected.
    * a field with no ``choices`` — this is what leaves every BooleanField, FK and free-text
      filter untouched.
    * choices whose values are not all strings. An int-valued enum belongs on the ``is_int`` path,
      where ``as_db_int`` already guards it, and comparing a raw GET string against int choices
      would suppress every legitimate value.
    """
    if "__" in lookup:
        return None
    try:
        field = model._meta.get_field(lookup)
    except FieldDoesNotExist:
        return None
    choices = getattr(field, "choices", None)
    if not choices:
        return None
    values = {choice[0] for choice in choices}
    if not all(isinstance(value, str) for value in values):
        return None
    return values


def crud_list(request, qs, template, *, search_fields=(), filters=(), extra_context=None, per_page=15,
              scope_module=None, scope_owner_field=None):
    """``filters`` = iterable of ``(get_param, orm_lookup, is_int)`` tuples.

    ``scope_module`` opts this list into 0.6's module data scoping: pass the module slug (e.g.
    ``"crm"``) together with ``scope_owner_field`` — the ORM lookup naming the acting user on this
    model (``"owner"``, ``"assigned_to"``, ``"created_by"``, …) — and the queryset is narrowed to
    what the actor may see under the tenant's configured scope.

    Opt-in on purpose. A blanket change here would silently empty every register whose model has no
    such field, so a module asks for scoping explicitly. `apply_data_scope` is a no-op when no scope
    row exists, when the scope is disabled, or when `data_scope="all"` — i.e. until an admin
    configures something, every existing list behaves exactly as before.
    """
    if scope_module and scope_owner_field:
        from apps.core.scoping import apply_data_scope
        qs = apply_data_scope(qs, request, scope_module, scope_owner_field)
    q = request.GET.get("q", "").strip()
    qs = apply_search(qs, q, search_fields)
    for param, lookup, is_int in filters:
        val = request.GET.get(param, "").strip()
        if not val:
            continue
        if is_int:
            # isdecimal(), NOT isdigit() — the two differ exactly where it matters here. isdigit()
            # is True for Unicode category-No characters (superscripts: '²', '³'), but int() accepts
            # only category Nd, so `?vendor=²` passed this guard and then raised ValueError from
            # inside .filter() — an uncaught 500 on a value anyone can type into the address bar.
            # isdecimal() is precisely int()'s accepted set. ASCII digits are unaffected.
            #
            # as_db_int() also refuses an OVER-RANGE value: `?vendor=999999999999999999999` is all
            # decimal digits and converts fine, then raises OverflowError inside the driver. Same
            # class of bug, one step further along. (L11: never pass a non-pk to an int FK filter.)
            number = as_db_int(val)
            if number == 0 and _is_pk_lookup(lookup):
                # L11, third case: 0 is decimal AND in range, so as_db_int passes it — and it is
                # still not a pk, because an AutoField starts at 1. `?vendor=0` then narrows to
                # `.filter(vendor_id=0)`, which matches nothing and silently EMPTIES the register,
                # exactly like the junk enum above. A value that cannot be a pk is not a narrowing
                # request, so it is IGNORED. Scoped to pk lookups on purpose: a non-pk int filter
                # (`?year=0`, `?active=0`) must still filter on 0.
                continue
            if number is not None:
                qs = qs.filter(**{lookup: number})
        else:
            # Map stringified booleans so BooleanField filters work — `.filter(x="False")` would
            # otherwise coerce via bool("False") == True and silently return every row.
            mapped = {"True": True, "False": False}.get(val, val)
            # L11 completed for enums. The two PARSEABLE junk cases are already covered — an int FK
            # by as_db_int above, a BooleanField by the ValidationError below — but an unrecognised
            # CHOICES value is just a string: `.filter(status="nope")` neither raises nor narrows,
            # it matches nothing and silently EMPTIES the register for a value anyone can type into
            # the address bar (a stale bookmark, a hand-edited URL, a renamed choice). A junk enum
            # is not a narrowing request, so it is IGNORED — the contract scm's own suite already
            # asserts by name in test_security.py ("..._is_skipped_rather_than_matched",
            # "_falls_back_to_the_default_view_not_to_an_empty_page").
            choices = _enum_values(qs.model, lookup)
            if choices is not None and mapped not in choices:
                continue
            try:
                qs = qs.filter(**{lookup: mapped})
            except (ValueError, ValidationError):
                # L11: a hand-edited/bogus GET value (e.g. ?is_active=abc against a BooleanField)
                # raises inside .filter() itself — skip the filter instead of 500ing.
                continue
    page_obj = paginate(request, qs, per_page)
    ctx = {"object_list": page_obj.object_list, "page_obj": page_obj, "q": q}
    ctx.update(extra_context or {})
    return render(request, template, ctx)


def crud_create(request, *, form_class, template, success_url, extra_context=None,
                set_tenant=True, audit=True, form_kwargs=None):
    # A tenant-less user (e.g. the superuser, tenant=None) must not create orphan rows.
    if set_tenant and request.tenant is None:
        messages.error(request, "Select a tenant workspace before creating records.")
        return redirect("dashboard:home")
    if request.method == "POST":
        form_kwargs = dict(form_kwargs or {})
        form_kwargs.pop("tenant", None)
        form = form_class(request.POST, request.FILES, tenant=request.tenant, **form_kwargs)
        if form.is_valid():
            obj = form.save(commit=False)
            if set_tenant and hasattr(obj, "tenant_id"):
                obj.tenant = request.tenant
            obj.save()
            form.save_m2m()
            if audit:
                write_audit_log(request.user, obj, "create")
            messages.success(request, "Created successfully.")
            return redirect(success_url)
    else:
        form_kwargs = dict(form_kwargs or {})
        form_kwargs.pop("tenant", None)
        form = form_class(tenant=request.tenant, **form_kwargs)
    ctx = {"form": form, "is_edit": False}
    ctx.update(extra_context or {})
    return render(request, template, ctx)


def crud_edit(request, *, model, pk, form_class, template, success_url, extra_context=None,
              audit=True, form_kwargs=None, audit_redacted_fields=()):
    obj = get_object_or_404(model, pk=pk, tenant=request.tenant)
    if request.method == "POST":
        form_kwargs = dict(form_kwargs or {})
        form_kwargs.pop("tenant", None)
        form_kwargs.pop("instance", None)
        form = form_class(request.POST, request.FILES, instance=obj, tenant=request.tenant, **form_kwargs)
        if form.is_valid():
            obj = form.save()
            if audit:
                write_audit_log(request.user, obj, "update", changes=_changed(form, audit_redacted_fields))
            messages.success(request, "Updated successfully.")
            return redirect(success_url)
    else:
        form_kwargs = dict(form_kwargs or {})
        form_kwargs.pop("tenant", None)
        form_kwargs.pop("instance", None)
        form = form_class(instance=obj, tenant=request.tenant, **form_kwargs)
    ctx = {"form": form, "obj": obj, "is_edit": True}
    ctx.update(extra_context or {})
    return render(request, template, ctx)


def crud_detail(request, *, model, pk, template, extra_context=None, select_related=(),
                prefetch_related=()):
    qs = model.objects.filter(tenant=request.tenant)
    if select_related:
        qs = qs.select_related(*select_related)
    if prefetch_related:
        qs = qs.prefetch_related(*prefetch_related)
    obj = get_object_or_404(qs, pk=pk)
    ctx = {"obj": obj}
    ctx.update(extra_context or {})
    return render(request, template, ctx)


def crud_delete(request, *, model, pk, success_url, audit=True):
    # Self-defending: only mutate on POST even if a caller forgets @require_POST.
    obj = get_object_or_404(model, pk=pk, tenant=request.tenant)
    if request.method == "POST":
        if audit:
            write_audit_log(request.user, obj, "delete")
        obj.delete()
        messages.success(request, "Deleted successfully.")
    return redirect(success_url)


# Field names whose values must never be written verbatim into AuditLog.changes
# (e.g. bank/account/routing numbers, secrets). Redacted to a placeholder instead.
_SENSITIVE_AUDIT_FIELDS = frozenset({
    "bank_account", "bank_routing", "password", "token", "secret", "api_key",
    "national_id", "passport_number",
    # HRM 3.25 EmployeeBankAccount.account_number / routing_number — a self-service direct-deposit
    # account, same plaintext-for-demo sensitivity as EmployeeProfile.bank_account/bank_routing above.
    "account_number", "routing_number",
    # HRM 3.15 statutory government IDs — redact from the immutable audit trail.
    "uan_number", "pf_number", "esi_number",
    # Confidential manager-only notes (HRM 3.19 PerformanceReview.private_notes / 3.20
    # OneOnOneMeeting.manager_private_notes) — never surfaced to the subject/employee, so must not
    # be copied verbatim into AuditLog.changes either.
    "private_notes", "manager_private_notes",
    # Procurement 6.9 PunchOutEndpoint.shared_secret — a punch-out credential; any future
    # refactor onto crud_edit must redact it, never copy the plaintext into the audit trail.
    "shared_secret",
    "consent_evidence",
    "need_summary",
    "economic_buyer",
    "decision_criteria",
    "decision_process",
    "technical_requirements",
    "pain_points",
    "success_metrics",
    # Documents 13.15 ElectronicForm & ElectronicFormSubmission secrets/tokens.
    "public_token", "passcode_hash", "passcode", "resume_token_hash", "resume_token",
    "disqualification_reason",
})


def _changed(form, extra_sensitive=()):
    """Compact {field: new_value} of changed fields for the audit log.

    Sensitive fields are redacted so a plaintext account/secret never lands in the
    immutable audit trail (it would otherwise outlive any later encryption-at-rest)."""
    sensitive = _SENSITIVE_AUDIT_FIELDS | set(extra_sensitive or ())
    out = {}
    for name in getattr(form, "changed_data", []):
        if name in sensitive:
            out[name] = "***redacted***"
        else:
            out[name] = str(form.cleaned_data.get(name))[:200]
    return out
