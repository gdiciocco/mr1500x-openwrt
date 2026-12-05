"""Package the committed installer and only the three checked factory recipe files."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import zipfile

import portable_factory
import portable_prepare


def package(repo, revision, donor_path, factory_data, output):
    donor = portable_prepare.firmware_bin_or_zip(
        portable_prepare.read_bounded(donor_path, portable_prepare.MAX_FIRMWARE_BYTES))
    portable_factory.build(donor, factory_data)
    if output.exists():
        raise FileExistsError(output)
    prefix = output.stem + "/"
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        archive = Path(temp) / "kit.zip"
        subprocess.run(["git", "-C", str(repo), "archive", "--format=zip", "--prefix=" + prefix,
                        "-o", str(archive), revision], check=True)
        with zipfile.ZipFile(archive, "a", compression=zipfile.ZIP_DEFLATED) as kit:
            for name in (portable_factory.TEMPLATE_NAME, portable_factory.BLOCKS_NAME, portable_factory.RECIPE_NAME):
                target = prefix + "release-data/" + name
                if target in kit.namelist():
                    raise ValueError(f"Factory asset already present in Git: {name}")
                kit.write(factory_data / name, target)
        archive.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--donor", type=Path, required=True)
    parser.add_argument("--factory-data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    package(Path(__file__).resolve().parents[1], args.revision, args.donor, args.factory_data,
            args.output.resolve())
