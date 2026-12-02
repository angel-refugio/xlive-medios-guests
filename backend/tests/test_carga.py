"""Pruebas de la orden única de la carga (`scripts/carga`): el orden de los pasos, la parada ante un fallo, la
confirmación antes de importar y el respaldo. Los scripts de cada paso se simulan: aquí solo se prueba la orquestación."""
import json
from types import SimpleNamespace

import pytest

from scripts import carga

ALL = ["backup", "sync", "extract", "import_dry", "import", "duplicates", "report"]


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    """Todo simulado: cada `main` anota sus argumentos y responde con el código que se le indique."""
    calls: list[tuple[str, list[str]]] = []
    codes: dict[str, int] = {}

    def make(step):
        def main(argv=None):
            calls.append((step, list(argv or [])))
            return codes.get(step, 0)
        return main

    monkeypatch.setattr(carga.sync_videos, "main", make("sync"))
    monkeypatch.setattr(carga.run_claude_pilot, "main", make("extract"))
    monkeypatch.setattr(carga.reconcile_duplicates, "main", make("duplicates"))
    monkeypatch.setattr(carga.lote_report, "main", make("report"))
    # `import_claude_results` sirve a dos pasos (simulación e importación): se distingue por --dry-run.
    monkeypatch.setattr(
        carga.import_claude_results, "main",
        lambda argv=None: (calls.append(("import_dry" if "--dry-run" in argv else "import", list(argv))),
                           codes.get("import_dry" if "--dry-run" in argv else "import", 0))[1],
    )
    dump = tmp_path / "pre.sql"
    dump.write_bytes(b"CREATE TABLE x ();")

    def fake_backup(container, name, backups_dir=None, runner=None):
        calls.append(("backup", [container, name]))
        if codes.get("backup"):
            raise carga.CargaError("[scripts.carga.backup_database] sin docker")
        return dump

    monkeypatch.setattr(carga, "backup_database", fake_backup)
    monkeypatch.setattr(carga.shutil, "which", lambda name: f"/bin/{name}")
    return SimpleNamespace(calls=calls, codes=codes, dump=dump, order=lambda: [c[0] for c in calls])


def _args(tmp_path, *extra):
    return carga.build_parser().parse_args([
        "--name", "lote", "--lotes-dir", str(tmp_path), "--backups-dir", str(tmp_path / "bk"), "--yes", *extra,
    ])


# --- qué pasos corren ----------------------------------------------------------------------------------

def test_all_steps_in_order_by_default():
    assert carga.select_steps(None, None, False) == ALL


def test_skip_backup_removes_only_the_backup():
    assert carga.select_steps(None, None, True) == ALL[1:]


def test_from_step_starts_there_and_only_runs_one_step():
    assert carga.select_steps(None, "import", False) == ["import", "duplicates", "report"]
    assert carga.select_steps(None, "backup", True) == ALL[1:]
    assert carga.select_steps("report", None, False) == ["report"]


def test_duplicates_run_after_the_import_because_they_need_analyzed_videos():
    assert ALL.index("duplicates") > ALL.index("import")


# --- argumentos de cada paso ------------------------------------------------------------------------------

def test_each_step_gets_the_arguments_of_the_lote(tmp_path):
    args = _args(tmp_path, "--count", "30", "--seed", "7", "--limit", "5", "--review-minutes", "48")
    cmd = carga.step_commands(args)
    cohort = str(tmp_path / "lote.json")
    assert cmd["sync"][:6] == ["--name", "lote", "--mode", "mixed", "--count", "30"] and "--seed" in cmd["sync"]
    assert cmd["extract"][:5] == ["--from-db", "--with-catalog", "--instructions", "v6", "--cohort"]
    assert cohort in cmd["extract"] and cmd["extract"][cmd["extract"].index("--limit") + 1] == "5"
    assert cmd["import_dry"][1:] == ["--cohort", cohort, "--dry-run"] and cmd["import"] == [cmd["import_dry"][0], "--cohort", cohort]
    assert cmd["import"][0].endswith("pilot_v6_db")
    assert cmd["duplicates"] == ["--yes"]
    assert cmd["report"][cmd["report"].index("--review-minutes") + 1] == "48.0"
    assert cmd["report"][cmd["report"].index("--pilot-dir") + 1].endswith("pilot_v6_db")


