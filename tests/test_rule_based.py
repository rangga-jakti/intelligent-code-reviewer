from app.services.historical_rules import load_rules
from app.services.rule_based import review_code_rule_based

RULES = load_rules()


def review(code, language="python"):
    return review_code_rule_based(
        code=code,
        language=language,
        historical_rules=RULES,
    )


def issues(result):
    return [finding.issue for finding in result.findings]


def test_python_sql_injection_is_high_severity_with_rule():
    result = review(
        "def get_user(user_id):\n"
        "    query = \"SELECT * FROM users WHERE id = \" + user_id\n"
        "    return execute(query)"
    )

    assert result.engine == "rule-based"
    assert result.quality_rating == 8.0
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.category == "security"
    assert finding.severity == "high"
    assert finding.line == 2
    assert finding.historical_rule == (
        "Never interpolate raw user input directly into SQL queries"
    )
    assert "Rule-based review" in result.summary


def test_python_clean_code_scores_ten():
    result = review(
        "def get_user(cursor, user_id):\n"
        "    cursor.execute(\n"
        "        \"SELECT id, username FROM users WHERE id = ?\",\n"
        "        (user_id,),\n"
        "    )\n"
        "    return cursor.fetchone()"
    )

    assert result.findings == []
    assert result.quality_rating == 10.0
    assert "not a guarantee" in result.summary


def test_python_eval_and_bare_except_and_mutable_default():
    result = review(
        "def run(items=[]):\n"
        "    try:\n"
        "        return eval(items[0])\n"
        "    except:\n"
        "        return None"
    )

    found = issues(result)
    assert "Use of eval or exec" in found
    assert "Bare except clause" in found
    assert "Mutable default argument" in found
    # Findings are ordered most severe first.
    assert result.findings[0].severity == "high"


def test_python_syntax_error_is_reported_not_raised():
    result = review("def broken(:\n    pass")

    assert "Python syntax error" in issues(result)
    assert result.quality_rating < 10.0


def test_python_hardcoded_secret_is_flagged_without_leaking_value():
    secret_value = "super-secret-value-123"
    result = review(f'api_key = "{secret_value}"')

    assert "Hardcoded secret in source code" in issues(result)
    assert secret_value not in result.model_dump_json()


def test_python_placeholder_secret_is_not_flagged():
    result = review('api_key = "your_api_key_here"')

    assert result.findings == []


def test_javascript_xss_eval_and_var():
    result = review(
        "var name = location.hash.slice(1);\n"
        "document.getElementById('greeting').innerHTML = 'Hello ' + name;\n"
        "eval(name);",
        language="javascript",
    )

    found = issues(result)
    assert "Use of var" in found
    assert "HTML injection through innerHTML or document.write" in found
    assert "Use of eval" in found
    assert result.quality_rating < 8.0


def test_javascript_loose_equality():
    result = review(
        "if (count == 0) { reset(); }",
        language="javascript",
    )

    assert "Loose equality comparison" in issues(result)


def test_sql_delete_without_where_and_select_star():
    result = review(
        "SELECT * FROM sessions;\nDELETE FROM sessions;",
        language="sql",
    )

    found = issues(result)
    assert "SELECT * reads every column" in found
    assert "DELETE or UPDATE without WHERE" in found
    delete_finding = next(
        finding
        for finding in result.findings
        if finding.issue == "DELETE or UPDATE without WHERE"
    )
    assert delete_finding.line == 2
    assert delete_finding.severity == "high"


def test_sql_delete_with_where_is_clean():
    result = review(
        "DELETE FROM sessions WHERE expired_at < NOW();",
        language="sql",
    )

    assert result.findings == []
    assert result.quality_rating == 10.0


def test_todo_is_info_level():
    result = review("# TODO: handle retries\nx = 1")

    assert len(result.findings) == 1
    assert result.findings[0].severity == "info"
    assert result.quality_rating == 9.9
