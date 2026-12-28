"""The settings file that compose.yaml creates in ./config."""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from vkbackup.cli import main
from vkbackup.config import build_config, config_template, load_config

ROOT = Path(__file__).parents[1]
#: Places inside the containers. compose.yaml sets them, so the file must not offer them.
FIXED = {
    "export.path", "state.dir", "storage.options.path", "viewer.host", "viewer.port",
    "viewer.cache_dir", "publish.path", "worker.import_dir", "worker.status_file", "worker.socket",
}  # fmt: skip


def names(text: str) -> set[str]:
    """All keys, also those behind a #."""
    found, table = set(), ""
    for line in text.splitlines():
        if m := re.match(r"(?:# )?\[([a-z.]+)\]$", line):
            table = m[1]
        elif m := re.match(r"(?:# )?([a-z_]+) = ", line):
            found.add(f"{table}.{m[1]}")
    return found


def test_has_every_setting_except_places_in_the_container(tmp_path):
    path = tmp_path / "config" / "vkbackup.toml"
    assert main(["-c", str(path), "init", "--container"]) == 0
    text = path.read_text("utf-8")
    assert names(text) == names(config_template()) - FIXED
    data = tomllib.loads(text)
    assert data["publish"] == {"upload": True}
    assert data["logging"] == {"console": "plain"}
    assert path.stat().st_mode & 0o777 == 0o600


def test_changes_nothing_else_compared_with_the_image(tmp_path):
    path = tmp_path / "vkbackup.toml"
    path.write_text(config_template(container=True), "utf-8")
    env = compose_paths()
    new = load_config(path, env)
    old = load_config(
        ROOT / "deploy" / "container.toml", {**env, "VKBACKUP_PUBLISH_UPLOAD": "true"}
    )
    for section in ("export", "state", "scope", "fetch", "storage", "metadata", "enriched",
                    "viewer", "publish", "worker", "schedule", "logging"):  # fmt: skip
        assert getattr(new, section) == getattr(old, section), section


def compose_paths() -> dict[str, str]:
    text = (ROOT / "compose.yaml").read_text("utf-8")
    block = text.split("x-paths: &paths\n")[1].split("\nservices:")[0]
    return {k: v.strip('"') for k, v in re.findall(r"^  (\w+): (.*)$", block, re.M)}


def test_compose_sets_every_fixed_place_and_nothing_else():
    env = compose_paths()
    assert env["VKBACKUP_CONFIG"] == "/config/vkbackup.toml"
    build_config({}, ROOT, env)
    text = (ROOT / "compose.yaml").read_text("utf-8")
    # From the shell or another --env-file. A default here would win over the settings file.
    assert re.findall(r"VKBACKUP_PUBLISH_UPLOAD: (.*)", text) == ['"${VKBACKUP_PUBLISH_UPLOAD:-}"']


@pytest.mark.parametrize(("value", "upload"), [("", True), ("false", False)])
def test_an_empty_variable_leaves_the_upload_to_the_file(tmp_path, value, upload):
    path = tmp_path / "vkbackup.toml"
    path.write_text(config_template(container=True), "utf-8")
    env = {**compose_paths(), "VKBACKUP_PUBLISH_UPLOAD": value}
    assert load_config(path, env).publish.upload is upload


def test_logs_go_to_a_writable_folder(tmp_path):
    text = config_template(container=True)
    for name in ("json_file", "metrics_file"):
        text, count = re.subn(rf"^# ({name} = )", r"\1", text, flags=re.M)
        assert count == 1
    path = tmp_path / "vkbackup.toml"
    path.write_text(text, "utf-8")
    cfg = load_config(path, compose_paths())
    for file in (cfg.logging.json_file, cfg.logging.metrics_file):
        assert file and file.is_relative_to("/data")


def test_a_failed_start_leaves_no_half_written_file(tmp_path, monkeypatch):
    monkeypatch.setattr("vkbackup.cli.config_template", lambda container: "a = 1\n\ud800")
    path = tmp_path / "vkbackup.toml"
    with contextlib.suppress(Exception):
        main(["-c", str(path), "init", "--container"])
    assert list(tmp_path.iterdir()) == []


def test_init_replaces_the_target_of_a_link(tmp_path):
    target, link = tmp_path / "real.toml", tmp_path / "vkbackup.toml"
    target.write_text("old", "utf-8")
    link.symlink_to(target)
    assert main(["-c", str(link), "init", "--force"]) == 0
    assert link.is_symlink() and target.read_text("utf-8") == config_template()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["real.toml", "vkbackup.toml"]


def test_rclone_needs_no_line_removed(tmp_path):
    text = config_template(container=True)
    text = text.replace('backend = "local"', 'backend = "rclone"', 1)
    text = text.replace('# remote = "myremote:', 'remote = "myremote:')
    path = tmp_path / "vkbackup.toml"
    path.write_text(text, "utf-8")
    assert load_config(path, compose_paths()).storage.options == {"remote": "myremote:Backups/VK"}


@pytest.mark.parametrize("shell", ["sh", "bash"])
def test_an_older_mounted_file_is_not_ignored(tmp_path, shell):
    script = (ROOT / "deploy" / "entrypoint.sh").read_text("utf-8")
    script = script.replace("/etc/vkbackup/", f"{tmp_path}/etc/")
    script = script.replace("/usr/local/share/vkbackup/", f"{tmp_path}/share/")
    tools = tmp_path / "bin"
    for folder in (tools, tmp_path / "etc", tmp_path / "share"):
        folder.mkdir()
    (tools / "vkbackup").write_text("#!/bin/sh\necho started\n")
    (tools / "vkbackup").chmod(0o755)
    mounted, shipped = tmp_path / "etc/vkbackup.toml", tmp_path / "share/container.toml"
    shipped.write_text("a = 1\n")

    def run(config: str) -> subprocess.CompletedProcess[str]:
        env = {"PATH": f"{tools}:{os.environ['PATH']}", "VKBACKUP_CONFIG": config}
        return subprocess.run(
            [shell, "-c", script, "entrypoint", "worker"], env=env, capture_output=True, text=True,
            timeout=20,
        )  # fmt: skip

    mounted.write_text("a = 1\n")
    assert run("/config/vkbackup.toml").stdout == "started\n"
    mounted.write_text("a = 2\n")
    assert run(str(mounted)).stdout == "started\n"  # an older compose.yaml still uses it
    result = run("/config/vkbackup.toml")
    assert result.returncode == 3 and "started" not in result.stdout
    assert "config/vkbackup.toml" in result.stderr
    assert "upload = true" in result.stderr  # compose.yaml set it before
    shipped.unlink()  # an image of your own that has only the script
    assert run("/config/vkbackup.toml").stdout == "started\n"
