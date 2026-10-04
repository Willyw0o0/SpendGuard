"""Tests for scripts/data_dictionary.py and the dbt docs it reads."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "data_dictionary", ROOT / "scripts/data_dictionary.py"
)
dd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dd)

DOCS = {
    "marts.dim_x": {
        "description": "A table.",
        "columns": {
            "id": {"description": "Key.", "pii": None},
            "email_masked": {"description": "Masked email.", "pii": "masked"},
        },
    }
}


def test_complete_docs_have_no_problems():
    wh = {"marts.dim_x": [("id", "text"), ("email_masked", "text")]}
    assert dd.problems(DOCS, wh) == []


def test_undocumented_column_is_a_problem():
    wh = {"marts.dim_x": [("id", "text"), ("email_masked", "text"), ("new_col", "text")]}
    assert dd.problems(DOCS, wh) == ["marts.dim_x.new_col: column has no description"]


def test_stale_doc_and_unknown_table_are_problems():
    wh = {"marts.dim_x": [("id", "text")], "marts.dim_y": [("id", "text")]}
    found = dd.problems(DOCS, wh)
    assert "marts.dim_x.email_masked: documented but not in the warehouse" in found
    assert "marts.dim_y: model has no yml entry" in found


def test_render_shows_type_and_pii_label():
    wh = {"marts.dim_x": [("id", "text"), ("email_masked", "text")]}
    md = dd.render(DOCS, wh)
    assert "| email_masked | text | masked | Masked email. |" in md


def test_every_documented_model_has_a_sql_file_and_full_descriptions():
    docs = dd.load_docs()
    for folder, (schema, _) in dd.SECTIONS.items():
        sql_models = {p.stem for p in (dd.MODELS_DIR / folder).rglob("*.sql")}
        documented = {k.split(".", 1)[1] for k in docs if k.startswith(f"{schema}.")}
        assert sql_models == documented, folder
    for table, doc in docs.items():
        assert doc["description"], table
        assert doc["columns"], table
        for name, col in doc["columns"].items():
            assert col["description"], f"{table}.{name}"


def test_sensitive_columns_are_labeled():
    docs = dd.load_docs()
    assert docs["marts.dim_cards"]["columns"]["card_number_hash"]["pii"] == "hashed"
    assert docs["marts.dim_users"]["columns"]["email_masked"]["pii"] == "masked"
    assert docs["pii.pii_users"]["columns"]["email"]["pii"] == "restricted"
