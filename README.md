# 24/7 Intelligent Code Reviewer

[![Tests](https://github.com/rangga-jakti/intelligent-code-reviewer/actions/workflows/tests.yml/badge.svg)](https://github.com/rangga-jakti/intelligent-code-reviewer/actions/workflows/tests.yml)

Code review for Python, JavaScript, and SQL with line-level findings, a
deterministic quality score, review history, and progress tracking. Built
with FastAPI, SQLite, and a lightweight web dashboard.

Reviews run on a built-in **rule-based engine** by default: no account, no
API key for an LLM, no network call, and the same code always gets the same
result. If you configure a Groq API key, reviews are enriched by an LLM
instead, and every response says which engine produced it (`"engine":
"rule-based"` or `"engine": "groq"`). If Groq is configured but unreachable,
the review falls back to the rule-based engine and says so in the summary.

## What it checks

Rule-based checks include, per language:

- **Python**: SQL built by string concatenation or f-strings, `eval`/`exec`,
  shell execution, unsafe deserialization (`pickle`, unsafe `yaml.load`),
  hardcoded secrets, bare `except:`, mutable default arguments, syntax
  errors, wildcard imports, `== None`, long functions, deeply nested loops.
- **JavaScript**: SQL string building, `eval`, `innerHTML`/`document.write`
  injection, `setTimeout` with a string, `var`, loose equality (`==`),
  `console.log`, hardcoded secrets.
- **SQL**: `DELETE`/`UPDATE` without `WHERE`, `DROP TABLE`/`TRUNCATE`,
  `SELECT *`, leading-wildcard `LIKE`, string concatenation.

Findings can also be matched against a small set of historical engineering
rules in `data/historical_rules.csv`. A rule is only attached to a finding
when it is genuinely relevant to that finding, which keeps the output
explainable instead of decorative.

## Quick start

Requires Python 3.12.

```bash
git clone https://github.com/rangga-jakti/intelligent-code-reviewer.git
cd intelligent-code-reviewer
python -m venv .venv
```

Activate the virtual environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install dependencies and start the app:

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/ and use the dashboard:

1. Pick a username and click **Create API key**. The key is shown once and
   stored on the server only as a hash.
2. Paste code, or load one of the built-in samples.
3. Click **Review Code** to see findings, the quality score, your review
   history, and your progress over time.

The header shows live API status from `GET /health`, including whether Groq
enrichment is on or reviews are rule-based.

### Optional: Groq enrichment

Copy `.env.example` to `.env` and set a key:

```bash
GROQ_API_KEY=your_groq_api_key_here
```

With a key set, `POST /review` sends the code plus the relevant historical
rules to Groq (model `openai/gpt-oss-120b` by default, override with
`GROQ_MODEL`) and validates the JSON response before scoring it. Without a
key, nothing breaks: you simply get the rule-based review. Never commit
`.env`.

## API

All endpoints except `/`, `/health`, and `POST /users` require the
`X-API-Key` header.

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Web dashboard |
| `GET` | `/health` | Status and active review engine |
| `POST` | `/users` | Register a username, returns an API key once |
| `POST` | `/review` | Review code (`language`: `python`, `javascript`, or `sql`) |
| `GET` | `/reviews` | Your review history, newest first |
| `GET` | `/progress` | Totals, average, best, latest, and improvement |

### Example

Register:

```bash
curl -X POST http://127.0.0.1:8000/users \
  -H "Content-Type: application/json" \
  -d '{"username": "developer"}'
```

```json
{
  "username": "developer",
  "api_key": "<shown once, save it>"
}
```

Review code (no Groq key configured, so this is the rule-based engine):

```bash
curl -X POST http://127.0.0.1:8000/review \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <your-api-key>" \
  -d '{
    "language": "python",
    "code": "def get_user(user_id):\n    query = \"SELECT * FROM users WHERE id = \" + user_id\n    return execute(query)"
  }'
```

Real response from a local run:

```json
{
  "quality_rating": 8.0,
  "summary": "Rule-based review of this Python code found 1 issue(s): 1 high. Findings come from the built-in pattern checks, not from a language model.",
  "findings": [
    {
      "category": "security",
      "severity": "high",
      "line": 2,
      "issue": "Possible SQL injection through string building",
      "explanation": "Building a SQL query by concatenating or formatting user input lets an attacker change the query. Never interpolate raw user input directly into SQL queries.",
      "suggestion": "Use parameterized queries with placeholders and pass values separately to the database driver.",
      "historical_rule": "Never interpolate raw user input directly into SQL queries"
    }
  ],
  "best_practices": [
    "No maintainability patterns matched the built-in checks.",
    "Keep tests next to this code so behavior stays verified as it changes."
  ],
  "optimizations": [
    "No performance issues matched the built-in checks."
  ],
  "engine": "rule-based"
}
```

## Quality scoring

The score is deterministic and computed by the app, never by the LLM. Each
finding subtracts a penalty by severity, and the result is clamped between
1.0 and 10.0:

| Severity | Penalty |
| --- | --- |
| critical | 3.0 |
| high | 2.0 |
| medium | 1.0 |
| low | 0.5 |
| info | 0.1 |

One high finding therefore scores 8.0, and clean code with no matched
findings scores 10.0. A 10.0 means "none of the known patterns matched",
not "this code is proven correct or secure".

## Architecture

```text
Web dashboard (frontend/)
        |
        v
FastAPI app (app/main.py)
        |
        +-- Auth: X-API-Key header, keys stored as SHA-256 hashes
        |
        +-- Review engine
        |     +-- Rule-based checks (default, app/services/rule_based.py)
        |     +-- Groq LLM enrichment (optional, app/services/reviewer.py)
        |
        +-- Historical rule matching and enrichment
        |     (app/services/rule_matcher.py, rule_enrichment.py)
        |
        +-- Deterministic scoring (app/services/scoring.py)
        |
        v
SQLite (data/reviews.db): users, reviews, progress
```

Project structure:

```text
intelligent-code-reviewer/
├── app/
│   ├── auth.py
│   ├── config.py
│   ├── main.py
│   ├── schemas.py
│   └── services/
│       ├── database.py
│       ├── historical_rules.py
│       ├── language_config.py
│       ├── reviewer.py          # optional Groq engine
│       ├── rule_based.py        # default rule-based engine
│       ├── rule_enrichment.py
│       ├── rule_matcher.py
│       └── scoring.py
├── data/
│   └── historical_rules.csv
├── frontend/
│   ├── app.js
│   ├── index.html
│   └── style.css
├── tests/
├── .env.example
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | No | Enables Groq LLM enrichment. Empty means rule-based only. |
| `GROQ_MODEL` | No | Groq model name. Defaults to `openai/gpt-oss-120b`. |
| `REVIEW_DATABASE_PATH` | No | SQLite file location. Defaults to `data/reviews.db` in the project root. |

Paths for the dashboard, rules CSV, and database are anchored to the
project root, so the app works no matter which directory you start it from.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite covers the rule-based checks for all three languages, the Groq
reviewer with a fake client (no network, no real key), API behavior and
authentication, user isolation, key hashing at rest, review persistence,
progress tracking, historical rule matching and enrichment, language
configuration, and deterministic scoring. The same command runs in CI on
every push and pull request.

## Security notes

- There is no default or seeded account. Every user registers and gets a
  random API key, returned exactly once.
- API keys are stored as SHA-256 hashes, never in plain text. The keys are
  high-entropy random tokens, so a fast hash is appropriate here.
- Review history and progress are scoped to the authenticated user.
- SQL operations use parameterized queries.
- The dashboard renders finding text with `textContent`, not raw HTML.
- Submitted code is capped at 20,000 characters and stored with the review
  so history can show what was reviewed. Do not submit secrets you would
  not store in a local SQLite file.
- Registration is open by design for local and demo use. Put the app behind
  your own access control before exposing it to the internet.

> Upgrading from an older version: API keys issued before key hashing was
> added no longer authenticate, and the old built-in default key is gone.
> Register again to get a fresh key. Existing review history is kept.

## Honest limits

- The rule-based engine is a focused set of pattern checks, not a full
  static analyzer like Ruff, ESLint, or Semgrep. It will miss issues that
  need data-flow analysis, and pattern matching can occasionally flag code
  that is actually safe.
- Only Python, JavaScript, and SQL are supported.
- Groq enrichment quality depends on the model and needs a valid key and
  network access. The score stays deterministic either way.
- SQLite and open registration suit local, single-instance use. This is a
  portfolio and learning project, not a hosted multi-tenant service.

## Roadmap

- Static analyzer integration such as Ruff, ESLint, and Semgrep
- Diff-aware review for pull requests
- Confidence scoring and finding deduplication
- Team-level analytics and role-based access control

## License

MIT. See [LICENSE](LICENSE) for details.
