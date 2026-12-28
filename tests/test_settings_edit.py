"""What the web app may see and change in vkbackup.toml. It has no login, so this is the guard."""

from __future__ import annotations

import tomllib

import pytest

from vkbackup import settings_edit
from vkbackup.config import config_template
from vkbackup.settings_edit import EDITABLE, EditError, mask, with_text, with_values

SECRET = """\
# mine
[export]
timezone = "UTC"  # here
owner_name = "Olga"

[storage]
backend = "my-plugin"
[storage.options]
bucket = "hunter2"
parts = [
  "hunter2",
]
# old = "hunter2"

[viewer]
allowed_hosts = ["nas.local"]
"""


def shown(text: str) -> str:
    masked = mask(text)
    assert masked is not None
    return masked.text


@pytest.mark.parametrize(
    "text",
    [
        SECRET,
        SECRET.replace("\n", "\r\n"),
        '[storage]\nbackend = "rclone"\noptions = { remote = "nc,pass=hunter2:VK" }\n',
        'storage.backend = "x"\nstorage.options.a = "hunter2"\n',
        '[storage]\nbackend = "x"\n[storage.options]\na = """\nx\nhunter2"""\n',
        '# https://u:hunter2@host/\n# token=hunter2\n[fetch]\nuser_agent = "x token=hunter2"\n',
        '[enriched]\nbackend = "x"\n[enriched.options]\na = "hunter2"  # hunter2\n',
    ],
)
def test_passwords_are_masked_and_come_back(text):
    masked = shown(text)
    assert "hunter2" not in masked and masked != text
    assert with_text(text, masked) == text


@pytest.mark.parametrize("container", [False, True])
def test_the_template_is_shown_as_it_is(container):
    text = config_template(container=container)
    assert shown(text) == text


@pytest.mark.parametrize(
    "text",
    [
        '[storage]\nbackend = "x"\n[storage.options.deep]\na = "hunter2"\n',
        SECRET + "#:hidden 1\n",
        "broken = ",
    ],
)
def test_without_certainty_nothing_is_shown(text):
    assert mask(text) is None


def test_a_very_long_list_costs_no_time(monkeypatch):
    monkeypatch.setattr(settings_edit, "_MAX_WORK", 1000)
    text = "[scope]\ninclude_chats = [\n" + "1,\n" * 1000 + "]\n"
    assert mask(text) is None


def test_the_rest_of_the_file_can_change():
    new = shown(SECRET).replace('"UTC"', '"Europe/Berlin"').replace("# mine", "# ours")
    out = with_text(SECRET, new)
    assert out == SECRET.replace('"UTC"', '"Europe/Berlin"').replace("# mine", "# ours")


def leak(new: str) -> None:
    with pytest.raises(EditError) as caught:
        with_text(SECRET, new)
    assert "hunter2" not in str(caught.value)


def test_a_hidden_comment_cannot_be_moved_out_of_its_section():
    masked = shown(SECRET)
    marker = next(m for m, line in mask(SECRET).lines.items() if line.startswith("# old"))
    without = masked.replace(marker + "\n", "", 1)
    leak(without.replace("# mine\n", f"# mine\n{marker}\n"))
    leak(without + marker + "\n")
    assert with_text(SECRET, without) == SECRET.replace('# old = "hunter2"\n', "")


def test_a_hidden_comment_cannot_be_copied_to_a_place_where_it_is_shown():
    masked = shown(SECRET)
    marker = next(m for m, line in mask(SECRET).lines.items() if line.startswith("# old"))
    leak(masked.replace("# mine\n", f"# mine\n{marker}\n"))


def test_a_password_cannot_be_guessed():
    marker = next(m for m, line in mask(SECRET).lines.items() if line.startswith("bucket"))
    answers = []
    for guess in ("hunter1", "hunter2"):
        with pytest.raises(EditError) as caught:
            with_text(SECRET, shown(SECRET).replace(marker, f'bucket = "{guess}"', 1))
        answers.append(str(caught.value))
    assert answers[0] == answers[1]


def test_one_of_two_equal_hidden_lines_cannot_be_moved_either():
    text = SECRET.replace('# old = "hunter2"\n', '# old = "hunter2"\n' * 2)
    marker = next(m for m, line in mask(text).lines.items() if line.startswith("# old"))
    without = shown(text).replace(marker + "\n", "", 1)
    with pytest.raises(EditError):
        with_text(text, without.replace("# mine\n", f"# mine\n{marker}\n"))


def test_a_masked_line_cannot_be_moved_to_a_place_where_it_is_shown():
    masked = shown(SECRET)
    marker = next(line for line in masked.splitlines() if line.startswith("#:hidden"))
    without = masked.replace(marker + "\n", "", 1)
    for new in (
        without,
        masked + marker + "\n",
        masked.replace(marker, marker + " "),
        masked.replace(marker, "#:hidden 99"),
        without.replace('owner_name = "Olga"', f'owner_name = """\n{marker}\n"""'),
        without.replace('owner_name = "Olga"', f"owner_name = '''\n{marker}\n'''"),
        without.replace("[export]\n", f"[export]\n{marker}\n"),
        without.replace("[export]\n", f"[scope]\ninclude_chats = [\n{marker}\n]\n[export]\n"),
        without + f"[schedule.retry]\n{marker}\n",
        masked.replace("[storage.options]", "[enriched.options]"),
    ):
        leak(new)


