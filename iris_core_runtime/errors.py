class RuntimeBlocked(RuntimeError):
    """Raised when a fail-closed runtime precondition is not satisfied."""
class DuplicateEvidenceError(RuntimeBlocked): pass
class RouteAttemptsExceeded(RuntimeBlocked): pass
class PathJailViolation(RuntimeBlocked): pass
