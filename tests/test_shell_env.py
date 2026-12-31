import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_project_env(project_env, xdg_config_home, home, *, testing=False):
    command = 'source "$1"; jarvis_load_project_env "$2"; printf "%s" "${JARVIS_TEST_KEY-}"'
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(xdg_config_home), "PATH": os.environ["PATH"]}
    if testing:
        env["JARVIS_TESTING"] = "1"
    result = subprocess.run(
        ["bash", "-c", command, "bash", str(ROOT / "bin/_env.sh"), str(project_env)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def test_project_env_file_keeps_precedence(tmp_path):
    home = tmp_path / "home"
    config = tmp_path / "config"
    user_env = config / "jarvis-voice" / ".env"
    user_env.parent.mkdir(parents=True)
    user_env.write_text("JARVIS_TEST_KEY=user-value\n")
    user_env.chmod(0o600)
    project_env = tmp_path / "project" / ".env"
    project_env.parent.mkdir()
    project_env.write_text("JARVIS_TEST_KEY=project-value\n")
    project_env.chmod(0o600)

    assert load_project_env(project_env, config, home) == "project-value"


def test_symlinked_project_env_loads_private_user_env(tmp_path):
    home = tmp_path / "home"
    config = tmp_path / "config"
    user_env = config / "jarvis-voice" / ".env"
    user_env.parent.mkdir(parents=True)
    user_env.write_text("JARVIS_TEST_KEY=user-value\n")
    user_env.chmod(0o600)
    project_env = tmp_path / "project" / ".env"
    project_env.parent.mkdir()
    project_env.symlink_to(user_env)

    assert load_project_env(project_env, config, home) == "user-value"


def test_symlinked_user_env_remains_rejected(tmp_path):
    home = tmp_path / "home"
    config = tmp_path / "config"
    user_env = config / "jarvis-voice" / ".env"
    user_env.parent.mkdir(parents=True)
    target = tmp_path / "outside.env"
    target.write_text("JARVIS_TEST_KEY=outside-value\n")
    target.chmod(0o600)
    user_env.symlink_to(target)
    project_env = tmp_path / "project" / ".env"
    project_env.parent.mkdir()
    project_env.symlink_to(target)

    assert load_project_env(project_env, config, home) == ""


def test_test_mode_ignores_project_env(tmp_path):
    home = tmp_path / "home"
    config = tmp_path / "config"
    user_env = config / "jarvis-voice" / ".env"
    user_env.parent.mkdir(parents=True)
    user_env.write_text("JARVIS_TEST_KEY=user-value\n")
    user_env.chmod(0o600)
    project_env = tmp_path / "project" / ".env"
    project_env.parent.mkdir()
    project_env.write_text("JARVIS_TEST_KEY=project-value\n")
    project_env.chmod(0o600)

    assert load_project_env(project_env, config, home, testing=True) == "user-value"