@pytest.mark.parametrize(
    ("old", "new", "key"),
    [
        ('backend = "my-plugin"', 'backend = "local"', "storage.backend"),
        ('["nas.local"]', '["evil.example"]', "viewer.allowed_hosts"),
        ("[viewer]\n", "[viewer]\nport = 1\n", "viewer.port"),
        ("[viewer]\n", '[state]\ndir = "/x"\n[viewer]\n', "state.dir"),
        ("[viewer]\n", '[publish]\npath = "/x"\n[viewer]\n', "publish.path"),
        ("[viewer]\n", '[worker]\nsocket = "/x"\n[viewer]\n', "worker.socket"),
        ("[viewer]\n", '[fetch.session]\nbrowser = "firefox"\n[viewer]\n', "fetch.session.browser"),
        ("[viewer]\n", '[fetch]\nuser_agent = "x"\n[viewer]\n', "fetch.user_agent"),
        ("[viewer]\n", '[logging]\njson_file = "/x"\n[viewer]\n', "logging.json_file"),
        ("[viewer]\n", '[enriched]\ntemplate = "x"\n[viewer]\n', "enriched.template"),
        ('allowed_hosts = ["nas.local"]\n', "", "viewer.allowed_hosts"),
    ],
)
def test_protected_settings_stay_as_they_are(old, new, key):
    masked = shown(SECRET)
    assert old in masked
    with pytest.raises(EditError) as caught:
        with_text(SECRET, masked.replace(old, new))
    assert (caught.value.code, caught.value.detail) == ("protected", key)
    section, _, _name = key.rpartition(".")
    with pytest.raises(EditError, match="protected"):
        with_values(SECRET, {key: "x"})
    assert section


def test_empty_sections_may_come_and_go():
    text = "[export]\n[viewer]\n"
    assert with_text(text, "[metadata]\n") == "[metadata]\n"


def test_an_empty_option_of_a_plugin_is_protected():
    text = '[storage]\nbackend = "x"\n[storage.options]\n'
    with pytest.raises(EditError, match="protected"):
        with_text(text, text + "deep = {}\n")


def test_true_is_not_one():
    text = "[worker]\npoll_s = 1\n"
    with pytest.raises(EditError, match="protected"):
        with_text(text, "[worker]\npoll_s = true\n")


def test_a_mistake_names_the_line():
    with pytest.raises(EditError) as caught:
        with_text(SECRET, shown(SECRET).replace('"UTC"', "UTC"))
    assert caught.value.code == "invalid" and "line 3" in caught.value.detail


def test_single_values():
    out = with_values(
        SECRET,
        {
            "export.timezone": "Europe/Berlin",
            "export.owner_name": None,
            "fetch.interval_s": 2,
            "scope.date_from": "2020-01-02",
            "scope.include_chats": ["Fam*", 7],
            "enriched.enabled": True,
        },
    )
    data = tomllib.loads(out)
    assert data["export"] == {"timezone": "Europe/Berlin"}
    assert data["fetch"] == {"interval_s": 2} and data["enriched"] == {"enabled": True}
    assert data["scope"]["date_from"].isoformat() == "2020-01-02"
    assert data["scope"]["include_chats"] == ["Fam*", 7]
    assert data["storage"] == tomllib.loads(SECRET)["storage"]
    assert "# mine" in out and "# here" in out
    assert with_values(out, {"fetch.max_attempts": None}) == out


@pytest.mark.parametrize("container", [False, True])
def test_every_editable_setting_can_be_set_in_a_new_file(container):
    from vkbackup.config import Config

    text = config_template(container=container)
    for key in sorted(EDITABLE):
        node: object = Config()
        for name in key.split("."):
            node = getattr(node, name)
        value = list(node) if isinstance(node, tuple) else node
        value = "2020-01-02" if value is None else value
        out = with_values(text, {key: value})
        found: object = tomllib.loads(out)
        for name in key.split("."):
            found = found[name]  # type: ignore[index]
        assert str(found) == str(value) if key.startswith("scope.date") else found == value
        for line in text.splitlines():
            assert not line.startswith("#") or line in out.splitlines(), key


@pytest.mark.parametrize(
    "values",
    [[], {}, {"schedule": {}}, {"export.timezone": {"a": 1}}, {"scope.include_chats": [None]},
     {"scope.include_chats": [[1]]}, {"scope.date_from": "soon"}, {1: 2}],
)  # fmt: skip
def test_anything_else_is_refused(values):
    with pytest.raises(EditError):
        with_values(SECRET, values)
