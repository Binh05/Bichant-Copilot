import os

from giovang_agent.config import load_env, model_for


def test_load_env_parses_and_skips_empty(tmp_path, monkeypatch):
    for name in ("GV_A", "GV_B", "GV_C", "GV_EMPTY", "GV_KEEP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GV_KEEP", "from-shell")
    env = tmp_path / ".env"
    env.write_text(
        "# chú thích\n"
        "GV_A=plain  # cuối dòng\n"
        'GV_B="có # dấu thăng"\n'
        "export GV_C='x'\n"
        "GV_EMPTY=\n"
        "GV_KEEP=from-file\n"
        "dòng hỏng\n",
        encoding="utf-8",
    )
    loaded = load_env(env)
    assert set(loaded) == {"GV_A", "GV_B", "GV_C"}
    assert (os.environ["GV_A"], os.environ["GV_B"], os.environ["GV_C"]) == ("plain", "có # dấu thăng", "x")
    assert "GV_EMPTY" not in os.environ
    assert os.environ["GV_KEEP"] == "from-shell"  # không ghi đè biến có sẵn


def test_missing_file_is_fine(tmp_path):
    assert load_env(tmp_path / "none.env") == []


def test_model_for_defaults(monkeypatch):
    monkeypatch.delenv("GIOVANG_READER_MODEL", raising=False)
    assert model_for("reader") == "claude-sonnet-5.5"
    monkeypatch.setenv("GIOVANG_READER_MODEL", "gpt-6.1-terra")
    assert model_for("reader") == "gpt-6.1-terra"


def test_env_example_lists_every_model_alias():
    from pathlib import Path

    from giovang_agent.llm import MODELS

    example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    for spec in MODELS.values():
        assert spec.model_id_env in example
