def format_etag(version: int) -> str:
    return f'"{version}"'


def etag_matches(header: str, version: int) -> bool:
    candidate = header.strip()
    candidate = candidate.removeprefix("W/")
    return candidate == format_etag(version)
