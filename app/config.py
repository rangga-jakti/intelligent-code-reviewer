import os

from dotenv import load_dotenv

load_dotenv()


def _optional_env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


# Optional. Without a Groq key the app still runs and reviews code with the
# built-in rule-based engine. The key only enables LLM enrichment.
GROQ_API_KEY = _optional_env("GROQ_API_KEY")
GROQ_MODEL = _optional_env("GROQ_MODEL") or "openai/gpt-oss-120b"
