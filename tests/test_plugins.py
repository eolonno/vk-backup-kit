"""A dummy plugin of each type, registered the way an installed package would do it."""

from __future__ import annotations

import io
import shutil
from importlib.metadata import EntryPoint

import pytest

from vkbackup import plugins
from vkbackup.enrichers import Enricher, load_enrichers
from vkbackup.errors import ConfigError, StorageError
from vkbackup.models import AttachmentRef, Outcome, Status
from vkbackup.resolvers import Registry, Resolver, ResolverContext
from vkbackup.storage import FileStat, StorageBackend, create_backend, storage_name
from vkbackup.throttle import PoliteClient


class MemoryBackend(StorageBackend):
    name = "memory"

    def __init__(self, label):
        self.label, self.files = label, {}

    @classmethod
    def from_options(cls, options):
        return cls(options.string("label", "default"))

    @property
    def identity(self):
        return f"memory:{self.label}"

    def _write(self, local, rel):
        self.files[rel] = local.read_bytes()

    def put_stream(self, stream, rel, size):
        self.files[rel] = stream.read()

    def stat(self, rel):
        return FileStat(rel, len(self.files[rel])) if rel in self.files else None

    def list(self, prefix=""):
        for rel, data in self.files.items():
            if not prefix or rel.startswith(f"{prefix}/"):
                yield FileStat(rel, len(data))

    def open_read(self, rel):
        if rel not in self.files:
            raise StorageError(f"not found: {rel}")
        return io.BytesIO(self.files[rel])

    def _delete(self, rel):
        del self.files[rel]


class WallResolver(Resolver):
    name = "wall"
    url_kinds = frozenset({"vk_page"})

    def resolve(self, ref, workdir):
        return Outcome(Status.UNSUPPORTED, detail="from plugin")


class CopyEnricher(Enricher):
    name = "copy"
    extensions = frozenset({"jpg"})

    def enrich(self, src, dst, meta):
        shutil.copy(src, dst)


@pytest.fixture
def installed(monkeypatch):
    entries = {
        plugins.STORAGE_GROUP: [("memory", "MemoryBackend"), ("broken", "Missing"), ("wrong", "WallResolver")],
        plugins.RESOLVER_GROUP: [("wall", "WallResolver")],
        plugins.ENRICHER_GROUP: [("copy", "CopyEnricher")],
    }  # fmt: skip
    monkeypatch.setattr(
        plugins,
        "entry_points",
        lambda group: [EntryPoint(n, f"{__name__}:{attr}", group) for n, attr in entries[group]],
    )


def test_storage_plugin_inherits_verified_operations(installed, tmp_path):
    backend = create_backend("memory", {"label": "x"}, tmp_path, "storage")
    assert backend.identity == "memory:x"
    (tmp_path / "f").write_bytes(b"data")
    backend.put(tmp_path / "f", "a/b")
    backend.move("a/b", "c")
    assert backend.files == {"c": b"data"}
    with backend.open_range("c", 1, 2) as stream:  # works without an own implementation
        assert stream.read() == b"at"
    with pytest.raises(StorageError, match="mismatch"):
        backend.put(tmp_path / "f", "d", "0" * 64)


class SlottedBackend(MemoryBackend):
    """Has attributes of its own that must not get into the catalog, and allows no others."""

    __slots__ = ("key",)

    def __init__(self, label):
        super().__init__(label)
        self.key = "AN-ACCESS-KEY"

    def __setattr__(self, name, value):
        if name not in ("label", "files", "key"):
            raise AttributeError(name)
        super().__setattr__(name, value)


def test_the_name_of_a_storage_does_not_depend_on_attributes_of_a_plugin(make_config):
    backend = SlottedBackend("x")
    assert storage_name(make_config(), backend) == "memory:x"
    assert storage_name(make_config(storage={"id": "mine"}), backend) == "mine"


def test_resolver_plugin(installed, make_config):
    registry = Registry(ResolverContext(make_config(), PoliteClient()))
    ref = AttachmentRef(1, 1, "1", 0, "Wall post", "wall", "https://vk.com/wall1_1", "vk_page")
    assert isinstance(registry.find(ref), WallResolver)


def test_enricher_plugin_comes_first(installed):
    assert isinstance(load_enrichers()[0], CopyEnricher)


@pytest.mark.parametrize(("name", "message"), [("broken", "failed to load"), ("wrong", "is not a")])
def test_bad_plugins(installed, tmp_path, name, message):
    with pytest.raises(ConfigError, match=message):
        create_backend(name, {}, tmp_path, "storage")


def test_unknown_backend_lists_plugins(installed, tmp_path):
    with pytest.raises(ConfigError, match="available: broken, local, memory, rclone, wrong"):
        create_backend("nope", {}, tmp_path, "storage")