def test_optional_arguments_are_left_out_when_not_given(tmp_path):
    cmd = carga.step_commands(_args(tmp_path))
    assert "--seed" not in cmd["sync"] and "--force" not in cmd["sync"] and "--limit" not in cmd["extract"]
    assert "--review-minutes" not in cmd["report"]
    assert "--force" in carga.step_commands(_args(tmp_path, "--force"))["sync"]


def test_the_instructions_version_changes_the_pilot_folder(tmp_path):
    cmd = carga.step_commands(_args(tmp_path, "--instructions", "v5"))
    assert cmd["import"][0].endswith("pilot_v5_db") and cmd["extract"][cmd["extract"].index("--instructions") + 1] == "v5"


# --- ejecución -------------------------------------------------------------------------------------------------

def test_a_full_run_goes_through_every_step_in_order_and_writes_the_log(fake, tmp_path, capsys):
    assert carga.run(_args(tmp_path)) == 0
    assert fake.order() == ALL
    log = json.loads((tmp_path / "lote_carga.json").read_text(encoding="utf-8"))
    assert log["resultado"] == "completo" and [p["paso"] for p in log["pasos"]] == ALL
    assert all(p["codigo"] == 0 and isinstance(p["segundos"], float) for p in log["pasos"])
    assert "Todo listo" in capsys.readouterr().out


def test_the_run_stops_at_the_first_failure_and_says_how_to_continue(fake, tmp_path, capsys):
    fake.codes["extract"] = 1
    assert carga.run(_args(tmp_path)) == 1
    assert fake.order() == ["backup", "sync", "extract"]           # no importa lo que no se extrajo
    err = capsys.readouterr().err
    assert "--from-step extract" in err and "código 1" in err
    log = json.loads((tmp_path / "lote_carga.json").read_text(encoding="utf-8"))
    assert log["resultado"] == "detenido" and log["pasos"][-1]["codigo"] == 1


def test_a_failed_backup_stops_before_touching_anything(fake, tmp_path, capsys):
    fake.codes["backup"] = 1
    assert carga.run(_args(tmp_path)) == 1
    assert fake.order() == ["backup"]
    assert "scripts.carga.backup_database" in capsys.readouterr().err


def test_a_script_that_exits_with_systemexit_is_a_failed_step(fake, tmp_path, monkeypatch, capsys):
    def explode(argv=None):
        raise SystemExit(2)

    monkeypatch.setattr(carga.sync_videos, "main", explode)
    assert carga.run(_args(tmp_path)) == 1
    assert fake.order() == ["backup"] and "ERROR en sync" in capsys.readouterr().err


def test_from_step_resumes_without_repeating_the_earlier_steps(fake, tmp_path):
    assert carga.run(_args(tmp_path, "--from-step", "import")) == 0
    assert fake.order() == ["import", "duplicates", "report"]


def test_only_runs_exactly_one_step(fake, tmp_path):
    assert carga.run(_args(tmp_path, "--only", "report", "--review-minutes", "30")) == 0
    assert fake.order() == ["report"] and "--review-minutes" in fake.calls[0][1]


def test_skip_backup_never_calls_the_backup(fake, tmp_path):
    assert carga.run(_args(tmp_path, "--skip-backup")) == 0
    assert "backup" not in fake.order()


# --- confirmación antes de importar ----------------------------------------------------------------------------

def _ask(monkeypatch, answer):
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or answer)
    return asked


def test_without_yes_it_asks_before_importing_and_a_no_stops_there(fake, tmp_path, monkeypatch, capsys):
    asked = _ask(monkeypatch, "n")
    args = carga.build_parser().parse_args(["--name", "lote", "--lotes-dir", str(tmp_path), "--skip-backup"])
    assert carga.run(args) == 2
    assert fake.order() == ["sync", "extract", "import_dry"] and len(asked) == 1
    assert "--from-step import" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ["s", "SI", "sí", "y", "yes"])
def test_a_yes_answer_imports(fake, tmp_path, monkeypatch, answer):
    _ask(monkeypatch, answer)
    args = carga.build_parser().parse_args(["--name", "lote", "--lotes-dir", str(tmp_path), "--skip-backup"])
    assert carga.run(args) == 0 and "import" in fake.order()


