"""Groq reviewer tests use a fake client. No network, no real key."""

import json
from types import SimpleNamespace

import app.services.reviewer as reviewer_module
from app.services.historical_rules import load_rules
from app.services.reviewer import CodeReviewer

RULES = load_rules()


def fake_groq_returning(payload):
    class FakeCompletions:
        def create(self, **kwargs):
            message = SimpleNamespace(content=json.dumps(payload))
            return SimpleNamespace(
                choices=[SimpleNamespace(message=message)]
            )

    class FakeGroq:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    return FakeGroq


def test_groq_review_normalizes_model_output(monkeypatch):
    payload = {
        "summary": "One risky pattern found.",
        "findings": [
            {
                "category": "Security",
                "severity": "HIGH",
                "line": 2,
                "issue": "SQL injection",
                "explanation": "User input is interpolated into SQL queries.",
                "suggestion": "Use parameterized queries.",
                "historical_rule": None,
            },
            {"issue": ""},
            "not an object",
        ],
        # best_practices and optimizations intentionally missing.
    }
    monkeypatch.setattr(
        reviewer_module, "Groq", fake_groq_returning(payload)
    )

    result = CodeReviewer(api_key="test-key-not-real").review(
        code="query = 'SELECT * FROM users WHERE id = ' + user_id",
        language="python",
        historical_rules=RULES,
    )

    assert result.engine == "groq"
    assert len(result.findings) == 1
    assert result.findings[0].category == "security"
    assert result.findings[0].severity == "high"
    assert result.quality_rating == 8.0
    assert result.best_practices == []
    assert result.optimizations == []


def test_groq_review_unknown_severity_counts_as_info(monkeypatch):
    payload = {
        "findings": [
            {
                "category": "style",
                "severity": "severe",
                "line": "not-a-line",
                "issue": "Odd finding",
                "explanation": "Something looks off.",
                "suggestion": "Look closer.",
            }
        ],
        "best_practices": ["Keep functions small."],
        "optimizations": [],
    }
    monkeypatch.setattr(
        reviewer_module, "Groq", fake_groq_returning(payload)
    )

    result = CodeReviewer(api_key="test-key-not-real").review(
        code="x = 1",
        language="python",
        historical_rules=RULES,
    )

    assert result.findings[0].severity == "info"
    assert result.findings[0].category == "maintainability"
    assert result.findings[0].line is None
    assert result.quality_rating == 9.9
    assert result.summary  # filled in when the model omits it
