import re
import subprocess
from pathlib import Path

import pytest

from tools import refresh_app_base_digests as updater

INDEX = b"sha256:" + b"a" * 64
PLATFORM = b"sha256:" + b"b" * 64


@pytest.fixture
def copies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, ...]:
    for path in updater.FILES:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes().replace(b"\n", b"\r\n") + b"# untouched " + PLATFORM)
    monkeypatch.chdir(tmp_path)
    return updater.FILES


def inspect(args: list[str]) -> bytes:
    assert args[:-1] == ["docker", "buildx", "imagetools", "inspect"]
    return (
        b"MediaType: application/vnd.oci.image.index.v1+json\nDigest: "
        + INDEX
        + b"\n\nManifests:\n  Name: example@"
        + PLATFORM
    )


def test_refresh(copies: tuple[Path, ...], monkeypatch: pytest.MonkeyPatch) -> None:
    original = [path.read_bytes() for path in copies]
    calls = []

    def record(args: list[str]) -> bytes:
        calls.append(args[-1])
        return inspect(args)

    monkeypatch.setattr(subprocess, "check_output", record)
    for _ in range(2):
        calls.clear()
        updater.main()
        assert len(set(calls)) == len(calls) == 3
        for path, data in zip(copies, original, strict=True):
            expected, count = re.subn(
                rb"(?m)^(ARG (?:PYTHON|NODE|UBUNTU)_IMAGE=[^@\r\n]+@)sha256:[0-9a-f]{64}",
                rb"\g<1>" + INDEX,
                data,
            )
            assert count == 3
            assert path.read_bytes() == expected


@pytest.mark.parametrize("fault", ["pin", "tag", "duplicate", "missing", "inspect", "digest"])
def test_failure_preserves_files(
    fault: str, copies: tuple[Path, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = copies[1]
    data = path.read_bytes()
    line = next(line for line in data.splitlines() if line.startswith(b"ARG NODE_IMAGE="))
    changes = {
        "pin": line.split(b"@")[0] + b"@" + PLATFORM,
        "tag": line.replace(b"node:", b"node:other-"),
        "duplicate": line + b"\r\nARG NODE_IMAGE",
        "missing": b"# removed",
    }
    path.write_bytes(data.replace(line, changes.get(fault, line)))
    before = [path.read_bytes() for path in copies]

    def resolve(args: list[str]) -> bytes:
        if args[-1].startswith("ubuntu:"):
            if fault == "inspect":
                raise subprocess.CalledProcessError(1, args)
            if fault == "digest":
                return inspect(args).replace(INDEX, INDEX.upper())
        return inspect(args)

    monkeypatch.setattr(subprocess, "check_output", resolve)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        updater.main()
    assert [path.read_bytes() for path in copies] == before
