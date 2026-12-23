"""What can go wrong, split by who hears about it: the caller or only the gateway."""


class GatewayError(Exception):
    """Reaches the caller. Each kind has an HTTP status and a short code."""

    status = 500
    code = "internal_error"

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class InvalidRequest(GatewayError):
    status, code = 400, "invalid_request"


class UnknownKey(GatewayError):
    status, code = 401, "unknown_key"


class Overloaded(GatewayError):
    """No provider can finish this in time."""

    status, code = 503, "overloaded"


class Unavailable(GatewayError):
    """Every remaining provider has an open breaker."""

    status, code = 503, "unavailable"


class ProvidersFailed(GatewayError):
    status, code = 502, "providers_failed"


class DeadlineExceeded(GatewayError):
    status, code = 504, "deadline_exceeded"


class ProviderError(Exception):
    """One provider failed. The gateway may still answer from another."""


class MovedOn(Exception):
    """The breaker opened while this request was waiting. The provider never saw it."""
