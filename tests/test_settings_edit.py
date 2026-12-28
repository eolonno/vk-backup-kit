"""What the web app may see and change in vkbackup.toml. It has no login, so this is the guard."""

from __future__ import annotations

import time
import tomllib
from datetime import UTC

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


def test_a_hidden_comment_stays_hidden_in_another_section():
    masked = shown(SECRET)
    marker = next(m for m, line in mask(SECRET).lines.items() if line.startswith("# old"))
    without = masked.replace(marker + "\n", "", 1)
    for new in (without.replace("# mine\n", f"# mine\n{marker}\n"), without + marker + "\n"):
        assert "hunter2" not in shown(with_text(SECRET, new))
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


def test_one_of_two_equal_hidden_lines_stays_hidden_too():
    text = SECRET.replace('# old = "hunter2"\n', '# old = "hunter2"\n' * 2)
    marker = next(m for m, line in mask(text).lines.items() if line.startswith("# old"))
    without = shown(text).replace(marker + "\n", "", 1)
    out = with_text(text, without.replace("# mine\n", f"# mine\n{marker}\n"))
    assert "hunter2" not in shown(out)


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


@pytest.mark.parametrize(
    "text",
    [
        '[viewer]\n# basic_auth_password = "hunter2"\n',
        '[fetch]\n# api_token = "hunter2"\n',
        '[fetch]\n# pwd = "hunter2"\n',
        "[export]\n# RCLONE_CONFIG_STORE_PASS=hunter2\n",
        '[viewer]\n# [storage.options]\n# app = "hunter2"\n# parts = [\n#   "hunter2",\n# ]\n',
        '[storage]\nbackend = "local"  # old webdav_pass=hunter2\n',
        '[export]\nowner_name = "O"  # app = "hunter2"\n',
        '[scope]\ninclude_chats = [\n  "a",  # app = "hunter2"\n]\n',
        '# storage.options.foo = "hunter2"\n',
        "[viewer]\n# the password: hunter2\n",
    ],
)
def test_passwords_in_comments_are_masked_everywhere(text):
    masked = shown(text)
    assert "hunter2" not in masked
    assert with_text(text, masked) == text


def test_a_comment_in_words_stays_visible():
    text = '# my own note\n[export]\ntimezone = "UTC"  # where I live\n'
    assert shown(text) == text


def test_a_hidden_comment_cannot_be_guessed():
    text = '[export]\n[storage]\nbackend = "x"\n# old = "hunter2"\n'
    results = []
    for guess in ("hunter1", "hunter2"):
        new = f'[export]\n#:hidden 1\n[storage]\nbackend = "x"\n# old = "{guess}"\n'
        try:
            with_text(text, new)
            results.append("saved")
        except EditError as exc:
            results.append(str(exc))
    assert results[0] == results[1]


@pytest.mark.parametrize(
    "line",
    [
        "owner_name = '" + "secret" * 4000 + "'",
        'owner_name = """\\\n' + ("secret" * 100 + "\\\n") * 40 + '"""',
        ".".join("a" * 20_000) + " = 1",
    ],
)
def test_very_long_lines_and_values_are_refused_at_once(line):
    begin = time.perf_counter()
    with pytest.raises(EditError):
        with_text("[export]\n", f"[export]\n{line}\n")
    assert mask(f"[export]\n{line}\n") is None
    assert time.perf_counter() - begin < 2


@pytest.mark.parametrize(
    "values",
    [
        {"export.owner_name": "secret" * 4000},
        {"export.owner_name": "#:hidden 1"},
        {"scope.include_chats": ["x" * 1000] * 200},
        {"fetch.interval_s": 10**400},
    ],
)
def test_values_that_would_hide_the_text_are_refused(values):
    with pytest.raises(EditError, match="invalid"):
        with_values("[export]\n", values)


def test_a_marker_in_disguise_is_not_shown():
    assert mask('[export]\nowner_name = "\\u0023:hidden 1"\n') is None


def test_a_long_list_of_chats_keeps_the_text():
    chats = list(range(2_000_000_000, 2_000_000_300))
    out = with_values("[export]\n", {"scope.include_chats": chats})
    assert tomllib.loads(out)["scope"]["include_chats"] == chats
    assert mask(out) is not None


