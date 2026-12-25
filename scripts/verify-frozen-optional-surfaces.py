"""Verify absent components behind CVE-2026-137940 and CVE-2026-145808."""

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
from shutil import copyfileobj
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REVIEWED_PACKS = {
    "engine-cpu-py313": ("20", 358824282, "f9bafdb57925f990227c6633eb3aafc69df116640720586b254c92ccfec30e0b"),
    "engine-cuda128-py313": ("22", 3197545765, "039dda0ac9c41253c7c847cd5371d0081760e2d1d7fca6ac13cfe4d8cf5cbb5a"),
    "engine-vision-onnx": ("10", 104512881, "233733c12b587d36e66052bf2d401e23d1a7be0ccffcfdbeaf522c8eaed99647"),
}
REVIEW_EXPIRES = date(2027, 1, 31)


def contains_image_math(name):
    normalized = name.casefold().replace("\\", "/").rsplit("/", 1)[-1]
    if normalized.startswith("pil."):
        normalized = normalized[4:]
    return normalized.split(".", 1)[0] in {"imagemath", "_imagingmath"}


def check_names(names):
    for name in names:
        if contains_image_math(name):
            raise ValueError(f"Unsupported Pillow ImageMath component in shipped payload: {name}")
        normalized = name.casefold().replace("\\", ".").replace("/", ".")
        if any(component in normalized for component in (
            "transformers.cli.serving", "transformers.commands.serving", "transformers-cli.exe",
        )):
            raise ValueError(f"Unsupported Transformers serving component in shipped payload: {name}")


def check_catalog(packs, *, reviewed_on):
    if reviewed_on > REVIEW_EXPIRES:
        raise ValueError("Optional component exclusion review expired; refresh the dependency review.")
    for key, expected in REVIEWED_PACKS.items():
        entry = packs[key]
        if (entry["version"], entry["download_size"], entry["sha256"]) != expected:
            raise ValueError(f"Resource archive differs from the inspected baseline: {key}")


def check_executable(executable):
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(executable))
    check_names(archive.toc)
    embedded = [name for name in archive.toc if name.endswith(".pyz")]
    if not embedded:
        raise ValueError(f"No embedded Python module inventory: {executable.name}")
    for name in embedded:
        check_names(archive.open_embedded_archive(name).toc)


def check_resource(key, package):
    with package.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if (package.stat().st_size, sha) != REVIEWED_PACKS[key][1:]:
        raise ValueError(f"Resource archive failed SHA-256 and size verification: {key}")
    with ZipFile(package) as archive:
        names = archive.namelist()
        check_names(names)
        exes = [name for name in names if name.rsplit("/", 1)[-1] == "HaizFlowEngine.exe"]
        if len(exes) != 1:
            raise ValueError(f"Expected one frozen engine executable: {key}")
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as parent:
            executable = Path(parent) / "HaizFlowEngine.exe"
            with archive.open(exes[0]) as source, executable.open("wb") as target:
                copyfileobj(source, target)
            check_executable(executable)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--engine-archive", action="append", default=[], metavar="PACK_ID=ZIP")
    args = parser.parse_args()
    try:
        if args.artifact is None:
            catalog = json.loads((ROOT / "runtime/resource-pack-manifest.json").read_text("utf-8"))
            check_catalog(catalog["packs"], reviewed_on=date.today())
        for descriptor in args.engine_archive:
            key, path = descriptor.split("=", maxsplit=1)
            check_resource(key, Path(path))
            print(f"Verified optional component exclusions: {key}")
        if args.artifact is not None:
            check_names(path.relative_to(args.artifact).as_posix() for path in args.artifact.rglob("*"))
            check_executable(args.artifact / "HaizFlowCore.exe")
            print("Verified optional component exclusions: HaizFlowCore")
        else:
            print("Resource catalog matches the reviewed archives.")
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Frozen optional component exclusion check failed: {error}\n")


if __name__ == "__main__":
    main()
