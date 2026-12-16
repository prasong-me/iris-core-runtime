class RuntimeGuardError(RuntimeError):
    """Raised when a fail-closed runtime precondition is not satisfied."""
class DuplicateEvidenceError(RuntimeGuardError): pass
class RouteAttemptsExceeded(RuntimeGuardError): pass
class PathJailViolation(RuntimeGuardError): pass
