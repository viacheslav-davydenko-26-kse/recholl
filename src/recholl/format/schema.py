"""Write or check the JSON Schemas generated from `format/models.py`.

`python -m recholl.format.schema --write` regenerates them; `--check` exits 1 if stale.
"""

import json
import sys
from pathlib import Path

from recholl.format.models import CardsFile, NoteIssuesFile, QuestionsFile

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "skill" / "recholl" / "schemas"


def schemas() -> dict[str, str]:
    """File name → JSON text, as committed."""
    out = {}
    models = {"cards": CardsFile, "questions": QuestionsFile, "note-issues": NoteIssuesFile}
    for name, model in models.items():
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        schema |= model.model_json_schema()
        out[f"{name}.schema.json"] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    return out


def main(argv: list[str]) -> int:
    stale = []
    for name, text in schemas().items():
        path = SCHEMA_DIR / name
        if "--write" in argv:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        elif not path.is_file() or path.read_text(encoding="utf-8") != text:
            stale.append(name)
    for name in stale:
        print(f"stale: {SCHEMA_DIR / name}; run python -m recholl.format.schema --write")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
