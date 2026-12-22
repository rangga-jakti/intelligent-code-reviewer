"""Deterministic rule-based code review.

This engine always works: no API key, no network, same input gives the same
output. It is a small set of pattern checks for Python, JavaScript, and SQL,
not a full static analyzer. When a Groq key is configured the LLM reviewer
in reviewer.py runs instead and this engine is the fallback.
"""

import ast
import re

from app.schemas import Finding, ReviewResponse
from app.services.language_config import get_language_config
from app.services.rule_enrichment import enrich_findings_with_historical_rules
from app.services.scoring import calculate_quality_rating

MAX_FINDINGS = 50
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}

SECRET_ASSIGNMENT = re.compile(
    r"""(?ix)
    \b(password|passwd|secret|api_key|access_token|auth_token)\b
    \s*[:=]\s*
    ["'](?P<value>[^"']{4,})["']
    """
)
PLACEHOLDER_MARKERS = ("example", "your_", "your-", "changeme", "xxx", "placeholder")


def _finding(category, severity, line, issue, explanation, suggestion):
    return {
        "category": category,
        "severity": severity,
        "line": line,
        "issue": issue,
        "explanation": explanation,
        "suggestion": suggestion,
        "historical_rule": None,
    }


def _check_hardcoded_secret(line_text, line_number, findings):
    match = SECRET_ASSIGNMENT.search(line_text)
    if not match:
        return
    value = match.group("value").lower()
    if any(marker in value for marker in PLACEHOLDER_MARKERS):
        return
    findings.append(
        _finding(
            "security",
            "high",
            line_number,
            "Hardcoded secret in source code",
            "A password, token, or API key written directly in code ends up "
            "in version control and is hard to rotate after a leak.",
            "Load the secret from an environment variable or a secret "
            "manager, and rotate the exposed value.",
        )
    )


def _check_python(code, findings):
    lines = code.splitlines()

    sql_pattern = re.compile(
        r"""(?ix)
        \b(select|insert\s+into|update|delete\s+from)\b
        .*(\+\s*\w|%\s*\(|\.format\s*\(|f["'][^"']*\{)
        """
    )
    execute_fstring = re.compile(r"""\.execute\s*\(\s*f["']""")

    for number, text in enumerate(lines, start=1):
        if sql_pattern.search(text) or execute_fstring.search(text):
            findings.append(
                _finding(
                    "security",
                    "high",
                    number,
                    "Possible SQL injection through string building",
                    "Building a SQL query by concatenating or formatting "
                    "user input lets an attacker change the query. Never "
                    "interpolate raw user input directly into SQL queries.",
                    "Use parameterized queries with placeholders and pass "
                    "values separately to the database driver.",
                )
            )
        if re.search(r"\b(eval|exec)\s*\(", text):
            findings.append(
                _finding(
                    "security",
                    "high",
                    number,
                    "Use of eval or exec",
                    "eval and exec run arbitrary code. If any part of the "
                    "input is user-controlled, that is remote code execution.",
                    "Parse the data with a safe parser such as ast.literal_eval "
                    "or json.loads, or dispatch to explicit functions.",
                )
            )
        if re.search(r"os\.system\s*\(|shell\s*=\s*True", text):
            findings.append(
                _finding(
                    "security",
                    "medium",
                    number,
                    "Shell command execution",
                    "Running commands through a shell makes argument quoting "
                    "fragile and can allow command injection.",
                    "Use subprocess with an argument list and shell=False.",
                )
            )
        if re.search(r"pickle\.loads?\s*\(|yaml\.load\s*\((?!.*SafeLoader)", text):
            findings.append(
                _finding(
                    "security",
                    "high",
                    number,
                    "Unsafe deserialization",
                    "pickle and unsafe yaml.load can execute arbitrary code "
                    "while loading untrusted data.",
                    "Use json for untrusted data, or yaml.safe_load for YAML.",
                )
            )
        if re.match(r"\s*except\s*:", text):
            findings.append(
                _finding(
                    "maintainability",
                    "medium",
                    number,
                    "Bare except clause",
                    "A bare except catches every exception, including "
                    "KeyboardInterrupt and programming errors, which hides bugs.",
                    "Catch the specific exception types you expect and let "
                    "the rest propagate.",
                )
            )
        if re.search(r"[=!]=\s*None\b", text):
            findings.append(
                _finding(
                    "formatting",
                    "low",
                    number,
                    "Comparison to None with == or !=",
                    "Equality comparison to None can be overridden by objects "
                    "with custom __eq__ methods.",
                    "Use 'is None' or 'is not None'.",
                )
            )
        if re.match(r"\s*from\s+\S+\s+import\s+\*", text):
            findings.append(
                _finding(
                    "maintainability",
                    "low",
                    number,
                    "Wildcard import",
                    "Wildcard imports hide where names come from and can "
                    "silently shadow local definitions.",
                    "Import the specific names you use.",
                )
            )
        _check_hardcoded_secret(text, number, findings)

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        findings.append(
            _finding(
                "bug",
                "high",
                exc.lineno,
                "Python syntax error",
                f"The code does not parse: {exc.msg}.",
                "Fix the syntax error so the module can run at all.",
            )
        )
        return

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in list(node.args.defaults) + [
                item for item in node.args.kw_defaults if item is not None
            ]:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(default, ast.Call)
                    and isinstance(default.func, ast.Name)
                    and default.func.id in {"list", "dict", "set"}
                ):
                    findings.append(
                        _finding(
                            "bug",
                            "medium",
                            node.lineno,
                            "Mutable default argument",
                            "A mutable default value is created once and "
                            "shared between calls, so state leaks from one "
                            "call into the next.",
                            "Default to None and create the list, dict, or "
                            "set inside the function body.",
                        )
                    )
                    break
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > 50:
                findings.append(
                    _finding(
                        "maintainability",
                        "low",
                        node.lineno,
                        "Long function",
                        f"This function is {length} lines long. Prefer "
                        "small focused functions over large monolithic "
                        "functions that are hard to test and review.",
                        "Split it into smaller functions with one job each.",
                    )
                )

    def visit_loops(node, depth):
        for child in ast.iter_child_nodes(node):
            child_depth = depth
            if isinstance(child, (ast.For, ast.While)):
                child_depth = depth + 1
                if child_depth == 3:
                    findings.append(
                        _finding(
                            "performance",
                            "low",
                            child.lineno,
                            "Deeply nested loops",
                            "Three or more nested loops usually mean cubic "
                            "work. Avoid unnecessary nested loops when a "
                            "more efficient approach exists.",
                            "Consider a dictionary or set lookup, or "
                            "precomputing an index before the loops.",
                        )
                    )
            visit_loops(child, child_depth)

    visit_loops(tree, 0)


