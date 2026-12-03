import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from giovang_agent.cluster import summarize_cluster
from giovang_agent.llm import Budget, LLMClient, LLMError, default_budget
from giovang_agent.schemas import (
    BANK_NAMES,
    Bank,
    Cluster,
    ClusterCase,
    ClusterLink,
    ClusterSummary,
    ContactKind,
)

from app.features.investigation.domain.brief import (
    BANK_ACCOUNT_TYPE,
    BriefCluster,
    BriefDraft,
    BriefLink,
    DraftRequest,
)
from app.platform.llm.runner import model_client, run_blocking

BRIEF_TIMEOUT_SECONDS: Final = 45
CLUSTER_ID_PREFIX: Final = "cl-"
MODEL_SOURCE: Final = "model"
MAX_LINK_VALUE_LENGTH: Final = 200
CONTACT_KINDS: Final = {
    BANK_ACCOUNT_TYPE: ContactKind.ACCOUNT,
    "phone": ContactKind.PHONE,
    "url": ContactKind.LINK,
}
BANKS_BY_CODE: Final = {
    **{name.upper().replace(" ", ""): bank for bank, name in BANK_NAMES.items()},
    **{bank.value: bank for bank in Bank if bank is not Bank.OTHER},
}
TEMPLATE_LOG: Final = "Component brief used the template because the model draft was not usable"
TIMEOUT_LOG: Final = "Component brief timed out, template used"

logger = logging.getLogger("app.investigation")


def brief_client() -> LLMClient:
    return model_client(BRIEF_TIMEOUT_SECONDS)


def library_bank(link: BriefLink) -> Bank | None:
    if link.entity_type != BANK_ACCOUNT_TYPE:
        return None
    code = link.masked_value.split(" ", 1)[0].upper()
    return BANKS_BY_CODE.get(code)


def library_cluster(cluster: BriefCluster) -> Cluster:
    return Cluster(
        cluster_id=CLUSTER_ID_PREFIX + cluster.anchor_case_id.hex,
        cases=[
            ClusterCase(
                case_id=item.case_id.hex,
                reported_at=item.reported_at,
                last_transfer_at=item.last_transfer_at,
                net_loss_vnd=max(item.loss_vnd, 0),
                transfer_count=item.transfer_count,
            )
            for item in cluster.cases
        ],
        links=[
            ClusterLink(
                kind=CONTACT_KINDS[link.entity_type],
                value=link.masked_value[:MAX_LINK_VALUE_LENGTH],
                bank=library_bank(link),
                case_ids=[case_id.hex for case_id in link.case_ids],
                ref=str(link.entity_id),
            )
            for link in cluster.links
            if link.entity_type in CONTACT_KINDS and link.masked_value
        ],
    )


def brief_draft(summary: ClusterSummary) -> BriefDraft:
    return BriefDraft(
        drafted_by="ai" if summary.source == MODEL_SOURCE else "template",
        paragraphs=tuple(summary.summary),
        request_paragraphs=tuple(summary.request_paragraphs),
        requests=tuple(
            DraftRequest(
                to_bank=None if request.to_bank is None else request.to_bank.value,
                paragraphs=tuple(request.paragraphs),
                entity_ids=tuple(UUID(item.ref) for item in request.identifiers if item.ref),
            )
            for request in summary.requests
        ),
    )


def template_summary(cluster: Cluster, now: datetime) -> ClusterSummary:
    summary, _ = summarize_cluster(None, cluster, now=now)
    return summary


class LibraryBriefDrafter:
    def __init__(
        self,
        client_factory: Callable[[], LLMClient | None] = brief_client,
        budget_factory: Callable[[], Budget] = default_budget,
        timeout_seconds: int = BRIEF_TIMEOUT_SECONDS,
    ) -> None:
        self._client_factory = client_factory
        self._budget_factory = budget_factory
        self._timeout_seconds = timeout_seconds

    async def draft(self, cluster: BriefCluster, now: datetime) -> BriefDraft:
        library_input = library_cluster(cluster)
        try:
            async with asyncio.timeout(self._timeout_seconds):
                summary = await run_blocking(self._summarize, library_input, now)
        except TimeoutError:
            logger.warning(TIMEOUT_LOG)
            summary = template_summary(library_input, now)
        return brief_draft(summary)

    def _summarize(self, cluster: Cluster, now: datetime) -> ClusterSummary:
        client = self._client_factory()
        if client is None:
            return template_summary(cluster, now)
        try:
            budget = self._budget_factory()
        except LLMError:
            logger.warning(TEMPLATE_LOG, extra={"reasons": "budget_unavailable"})
            return template_summary(cluster, now)
        summary, warnings = summarize_cluster(client, cluster, now=now, budget=budget)
        if summary.source != MODEL_SOURCE:
            reasons = ",".join(sorted({warning.split(":", 1)[0] for warning in warnings}))
            logger.warning(TEMPLATE_LOG, extra={"reasons": reasons})
        return summary
