from app.features.safety import rules
from app.features.safety.schemas import (
    ChecklistData,
    ChecklistItem,
    ChecklistScenario,
    ScamCheckRequest,
    ScamCheckResult,
)


def build_checklist(scenario: ChecklistScenario | None) -> ChecklistData:
    return ChecklistData(
        items=[
            ChecklistItem(
                code=entry.code,
                priority=entry.priority,
                title=entry.title,
                instructions=entry.instructions,
            )
            for entry in rules.checklist_entries(scenario)
        ]
    )


def check_message(request: ScamCheckRequest) -> ScamCheckResult:
    patterns = rules.detect_patterns(request.content)
    advice = [rules.PATTERN_ADVICE[pattern] for pattern in patterns]
    redirected = rules.ScamPattern.WRONG_TRANSFER_REDIRECT in patterns
    return ScamCheckResult(
        risk_level=rules.assess_risk(patterns),
        matched_patterns=list(patterns),
        reasons=[item.reason for item in advice],
        recommended_actions=list(dict.fromkeys(action for item in advice for action in item.actions)),
        wrong_transfer_guidance=rules.WRONG_TRANSFER_GUIDANCE if redirected else None,
        disclaimer=rules.MATCHED_DISCLAIMER if patterns else rules.NO_MATCH_DISCLAIMER,
    )
