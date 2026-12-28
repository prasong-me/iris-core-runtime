"""Layer 5: independent verification and evidence governance."""
from ..contracts import ActionResult, ContextSnapshot, VerificationResult, WorkItem


class EvidenceGovernance:
    ALLOWED = {"USER_PROVIDED", "SOURCE_VERIFIED", "OBSERVED", "INFERRED", "UNKNOWN"}

    def validate(self, records):
        issues = []
        for index, record in enumerate(records):
            if not isinstance(record, dict) or record.get("class") not in self.ALLOWED:
                issues.append(f"Evidence record {index} has an invalid evidence class")
            if not isinstance(record, dict) or not isinstance(record.get("source"), str) or not record["source"].strip():
                issues.append(f"Evidence record {index} has no identifiable source")
        return issues

    def completion_status(self, action: ActionResult, verification: VerificationResult, records):
        issues = self.validate(records)
        if action.status.upper() not in {"SUCCESS", "COMPLETED", "OK"}:
            return "FAILED_OR_BLOCKED", issues
        if not verification.verified:
            return "EXECUTED_UNVERIFIED", issues
        if not verification.independent:
            issues.append("Independent verification by a separate person or system is required")
        if not any(
            isinstance(item, dict) and item.get("class") == "SOURCE_VERIFIED"
            for item in verification.checks
        ):
            issues.append("Verification has no SOURCE_VERIFIED read-back evidence")
        return ("COMPLETED_VERIFIED", []) if not issues else ("EXECUTED_UNVERIFIED", issues)


class AssuranceLayer:
    def verify(self, verifier, work_item: WorkItem, action: ActionResult, context: ContextSnapshot):
        result = verifier.verify(work_item, action, context)
        if not isinstance(result, VerificationResult):
            raise TypeError("OutcomeVerifier.verify must return VerificationResult")
        return result