def _check_javascript(code, findings):
    sql_pattern = re.compile(
        r"""(?ix)
        \b(select|insert\s+into|update|delete\s+from)\b
        .*(\$\{|["']\s*\+)
        """
    )

    for number, text in enumerate(code.splitlines(), start=1):
        if sql_pattern.search(text):
            findings.append(
                _finding(
                    "security",
                    "high",
                    number,
                    "Possible SQL injection through string building",
                    "Building a SQL query by concatenating or interpolating "
                    "user input lets an attacker change the query. Never "
                    "interpolate raw user input directly into SQL queries.",
                    "Use parameterized queries with placeholders and pass "
                    "values separately to the database driver.",
                )
            )
        if re.search(r"\beval\s*\(", text):
            findings.append(
                _finding(
                    "security",
                    "high",
                    number,
                    "Use of eval",
                    "eval runs arbitrary code. If any part of the input is "
                    "user-controlled, that is code injection in the page "
                    "or process.",
                    "Use JSON.parse for data, or dispatch to explicit "
                    "functions instead of evaluating strings.",
                )
            )
        if re.search(r"\.(innerHTML|outerHTML)\s*\+?=", text) or re.search(
            r"document\.write\s*\(", text
        ):
            findings.append(
                _finding(
                    "security",
                    "medium",
                    number,
                    "HTML injection through innerHTML or document.write",
                    "Inserting unsanitized values as HTML allows cross-site "
                    "scripting when the value contains markup.",
                    "Use textContent for plain text, or sanitize with a "
                    "trusted library before inserting HTML.",
                )
            )
        if re.search(r"setTimeout\s*\(\s*[\"']", text):
            findings.append(
                _finding(
                    "security",
                    "medium",
                    number,
                    "setTimeout with a string argument",
                    "Passing a string to setTimeout evaluates it like eval.",
                    "Pass a function reference instead.",
                )
            )
        if re.match(r"\s*var\s+\w", text):
            findings.append(
                _finding(
                    "formatting",
                    "low",
                    number,
                    "Use of var",
                    "var is function-scoped and hoisted, which causes "
                    "surprising bugs compared with block-scoped bindings.",
                    "Use const by default and let when reassignment is needed.",
                )
            )
        if re.search(r"(?<![=!<>])==(?!=)|!=(?!=)", text):
            findings.append(
                _finding(
                    "bug",
                    "low",
                    number,
                    "Loose equality comparison",
                    "== and != coerce types before comparing, so values "
                    "like 0 and '' compare equal.",
                    "Use === and !== for strict comparison.",
                )
            )
        if re.search(r"console\.log\s*\(", text):
            findings.append(
                _finding(
                    "maintainability",
                    "info",
                    number,
                    "console.log left in code",
                    "Debug logging in production code adds noise and can "
                    "leak data into browser consoles and log files.",
                    "Remove it or route it through a proper logger.",
                )
            )
        _check_hardcoded_secret(text, number, findings)


