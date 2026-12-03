class InvalidValue(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class InvalidImage(ValueError):
    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind
