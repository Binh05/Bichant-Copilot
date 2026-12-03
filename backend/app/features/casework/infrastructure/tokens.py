import base64
import hashlib
import hmac

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import CASE_TOKEN_PREFIX

_TOKEN_DOMAIN = b"casework-token-issue:v1:"


class HmacTokenIssuer:
    def issue(self, nonce: bytes) -> str:
        secret = get_settings().signing_secret
        if secret is None:
            raise AppException(ErrorCode.SERVICE_UNAVAILABLE)
        digest = hmac.new(
            secret.get_secret_value().encode("utf-8"),
            _TOKEN_DOMAIN + nonce,
            hashlib.sha256,
        ).digest()
        return CASE_TOKEN_PREFIX + base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
