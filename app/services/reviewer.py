"""Optional LLM review through Groq.

Only used when GROQ_API_KEY is configured. The rule-based engine in
rule_based.py is the default and the fallback, so the app never depends on
this module to function.
"""

import json

from groq import Groq

from app.config import GROQ_MODEL
from app.schemas import Finding, ReviewResponse
from app.services.language_config import get_language_config
from app.services.rule_enrichment import enrich_findings_with_historical_rules
from app.services.rule_matcher import match_historical_rules
from app.services.scoring import calculate_quality_rating


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _normalize_findings(raw: object) -> list[dict]:
    """Coerce model output into finding dicts the schema accepts.

    Entries that are not objects, or that carry no issue text at all, are
    dropped instead of failing the whole review.
    """
    if not isinstance(raw, list):
        return []

    normalized = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        issue = str(item.get("issue") or "").strip()
        if not issue:
            continue
        normalized.append(
            {
                "category": item.get("category", "maintainability"),
                "severity": item.get("severity", "info"),
                "line": item.get("line"),
                "issue": issue,
                "explanation": str(item.get("explanation") or ""),
                "suggestion": str(item.get("suggestion") or ""),
                "historical_rule": item.get("historical_rule"),
            }
        )
    return normalized


class CodeReviewer:
    def __init__(self, api_key: str, model: str | None = None):
        self.client = Groq(api_key=api_key, timeout=30.0, max_retries=1)
        self.model = model or GROQ_MODEL

    def review(
        self,
        code: str,
        language: str,
        historical_rules: list[dict[str, str]],
    ) -> ReviewResponse:
        language_config = get_language_config(language)

        language_name = language_config["name"]
        focus_areas = "\n".join(
            f"- {item}" for item in language_config["focus"]
        )

        relevant_rules = match_historical_rules(
            code=code,
            findings=[],
            historical_rules=historical_rules,
        )

        rules = "\n".join(
            f"- Rule {rule['id']} [{rule['type']}]: {rule['description']}"
            for rule in relevant_rules
        )

        if not rules:
            rules = "- No directly relevant historical rules found."

        prompt = f"""
You are an expert software engineer, code reviewer, security analyst, and software architect.

Review the following {language_name} source code.

LANGUAGE-SPECIFIC REVIEW FOCUS:
{focus_areas}

RELEVANT HISTORICAL REVIEW RULES:
{rules}

Use the historical rules as evidence when relevant.
Do not force a historical rule onto a finding when it is not applicable.

IMPORTANT: Return ONLY valid JSON.

Use EXACTLY these top-level fields:
- summary
- findings
- best_practices
- optimizations

Do NOT return quality_rating. The application calculates it separately.

Each finding MUST use:
{{
  "category": "security",
  "severity": "high",
  "line": 1,
  "issue": "Short issue title",
  "explanation": "Why this is a problem",
  "suggestion": "How to fix it",
  "historical_rule": "Exact historical rule description or null"
}}

Rules:
- category: bug, security, performance, formatting, architecture, maintainability
- severity: critical, high, medium, low, info
- line: integer or null
- historical_rule must contain only the exact historical rule description, without Rule ID or type
- historical_rule must be null when no historical rule is relevant
- findings must always be an array
- best_practices must always be an array
- optimizations must always be an array

CODE:
```{language}
{code}
```
"""

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert code reviewer. "
                        "Follow the JSON schema exactly."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )

        text = (response.choices[0].message.content or "").strip()
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("Groq response was not a JSON object.")

        enriched_findings = enrich_findings_with_historical_rules(
            code=code,
            findings=_normalize_findings(data.get("findings")),
            historical_rules=historical_rules,
        )

        findings = [Finding(**finding) for finding in enriched_findings]

        summary = str(data.get("summary") or "").strip()
        if not summary:
            summary = (
                f"Groq review of this {language_name} code found "
                f"{len(findings)} issue(s)."
            )

        return ReviewResponse(
            quality_rating=calculate_quality_rating(findings),
            summary=summary,
            findings=findings,
            best_practices=_string_list(data.get("best_practices")),
            optimizations=_string_list(data.get("optimizations")),
            engine="groq",
        )
