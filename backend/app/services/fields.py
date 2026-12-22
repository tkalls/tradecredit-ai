"""An application's fields by name: what each is called, what it says now, which need a person.

The officer's actions and the review desk both ask these questions, so they're answered once here.
"""

import re
from collections.abc import Iterable

from app.domain.decision import Correction
from app.domain.extraction import ExtractedApplication
from app.domain.facts import Fact, facts_from, read_correction
from app.domain.ports import ExtractionRecord
from app.services.extract import PASSING

LABELS = {
    "applicant_name": "Applicant",
    "tax_id": "Tax ID",
    "registration_number": "Registration number",
    "supplier_name": "Supplier",
    "supplier_country": "Supplier country",
    "invoice_total": "Invoice total",
    "requested_amount": "Amount requested",
    "registration_date": "Date of registration",
    "monthly_inflows": "Bank inflow",
    "operating_income": "Operating income",
    "annual_debt_service": "Annual debt service",
    "current_assets": "Current assets",
    "current_liabilities": "Current liabilities",
    "cash_margin": "Cash margin",
    "facility_type": "Facility type",
    "tenor_days": "Tenor (days)",
    "incoterm": "Delivery terms (Incoterm)",
}
_MONTH = re.compile(r"monthly_inflows\[(\d+)\]")


def field_label(name: str, month: str | None = None) -> str:
    """What a person calls this field: "Tax ID", "Bank inflow, May 2026" (or "month 1")."""
    index = _MONTH.fullmatch(name)
    if index is None:
        return LABELS.get(name, name.replace("_", " "))
    return f"{LABELS['monthly_inflows']}, {month or f'month {int(index[1]) + 1}'}"


def facts_by_name(
    record: ExtractionRecord, corrections: Iterable[Correction] = ()
) -> dict[str, Fact]:
    """Every field of this application, in schema order, with an officer's value on top.

    A month that only a check names (the statement prints it, the model missed it) is here too, as
    None, so an officer can fill it in.
    """
    read = facts_from(record.result)
    months = dict(enumerate(read.monthly_inflows))
    for check in record.checks:
        if index := _MONTH.fullmatch(check.field):
            months.setdefault(int(index[1]), None)
    facts: dict[str, Fact] = {}
    for name in ExtractedApplication.model_fields:
        if name == "monthly_inflows":
            facts |= {f"{name}[{i}]": months[i] for i in sorted(months)}
        else:
            facts[name] = getattr(read, name)
    for correction in corrections:
        facts[correction.field] = read_correction(
            correction.field, correction.value, correction.currency
        )
    return facts


def fields_to_review(record: ExtractionRecord, corrections: Iterable[Correction]) -> list[str]:
    """The fields with a failed check that no officer has confirmed or corrected yet."""
    settled = {correction.field for correction in corrections}
    failed = {check.field for check in record.checks if check.verdict not in PASSING}
    return [name for name in facts_by_name(record) if name in failed - settled]
