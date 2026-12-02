from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.action_plan import build_action_plan
from app.features.casework.domain.field_schemas import normalize_instant
from app.features.casework.domain.normalization import (
    bank_account_identity,
    mask_phone,
    mask_url,
)
from app.features.casework.domain.records import (
    ActionItem,
    CaseEntityLink,
    ExtractedField,
    Transaction,
)
from app.features.casework.domain.states import (
    ActionStatus,
    Direction,
    EntityRole,
    EntityType,
    FieldStatus,
    LinkSource,
)
from app.features.casework.domain.timeline import Totals


@dataclass(frozen=True, slots=True)
class IncidentFacts:
    summary: str | None
    started_at: datetime | None


def confirmed_fields(fields: Sequence[ExtractedField]) -> list[ExtractedField]:
    return [field for field in fields if field.status is FieldStatus.CONFIRMED]


def confirmed_transactions(transactions: Sequence[Transaction]) -> list[Transaction]:
    return [transaction for transaction in transactions if transaction.is_confirmed]


def incident_facts(
    fields: Sequence[ExtractedField],
    transactions: Sequence[Transaction],
) -> IncidentFacts:
    values = {field.field_key: field.confirmed_value for field in confirmed_fields(fields)}
    summary = values.get("incident.summary")
    started = values.get("incident.started_at")
    if started is not None:
        return IncidentFacts(summary, normalize_instant(started))
    outgoing = [
        item.occurred_at
        for item in confirmed_transactions(transactions)
        if item.direction is Direction.OUTGOING
    ]
    return IncidentFacts(summary, min(outgoing) if outgoing else None)


async def sync_entity_links(
    runtime: Runtime,
    repos: Repositories,
    case_id: UUID,
    fields: Sequence[ExtractedField],
    transactions: Sequence[Transaction],
) -> list[CaseEntityLink]:
    links: dict[tuple[UUID, EntityRole], CaseEntityLink] = {}

    def add(entity_id: UUID, role: EntityRole, source: LinkSource, seen_at: datetime | None) -> None:
        key = (entity_id, role)
        known = links.get(key)
        earlier = seen_at is not None and (known is None or known.first_seen_at is None or seen_at < known.first_seen_at)
        if known is None or earlier:
            links[key] = CaseEntityLink(case_id, entity_id, role, source, seen_at)

    for transaction in confirmed_transactions(transactions):
        if transaction.counterparty_entity_id is not None:
            role = EntityRole.RECIPIENT if transaction.direction is Direction.OUTGOING else EntityRole.SENDER
            add(transaction.counterparty_entity_id, role, LinkSource.TRANSACTION, transaction.occurred_at)
    for field in confirmed_fields(fields):
        value = field.confirmed_value
        if field.field_key == "recipient.account_number":
            identity = bank_account_identity(value["account_number"], value["bank_code"])
            entity = await repos.entities.upsert(
                EntityType.BANK_ACCOUNT,
                runtime.fingerprint(identity.normalized),
                identity.masked,
            )
            add(entity.id, EntityRole.RECIPIENT, LinkSource.CONFIRMED_FIELD, None)
        elif field.field_key == "contact.phone":
            entity = await repos.entities.upsert(EntityType.PHONE, runtime.fingerprint(value), mask_phone(value))
            add(entity.id, EntityRole.CONTACT, LinkSource.CONFIRMED_FIELD, None)
        elif field.field_key == "contact.url":
            entity = await repos.entities.upsert(EntityType.URL, runtime.fingerprint(value), mask_url(value))
            add(entity.id, EntityRole.CONTACT, LinkSource.CONFIRMED_FIELD, None)
    ordered = list(links.values())
    await repos.entities.replace_links(case_id, ordered)
    return ordered


async def sync_action_plan(
    runtime: Runtime,
    repos: Repositories,
    case_id: UUID,
    totals: Totals,
    transactions: Sequence[Transaction],
    links: Sequence[CaseEntityLink],
) -> list[ActionItem]:
    now = runtime.now()
    drafts = build_action_plan(
        loss_vnd=totals.loss_vnd,
        outgoing_count=sum(
            1 for item in confirmed_transactions(transactions) if item.direction is Direction.OUTGOING
        ),
        has_contact_entities=any(link.role is EntityRole.CONTACT for link in links),
    )
    existing = await repos.action_items.list(case_id)
    wanted = {draft.rule_code for draft in drafts}
    known = {item.rule_code for item in existing}
    obsolete = [
        item.id
        for item in existing
        if item.rule_code not in wanted and item.status is ActionStatus.PENDING
    ]
    if obsolete:
        await repos.action_items.delete_many(obsolete)
    await repos.action_items.add_many(
        [
            ActionItem(
                id=runtime.new_id(),
                case_id=case_id,
                rule_code=draft.rule_code,
                title=draft.title,
                instructions=draft.instructions,
                priority=draft.priority,
                due_at=None,
                status=ActionStatus.PENDING,
                completed_at=None,
                created_at=now,
                updated_at=now,
                version=1,
            )
            for draft in drafts
            if draft.rule_code not in known
        ]
    )
    return await repos.action_items.list(case_id)
