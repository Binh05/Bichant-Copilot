import re
from collections.abc import Callable
from dataclasses import dataclass

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.normalization import normalize_phone, normalize_url

TEXT_CANDIDATE_CONFIDENCE = 0.6
_PHONE_PATTERN = re.compile(r"(?<![\d+])(?:\+84|84|0)(?:[\s.-]?\d){9}(?!\d)")
_URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING_PUNCTUATION = ".,;:!?)]}"
_MAX_CANDIDATES_PER_KIND = 10


@dataclass(frozen=True, slots=True)
class TextCandidate:
    field_key: str
    value: str


def _unique_normalized(matches: list[str], normalizer: Callable[[str], str]) -> list[str]:
    seen: dict[str, None] = {}
    for match in matches:
        try:
            seen.setdefault(normalizer(match), None)
        except InvalidValue:
            continue
        if len(seen) >= _MAX_CANDIDATES_PER_KIND:
            break
    return list(seen)


def extract_text_candidates(content: str) -> list[TextCandidate]:
    phones = _unique_normalized(_PHONE_PATTERN.findall(content), normalize_phone)
    urls = _unique_normalized(
        [match.rstrip(_TRAILING_PUNCTUATION) for match in _URL_PATTERN.findall(content)],
        normalize_url,
    )
    return [
        *(TextCandidate("contact.phone", phone) for phone in phones),
        *(TextCandidate("contact.url", url) for url in urls),
    ]
