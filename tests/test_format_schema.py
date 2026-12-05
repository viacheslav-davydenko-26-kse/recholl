from recholl.format.schema import SCHEMA_DIR, schemas


def test_committed_schemas_match_the_models() -> None:
    for name, text in schemas().items():
        path = SCHEMA_DIR / name
        assert path.read_text(encoding="utf-8") == text, (
            f"{path} is stale: run `uv run python -m recholl.format.schema --write`"
        )
