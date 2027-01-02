"""Refresh the matching app base image pins in both deployment Dockerfiles."""

import re
import subprocess
from pathlib import Path

FILES = tuple(
    Path("deploy/docker") / name for name in ("python-base.Dockerfile", "app.multiarch.Dockerfile")
)
NAMES = (b"PYTHON_IMAGE", b"NODE_IMAGE", b"UBUNTU_IMAGE")
DIGEST = rb"sha256:[0-9a-f]{64}"
INDEX_TYPES = {
    b"application/vnd.oci.image.index.v1+json",
    b"application/vnd.docker.distribution.manifest.list.v2+json",
}


def declarations(path: Path, data: bytes) -> dict[bytes, re.Match[bytes]]:
    matches = {}
    for name in NAMES:
        arg = rb"^[ \t]*(?i:ARG)[ \t]+" + name + rb"\b"
        matches_for_name = list(re.finditer(arg, data, re.MULTILINE))
        if len(matches_for_name) != 1:
            raise ValueError(f"{path}: expected exactly one ARG {name.decode()}")
        value = re.compile(
            rb"=([\w./:-]+:[\w.-]+)@(" + DIGEST + rb")[ \t]*\r?$", re.MULTILINE
        ).match(data, matches_for_name[0].end())
        if value is None:
            raise ValueError(f"{path}: invalid tagged pin for {name.decode()}")
        matches[name] = value
    return matches


def resolve(tag: bytes) -> bytes:
    report = subprocess.check_output(["docker", "buildx", "imagetools", "inspect", tag.decode()])
    # Platform descriptors follow the header in the Manifests section.
    header = report.partition(b"\nManifests:")[0]
    fields = dict(line.split(None, 1) for line in header.splitlines() if len(line.split()) == 2)
    digest = fields.get(b"Digest:", b"")
    if fields.get(b"MediaType:") not in INDEX_TYPES or not re.fullmatch(DIGEST, digest):
        raise ValueError(f"{tag.decode()}: expected a multi-platform index digest")
    return digest


def main() -> None:
    contents = [path.read_bytes() for path in FILES]
    pins = [declarations(path, data) for path, data in zip(FILES, contents, strict=True)]
    for name in NAMES:
        if pins[0][name].groups() != pins[1][name].groups():
            raise ValueError(f"Dockerfiles disagree on {name.decode()}")

    tags = dict.fromkeys(match[1] for match in pins[0].values())
    resolved = {tag: resolve(tag) for tag in tags}
    for path, data, matches in zip(FILES, contents, pins, strict=True):
        updated = data
        for match in matches.values():
            start, end = match.span(2)
            updated = updated[:start] + resolved[match[1]] + updated[end:]
        if updated != data:
            path.write_bytes(updated)


if __name__ == "__main__":
    main()
