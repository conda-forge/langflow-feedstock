"""Check that recipe.yaml's *_version context pins match the `version` declared
in the corresponding pyproject.toml inside the upstream source tarball.

langflow-sdk and the lfx-* bundles are versioned independently of langflow
itself (see the comment above these pins in recipe.yaml's context block), so
nothing else keeps them in sync with upstream -- a release can bump one of
these pyproject.toml files without anyone noticing recipe.yaml is now stale.
"""

import argparse
import re
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path

RECIPE_DIR = Path(__file__).parent
RECIPE_YAML = RECIPE_DIR / "recipe.yaml"

# component name -> (context key, path relative to the tarball's top-level
# dir) of the pyproject.toml whose [project].version must match that
# context value.
COMPONENTS = {
    "sdk": ("sdk_version", "src/sdk/pyproject.toml"),
    "duckduckgo": ("duckduckgo_version", "src/bundles/duckduckgo/pyproject.toml"),
    "arxiv": ("arxiv_version", "src/bundles/arxiv/pyproject.toml"),
    "ibm": ("ibm_version", "src/bundles/ibm/pyproject.toml"),
    "docling": ("docling_version", "src/bundles/docling/pyproject.toml"),
}


def load_context():
    text = RECIPE_YAML.read_text()
    context = {}
    for key in ("version", *(context_key for context_key, _ in COMPONENTS.values())):
        match = re.search(rf'^\s*{key}:\s*"([^"]+)"\s*$', text, re.MULTILINE)
        if match is None:
            sys.exit(f"check_versions.py: could not find {key!r} in {RECIPE_YAML}")
        context[key] = match[1]
    return context


def tarball_version(tar, member_suffix):
    for member in tar.getmembers():
        if member.name.split("/", 1)[-1] == member_suffix:
            data = tomllib.loads(tar.extractfile(member).read().decode("utf-8"))
            return data["project"]["version"]
    sys.exit(f"check_versions.py: {member_suffix!r} not found in tarball")


def actual_versions_from_tarball(tarball_path, targets):
    with tarfile.open(tarball_path, "r:gz") as tar:
        return {key: tarball_version(tar, path) for key, path in targets.values()}


def actual_versions_from_src_dir(src_dir, targets):
    versions = {}
    for key, path in targets.values():
        pyproject = src_dir / path
        if not pyproject.exists():
            sys.exit(f"check_versions.py: {pyproject} not found")
        versions[key] = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    return versions


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "component",
        nargs="?",
        choices=sorted(COMPONENTS),
        help="only check this component's version pin; default: check all of them",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--src-dir",
        type=Path,
        help="check against pyproject.toml files already extracted here (e.g. the build "
        "source tree), instead of downloading a tarball",
    )
    source.add_argument(
        "--tarball",
        type=Path,
        help="check against this local source tarball instead of downloading one",
    )
    args = parser.parse_args()

    targets = {args.component: COMPONENTS[args.component]} if args.component else COMPONENTS

    context = load_context()

    if args.src_dir is not None:
        actual = actual_versions_from_src_dir(args.src_dir, targets)
    elif args.tarball is not None:
        actual = actual_versions_from_tarball(args.tarball, targets)
    else:
        url = f"https://github.com/langflow-ai/langflow/archive/refs/tags/v{context['version']}.tar.gz"
        print(f"check_versions.py: downloading {url}")
        tmp = tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False)
        tmp.close()
        tarball_path = Path(tmp.name)
        try:
            urllib.request.urlretrieve(url, tarball_path)
            actual = actual_versions_from_tarball(tarball_path, targets)
        finally:
            tarball_path.unlink(missing_ok=True)

    mismatches = []
    for key, path in targets.values():
        expected = context[key]
        got = actual[key]
        status = "ok" if got == expected else "MISMATCH"
        print(f"  [{status}] {key} = {expected!r}  (pyproject.toml: {got!r})")
        if got != expected:
            mismatches.append((key, path, expected, got))

    if mismatches:
        print(f"\ncheck_versions.py: pins out of sync with v{context['version']}:")
        for key, path, expected, actual in mismatches:
            print(f"  context.{key} = {expected!r}, but {path} declares version {actual!r}")
        sys.exit(1)

    print(f"\ncheck_versions.py: all pins match v{context['version']}.")


if __name__ == "__main__":
    main()
