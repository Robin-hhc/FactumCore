"""Public errors owned by the independent receiver."""


class CollectorError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
