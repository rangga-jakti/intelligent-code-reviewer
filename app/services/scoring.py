from app.schemas import Finding

SEVERITY_PENALTIES = {
    "critical": 3.0,
    "high": 2.0,
    "medium": 1.0,
    "low": 0.5,
    "info": 0.1,
}

# A finding with an unrecognized severity still costs the info penalty
# instead of being free.
UNKNOWN_SEVERITY_PENALTY = SEVERITY_PENALTIES["info"]


def calculate_quality_rating(findings: list[Finding]) -> float:
    penalty = sum(
        SEVERITY_PENALTIES.get(
            str(finding.severity).strip().lower(),
            UNKNOWN_SEVERITY_PENALTY,
        )
        for finding in findings
    )

    rating = max(1.0, 10.0 - penalty)
    return round(rating, 1)
