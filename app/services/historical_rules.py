import csv
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RULES_PATH = PROJECT_ROOT / "data" / "historical_rules.csv"


def load_rules(path: Path | None = None) -> list[dict[str, str]]:
    rules_path = path or DEFAULT_RULES_PATH

    with rules_path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)

        if reader.fieldnames != ["id", "type", "description"]:
            raise ValueError(f"Invalid CSV header: {reader.fieldnames}")

        return [
            {
                "id": row["id"],
                "type": row["type"],
                "description": row["description"],
            }
            for row in reader
            if row["id"] and row["description"]
        ]
