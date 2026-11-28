"""Align SideStore's embedded OpenSSL frameworks and check the serialized IPA."""
import argparse
import hashlib
import plistlib
import shutil
from pathlib import Path
from zipfile import ZipFile

FRAMEWORK = Path("Frameworks/OpenSSL.framework")
LOCATIONS = (
    FRAMEWORK,
    Path("Frameworks/SideStoreApp.framework") / FRAMEWORK,
    Path("PlugIns/LiveWidgetExtension.appex") / FRAMEWORK,
)


def version(directory):
    with (directory / "Info.plist").open("rb") as handle:
        info = plistlib.load(handle)
    return tuple(int(part) for part in info["CFBundleShortVersionString"].split("."))


def stage(app):
    app = app.resolve()
    source = app / FRAMEWORK
    pinned_version = version(source)
    destinations = [app / path for path in LOCATIONS[1:]]
    for dest in destinations:
        if dest.resolve() != dest:
            raise ValueError(f"Unexpected symlink in framework path: {dest}")
        if version(dest) > pinned_version:
            raise ValueError(f"{dest} is newer than the app pin; review the dependency")
    for dest in destinations:
        shutil.rmtree(dest)
        shutil.copytree(source, dest, symlinks=True)


def verify(ipa):
    app = Path("Payload/LiveContainer.app")
    expected = {(app / path / "OpenSSL").as_posix() for path in LOCATIONS}
    with ZipFile(ipa) as archive:
        binaries = [name for name in archive.namelist() if name.endswith("/OpenSSL.framework/OpenSSL")]
        if sorted(binaries) != sorted(expected):
            raise ValueError(f"Unexpected OpenSSL layout in {ipa}: {binaries}")
        main = (app / FRAMEWORK / "OpenSSL").as_posix()
        digest = hashlib.sha256(archive.read(main)).hexdigest()
        for name in binaries:
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError(f"Embedded OpenSSL differs from the main app: {name}")
        print(f"Verified {len(binaries)} packaged OpenSSL binaries: SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("stage", "verify"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.operation == "stage":
        stage(args.path)
    else:
        verify(args.path)