@pytest.mark.parametrize(
    ("key", "bad", "good"),
    [
        ("fetch.interval_s", 0, 1),
        ("fetch.per_host_interval_s", 0.1, 2),
        ("fetch.session.interval_s", 0, 5),
        ("fetch.max_attempts", 1_000_000, 5),
        ("fetch.breaker_errors", 1_000_000, 20),
    ],
)
def test_the_site_cannot_make_downloads_reckless(key, bad, good):
    section, _, name = key.rpartition(".")
    with pytest.raises(EditError, match="invalid"):
        with_values("", {key: bad})
    with pytest.raises(EditError, match="invalid"):
        with_text("", f"[{section}]\n{name} = {bad}\n")
    assert tomllib.loads(with_values("", {key: good}))
    by_hand = f"[{section}]\n{name} = {bad}\n"  # the owner may do it, and still save the rest
    assert with_text(by_hand, by_hand + "# note\n") == by_hand + "# note\n"


@pytest.mark.parametrize("name", ["interval_s", "jitter_s"])  # the second one has no limits
def test_a_number_without_end_is_refused_in_the_text_too(name):
    with pytest.raises(EditError, match="invalid"):
        with_text("", f"[fetch]\n{name} = inf\n")


def test_message_texts_cannot_be_removed_from_the_site():
    with pytest.raises(EditError, match="protected"):
        with_values("", {"export.index_text": False})


def test_a_list_that_is_too_long_to_show_is_refused():
    with pytest.raises(EditError, match="too long"):
        with_values("[export]\n", {"scope.include_chats": [1] * 5000})


def test_the_line_ends_stay_the_same():
    out = with_values('[export]\r\ntimezone = "UTC"\r\n', {"fetch.interval_s": 2})
    assert out.count("\n") == out.count("\r\n") > 2


def test_a_web_address_in_a_comment_is_hidden():
    assert "nas.local" not in shown("# see https://nas.local/x\n[export]\n")


def test_the_name_of_an_option_is_not_repeated():
    text = '[storage]\nbackend = "x"\n[storage.options]\n'
    with pytest.raises(EditError) as caught:
        with_text(text, text + "hunter2 = 1\n")
    assert (caught.value.code, caught.value.detail) == ("protected", "storage.options")


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"export.timezone": "Nowhere"}, "unknown timezone"),
        ({"scope.chat_kinds": ["x"]}, r"scope\.chat_kinds"),
        ({"scope.date_from": "2021-01-01", "scope.date_to": "2020-01-01"}, "is after"),
    ],
)
def test_a_wrong_value_is_refused_with_its_own_reason(values, reason):
    with pytest.raises(EditError, match=reason):
        with_values("[export]\n", values)


@pytest.mark.parametrize("key", ["fetch.jitter_s", "fetch.session.jitter_s"])
def test_a_random_pause_cannot_last_for_ever(key):
    with pytest.raises(EditError, match="invalid"):
        with_values("", {key: 1e308})
    assert with_values("", {key: 0})


def test_an_address_behind_other_letters_is_hidden():
    assert "hunter2" not in shown("# my_https://u:hunter2@h/\n[export]\n")


@pytest.mark.parametrize("key", ["viewer.timezone", "export.timezone"])
@pytest.mark.parametrize(
    "zone", ["localtime", "posixrules", "Factory", "right/UTC", "posix/UTC", "+\u0663"]
)
def test_a_time_zone_that_the_web_app_does_not_know_is_refused(key, zone, monkeypatch):
    # Some systems have files with these names, so Python would take them.
    monkeypatch.setattr("vkbackup.config.ZoneInfo", lambda _name: UTC)
    section, name = key.split(".")
    with pytest.raises(EditError, match="invalid"):
        with_values("", {key: zone})
    with pytest.raises(EditError, match="invalid"):
        with_text("", f'[{section}]\n{name} = "{zone}"\n')
    by_hand = f'[{section}]\n{name} = "{zone}"\n'
    assert with_text(by_hand, by_hand + "# note\n") == by_hand + "# note\n"


@pytest.mark.parametrize("zone", ["UTC", "+3", "UTC+03:00", "Europe/Berlin", "Etc/GMT+3"])
def test_usual_time_zones_can_be_saved(zone):
    assert zone in with_values("", {"viewer.timezone": zone})


def test_the_space_for_previews_has_a_limit():
    with pytest.raises(EditError, match="invalid"):
        with_values("", {"viewer.thumb_cache_mb": 2**53})
    assert with_values("", {"viewer.thumb_cache_mb": 100_000})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("viewer.timezone", "UTC\x1f"),
        ("export.timezone", "\x1cUTC"),
        ("logging.level", "\u0131nfo"),
        ("logging.level", "warn\u0131ng"),
    ],
)
def test_letters_that_only_python_understands_are_refused(key, value):
    with pytest.raises(EditError, match="invalid"):
        with_values("", {key: value})


def test_spaces_around_a_time_zone_do_no_harm():
    assert "Europe/Berlin" in with_values("", {"viewer.timezone": " Europe/Berlin "})
