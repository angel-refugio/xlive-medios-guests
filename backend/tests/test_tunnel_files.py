"""Pruebas de los archivos del acceso remoto: la plantilla protege y los correos reales no van a Git."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8-sig")


def test_policy_template_requires_google_and_denies_others():
    policy = _read("tunnel", "policy.example.yml")
    assert "type: oauth" in policy
    assert "provider: google" in policy
    assert "type: deny" in policy
    assert "CORREO_PROPIO" in policy and "CORREO_INVITADO" in policy


def test_real_policy_is_ignored_by_git():
    assert "tunnel/policy.yml" in _read(".gitignore").splitlines()


def test_script_opens_tunnel_only_with_policy_and_backup():
    script = _read("tunnel", "start_tunnel.ps1")
    commands = [line for line in script.splitlines() if line.strip().startswith("& ngrok ")]
    assert commands and all("--traffic-policy-file" in line for line in commands)
    main = script[script.index("$started = $false"):]
    assert main.index("Test-Requirements") < main.index("Backup-Database") < main.index("& ngrok ")
