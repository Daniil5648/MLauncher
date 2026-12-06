import hashlib
import io
import tempfile
from pathlib import Path

from core.installer import InstallError, install
from core.pack import Mod, Pack

URL = "https://cdn.modrinth.com/data/P/versions/V/a.jar"


def mod(name="a.jar", data=b"hello", url=URL, sha=None):
    return Mod("P", "V", "1", name, url, sha or hashlib.sha512(data).hexdigest(), True)


class FakeNet:
    """Подменяет сеть: отдаёт заданные байты и считает обращения."""

    def __init__(self, data=b"hello"):
        self.data, self.calls = data, 0

    def __call__(self, url):
        self.calls += 1
        return io.BytesIO(self.data)


def run(mods, net, existing=None):
    folder = Path(tempfile.mkdtemp())
    for name, data in (existing or {}).items():
        (folder / name).write_bytes(data)
    report = install(Pack("t", "1.21.1", "fabric", mods), folder, net, log=lambda m: None)
    return folder, report


def test_downloads_and_verifies():
    folder, r = run([mod()], FakeNet())
    assert r.installed == ["a.jar"] and r.problems == []
    assert (folder / "a.jar").read_bytes() == b"hello"
    assert not list(folder.glob("*.part"))


def test_hash_mismatch_leaves_nothing():
    folder, r = run([mod()], FakeNet(b"evil"))
    assert r.installed == [] and "хеш не совпал" in r.problems[0]
    assert list(folder.iterdir()) == []


def test_existing_same_file_is_skipped_without_network():
    net = FakeNet()
    _, r = run([mod()], net, existing={"a.jar": b"hello"})
    assert r.skipped == ["a.jar"] and net.calls == 0


def test_existing_different_file_is_not_touched():
    folder, r = run([mod()], FakeNet(), existing={"a.jar": b"mine"})
    assert (folder / "a.jar").read_bytes() == b"mine" and len(r.problems) == 1


def test_bad_filename_and_foreign_url_are_rejected():
    net = FakeNet()
    _, r = run([mod(name="../evil.jar"), mod(name="b.jar", url="https://evil.example/b.jar")], net)
    assert len(r.problems) == 2 and net.calls == 0


def test_one_failure_does_not_stop_others():
    folder, r = run([mod(name="bad.jar", sha="00"), mod(name="a.jar")], FakeNet())
    assert r.installed == ["a.jar"] and len(r.problems) == 1


def test_missing_folder_raises():
    try:
        install(Pack("t", "1.21.1", "fabric", [mod()]), "/no/such/dir", FakeNet(), log=lambda m: None)
    except InstallError:
        return
    raise AssertionError("ожидали InstallError")
