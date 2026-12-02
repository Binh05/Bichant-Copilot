from app.features.casework.domain.errors import InvalidImage
from app.features.casework.domain.states import MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE


def require_dimensions(width: int, height: int) -> None:
    if width < 1 or height < 1:
        raise InvalidImage("corrupt")
    if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
        raise InvalidImage("pixel_limit")