def test_with_yes_it_never_asks(fake, tmp_path, monkeypatch):
    def forbidden(prompt=""):
        raise AssertionError("no debía preguntar")

    monkeypatch.setattr("builtins.input", forbidden)
    assert carga.run(_args(tmp_path)) == 0


# --- revisiones previas ------------------------------------------------------------------------------------------

def test_without_claude_nothing_runs(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(carga.shutil, "which", lambda name: None if name == "claude" else f"/bin/{name}")
    assert carga.run(_args(tmp_path)) == 1
    assert fake.calls == [] and "claude" in capsys.readouterr().err


def test_without_docker_the_backup_is_required_unless_skipped(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(carga.shutil, "which", lambda name: None if name == "docker" else f"/bin/{name}")
    assert carga.run(_args(tmp_path)) == 1 and fake.calls == []
    assert "--skip-backup" in capsys.readouterr().err
    assert carga.run(_args(tmp_path, "--skip-backup")) == 0


def test_the_report_alone_needs_neither_claude_nor_docker(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(carga.shutil, "which", lambda name: None)
    assert carga.run(_args(tmp_path, "--only", "report")) == 0


def test_main_validates_its_arguments(capsys):
    assert carga.main(["--name", "x", "--only", "sync", "--from-step", "sync"]) == 1
    assert carga.main(["--name", "x", "--limit", "0"]) == 1
    assert "--only o --from-step" not in capsys.readouterr().out


# --- respaldo -------------------------------------------------------------------------------------------------------

def _runner(content: bytes, code: int = 0, stderr: bytes = b""):
    def run(cmd, stdout=None, stderr=None, **kw):
        assert cmd[:3] == ["docker", "exec", "pg-contenedor"] and "pg_dump" in cmd[-1]
        stdout.write(content)
        return SimpleNamespace(returncode=code, stderr=b"permiso denegado" if code else b"")
    return run


def test_backup_writes_a_named_dump_and_returns_its_path(tmp_path, monkeypatch):
    monkeypatch.setattr(carga.shutil, "which", lambda name: "/bin/docker")
    path = carga.backup_database("pg-contenedor", "lote30", tmp_path, _runner(b"-- dump\nCREATE TABLE guests ();"))
    assert path.parent == tmp_path and path.name.startswith("pre_lote30_") and path.suffix == ".sql"
    assert b"CREATE TABLE" in path.read_bytes()


@pytest.mark.parametrize("content, code", [(b"", 0), (b"solo un comentario", 0), (b"CREATE TABLE x ();", 1)])
def test_a_bad_backup_is_deleted_and_fails_with_a_clear_message(tmp_path, monkeypatch, content, code, caplog):
    monkeypatch.setattr(carga.shutil, "which", lambda name: "/bin/docker")
    with pytest.raises(carga.CargaError, match=r"scripts\.carga\.backup_database.*pg-contenedor"):
        carga.backup_database("pg-contenedor", "lote30", tmp_path, _runner(content, code))
    assert list(tmp_path.glob("*.sql")) == []
    assert "scripts.carga.backup_database" in caplog.text


def test_backup_without_docker_fails_before_creating_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(carga.shutil, "which", lambda name: None)
    with pytest.raises(carga.CargaError, match="docker"):
        carga.backup_database("pg-contenedor", "lote30", tmp_path / "nuevo", _runner(b""))
    assert not (tmp_path / "nuevo").exists()


def test_since_and_until_are_passed_to_the_sync_step(tmp_path):
    args = carga.build_parser().parse_args(
        ["--name", "2022_1", "--mode", "all", "--since", "2022-01-01", "--until", "2022-07-01", "--lotes-dir", str(tmp_path)]
    )
    sync = carga.step_commands(args)["sync"]
    assert sync[sync.index("--since") + 1] == "2022-01-01" and sync[sync.index("--until") + 1] == "2022-07-01"


def test_without_a_period_the_sync_step_gets_no_dates(tmp_path):
    args = carga.build_parser().parse_args(["--name", "lote", "--lotes-dir", str(tmp_path)])
    sync = carga.step_commands(args)["sync"]
    assert "--since" not in sync and "--until" not in sync
