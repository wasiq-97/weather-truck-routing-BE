class PlannerError(Exception):
    """An expected failure that should be reported to the client as JSON."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