def _check_sql(code, findings):
    for number, text in enumerate(code.splitlines(), start=1):
        if re.search(r"(?i)\bselect\s+\*", text):
            findings.append(
                _finding(
                    "performance",
                    "low",
                    number,
                    "SELECT * reads every column",
                    "Selecting all columns transfers data the caller may "
                    "not need and breaks when the schema changes.",
                    "List the columns the caller actually uses.",
                )
            )
        if re.search(r"(?i)\blike\s+'%", text):
            findings.append(
                _finding(
                    "performance",
                    "low",
                    number,
                    "Leading wildcard in LIKE pattern",
                    "A LIKE pattern starting with % usually cannot use an "
                    "index and forces a full table scan.",
                    "Anchor the pattern at the start, or use a full-text "
                    "index for substring search.",
                )
            )
        if re.search(r"'\s*\+\s*\w", text):
            findings.append(
                _finding(
                    "security",
                    "medium",
                    number,
                    "SQL built by string concatenation",
                    "Concatenating values into SQL text is how SQL "
                    "injection happens. Never interpolate raw user input "
                    "directly into SQL queries.",
                    "Use parameterized queries with placeholders.",
                )
            )

    # Statement-level checks keep their starting line number.
    position = 0
    for statement in code.split(";"):
        leading_whitespace = len(statement) - len(statement.lstrip())
        start_line = code.count("\n", 0, position + leading_whitespace) + 1
        position += len(statement) + 1
        normalized = " ".join(statement.split()).lower()
        if not normalized:
            continue
        if re.match(r"(delete\s+from|update)\b", normalized) and not re.search(
            r"\bwhere\b", normalized
        ):
            findings.append(
                _finding(
                    "bug",
                    "high",
                    start_line,
                    "DELETE or UPDATE without WHERE",
                    "This statement changes every row in the table. That "
                    "is rarely intended and is hard to undo.",
                    "Add a WHERE clause, and run a SELECT with the same "
                    "condition first to check the affected rows.",
                )
            )
        if re.match(r"(drop\s+table|truncate)\b", normalized):
            findings.append(
                _finding(
                    "security",
                    "medium",
                    start_line,
                    "Destructive statement",
                    "DROP TABLE and TRUNCATE remove data permanently and "
                    "usually bypass application-level safeguards.",
                    "Confirm this runs only in migrations or maintenance "
                    "scripts, with a backup taken first.",
                )
            )


CHECKERS = {
    "python": _check_python,
    "javascript": _check_javascript,
    "sql": _check_sql,
}


def review_code_rule_based(
    code: str,
    language: str,
    historical_rules: list[dict[str, str]],
) -> ReviewResponse:
    language_config = get_language_config(language)
    normalized_language = language.strip().lower()

    raw_findings: list[dict] = []
    CHECKERS[normalized_language](code, raw_findings)

    for number, text in enumerate(code.splitlines(), start=1):
        if re.search(r"\b(TODO|FIXME)\b", text):
            raw_findings.append(
                _finding(
                    "maintainability",
                    "info",
                    number,
                    "Unresolved TODO or FIXME",
                    "A leftover TODO or FIXME marks known unfinished work "
                    "that is easy to forget.",
                    "Resolve it, or track it in an issue and reference "
                    "the issue number here.",
                )
            )

    # Deduplicate identical findings, then order by severity and line.
    seen = set()
    unique = []
    for finding in raw_findings:
        key = (finding["issue"], finding["line"])
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    unique.sort(
        key=lambda item: (
            SEVERITY_ORDER[item["severity"]],
            item["line"] or 0,
        )
    )
    unique = unique[:MAX_FINDINGS]

    enriched = enrich_findings_with_historical_rules(
        code=code,
        findings=unique,
        historical_rules=historical_rules,
    )
    findings = [Finding(**finding) for finding in enriched]

    language_name = language_config["name"]
    if findings:
        counts = {}
        for finding in findings:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
        breakdown = ", ".join(
            f"{counts[severity]} {severity}"
            for severity in SEVERITY_ORDER
            if severity in counts
        )
        summary = (
            f"Rule-based review of this {language_name} code found "
            f"{len(findings)} issue(s): {breakdown}. "
            "Findings come from the built-in pattern checks, not from a "
            "language model."
        )
    else:
        summary = (
            f"Rule-based review found no issues matched by the built-in "
            f"{language_name} checks. That is not a guarantee the code is "
            "correct or secure, only that none of the known patterns matched."
        )

    categories = {finding.category for finding in findings}
    best_practices = []
    if "security" not in categories:
        best_practices.append(
            "No security patterns matched the built-in checks."
        )
    if "maintainability" not in categories:
        best_practices.append(
            "No maintainability patterns matched the built-in checks."
        )
    best_practices.append(
        "Keep tests next to this code so behavior stays verified as it changes."
    )

    optimizations = [
        finding.suggestion
        for finding in findings
        if finding.category == "performance"
    ] or ["No performance issues matched the built-in checks."]

    return ReviewResponse(
        quality_rating=calculate_quality_rating(findings),
        summary=summary,
        findings=findings,
        best_practices=best_practices,
        optimizations=optimizations,
        engine="rule-based",
    )
