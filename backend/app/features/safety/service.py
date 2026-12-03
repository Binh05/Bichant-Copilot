import logging
from collections.abc import Iterable
from datetime import datetime
from typing import Final

from fastapi import UploadFile
from giovang_agent import knowledge
from giovang_agent.checker import MISTAKEN_TRANSFER_CARDS, MISTAKEN_TRANSFER_GUIDANCE
from giovang_agent.checker import check_message as agent_check_message
from giovang_agent.llm import LLMError
from giovang_agent.reader import CaseImage
from giovang_agent.schemas import VN_TZ, ScamSignal, ScamVerdict, SourceRef
from giovang_agent.tools import build_plan

from app.core.exceptions import AppException, ErrorCode
from app.features.safety import rules
from app.features.safety.schemas import (
    ChecklistData,
    ChecklistItem,
    ChecklistScenario,
    ScamCheckRequest,
    ScamCheckResult,
    SourceRefData,
)
from app.platform.llm.runner import checker_budget, checker_client, run_blocking

logger = logging.getLogger("app.features.safety")

TOP_PRIORITY: Final = 100
LIBRARY_RULES_SOURCE: Final = "rules"
RULES_FALLBACK_LOG: Final = "Message check used library rules because no model answered"
MAX_IMAGE_BYTES: Final = 5 * 1024 * 1024
MESSAGE_IMAGE_ID: Final = "message"
IMAGE_SIGNATURES: Final = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))


def source_data(refs: Iterable[SourceRef]) -> list[SourceRefData]:
    return [SourceRefData.model_validate(ref.model_dump()) for ref in refs]


def build_checklist(scenario: ChecklistScenario | None) -> ChecklistData:
    if scenario == "wrong_transfer":
        sources = source_data(knowledge.source_refs(MISTAKEN_TRANSFER_CARDS))
        return ChecklistData(
            items=[
                ChecklistItem(
                    code=f"WRONG_TRANSFER_{number}",
                    priority=TOP_PRIORITY - number,
                    title=step,
                    instructions="",
                    sources=sources,
                )
                for number, step in enumerate(MISTAKEN_TRANSFER_GUIDANCE, start=1)
            ]
        )
    plan = build_plan([], now=datetime.now(VN_TZ))
    return ChecklistData(
        items=[
            ChecklistItem(
                code=item.code,
                priority=TOP_PRIORITY - index,
                title=item.title,
                instructions=item.detail,
                sources=source_data(item.sources),
            )
            for index, item in enumerate(plan)
        ]
    )


def agent_verdict(*, text: str | None = None, image: CaseImage | None = None) -> ScamVerdict:
    try:
        budget = checker_budget()
    except LLMError:
        return agent_check_message(None, text=text, image=image)
    return agent_check_message(checker_client(), text=text, image=image, budget=budget)


def matched_patterns(verdict: ScamVerdict) -> list[rules.ScamPattern]:
    patterns = [
        rules.AGENT_PATTERNS[category.value]
        for category in verdict.categories
        if category.value in rules.AGENT_PATTERNS
    ]
    if ScamSignal.URGENCY_PRESSURE in verdict.signals:
        patterns.append(rules.ScamPattern.URGENCY_PRESSURE)
    return list(dict.fromkeys(patterns))


def scam_check_result(verdict: ScamVerdict) -> ScamCheckResult:
    categories = [category.value for category in verdict.categories]
    result = ScamCheckResult(
        risk_level=verdict.risk.value,
        matched_patterns=matched_patterns(verdict),
        reasons=[rules.CATEGORY_TEXT[category] for category in categories if category in rules.CATEGORY_TEXT],
        recommended_actions=[verdict.advice] if verdict.advice else [],
        wrong_transfer_guidance="\n".join(verdict.guidance) or None,
        disclaimer=rules.NO_MATCH_DISCLAIMER if verdict.risk.value == "low" else rules.MATCHED_DISCLAIMER,
        advice=verdict.advice,
        categories=categories,
        guidance=list(verdict.guidance),
        sources=source_data(verdict.sources),
        checked_by="rules" if verdict.source == LIBRARY_RULES_SOURCE else "ai",
    )
    if result.checked_by == "rules":
        logger.warning(RULES_FALLBACK_LOG, extra={"checked_by": result.checked_by, "risk_level": result.risk_level})
    return result


async def check_message(request: ScamCheckRequest) -> ScamCheckResult:
    return scam_check_result(await run_blocking(agent_verdict, text=request.content))


def image_mime(data: bytes) -> str:
    for signature, mime in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    raise AppException(ErrorCode.UNSUPPORTED_MEDIA_TYPE)


async def check_image(upload: UploadFile) -> ScamCheckResult:
    data = await upload.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise AppException(ErrorCode.FILE_TOO_LARGE)
    image = CaseImage(image_id=MESSAGE_IMAGE_ID, data=data, mime=image_mime(data))
    try:
        verdict = await run_blocking(agent_verdict, image=image)
    except ValueError as exc:
        raise AppException(ErrorCode.UNSUPPORTED_MEDIA_TYPE) from exc
    return scam_check_result(verdict)
