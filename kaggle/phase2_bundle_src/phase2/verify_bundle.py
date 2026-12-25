"""Verify an extracted Phase 2B bundle against its MANIFEST.json. Offline: needs no git and no network.

Checks, for every manifest entry: the file exists, byte size, SHA-256, and the git blob id recomputed from
the bytes (so it can be compared with ``git rev-parse <commit>:<path>`` on the source commit). Also checks
that no unlisted file is present, that MANIFEST.sha256 agrees with the manifest, and (optionally) that the
manifest names the commit you expect.

Usage:  python phase2/verify_bundle.py [--expect-commit <40-hex>]
Exit status 0 only if ``problems: 0``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEX40 = re.compile(r"^[0-9a-f]{40}$")
MANIFEST_FILES = ("MANIFEST.json", "MANIFEST.sha256")
# runtime artefacts that appear when tests are run inside the bundle; reported as ignored, not as problems
IGNORED_PARTS = {"__pycache__", ".pytest_cache"}


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 - git object id, not security


def verify(root: Path, expect_commit: str | None = None) -> tuple[list[tuple[str, str]], dict]:
    problems: list[tuple[str, str]] = []
    mpath = root / "MANIFEST.json"
    if not mpath.is_file():
        return [("missing", "MANIFEST.json")], {}
    raw = mpath.read_bytes()
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [("manifest_unreadable", str(exc))], {}

    if manifest.get("format_version") != 2:
        problems.append(("unsupported_manifest_format", str(manifest.get("format_version"))))
    commit, tree = manifest.get("source_commit"), manifest.get("source_tree")
    for name, val in (("source_commit", commit), ("source_tree", tree)):
        if not isinstance(val, str) or not HEX40.match(val):
            problems.append(("manifest_field_invalid", name))
    if expect_commit and commit != expect_commit:
        problems.append(("commit_mismatch", f"manifest={commit} expected={expect_commit}"))

    files = manifest.get("files") or []
    if not files:
        problems.append(("manifest_has_no_files", ""))
    if manifest.get("file_count") != len(files):
        problems.append(("file_count_mismatch", f"{manifest.get('file_count')} != {len(files)}"))

    listed: set[str] = set()
    for f in files:
        rel = f.get("bundle_path", "")
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            problems.append(("bad_path_in_manifest", rel))
            continue
        if rel in listed:
            problems.append(("duplicate_entry", rel))
        listed.add(rel)
        p = root / rel
        if not p.is_file():
            problems.append(("missing", rel))
            continue
        data = p.read_bytes()
        if len(data) != f.get("bytes"):
            problems.append(("size_mismatch", rel))
        if hashlib.sha256(data).hexdigest() != f.get("sha256"):
            problems.append(("sha256_mismatch", rel))
        blob = f.get("git_blob")
        if blob is not None and git_blob_id(data) != blob:
            problems.append(("git_blob_mismatch", rel))

    present: set[str] = set()
    ignored = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if set(rel_parts) & IGNORED_PARTS:
            ignored += 1
            continue
        present.add("/".join(rel_parts))
    for extra in sorted(present - listed - set(MANIFEST_FILES)):
        problems.append(("unlisted_file", extra))

    sha_path = root / "MANIFEST.sha256"
    if not sha_path.is_file():
        problems.append(("missing", "MANIFEST.sha256"))
    else:
        side: dict[str, str] = {}
        for line in sha_path.read_text(encoding="utf-8").splitlines():
            digest, _, rel = line.partition("  ")
            side[rel] = digest
        expected = {f["bundle_path"]: f["sha256"] for f in files if "bundle_path" in f}
        expected["MANIFEST.json"] = hashlib.sha256(raw).hexdigest()
        if side != expected:
            diff = sorted(set(side) ^ set(expected)) or sorted(k for k in expected if side.get(k) != expected[k])
            problems.append(("manifest_sha256_disagrees", ", ".join(diff[:5])))

    info = {"commit": commit, "tree": tree, "files": len(files), "ignored_runtime_files": ignored}
    return problems, info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--expect-commit", default=None, help="40-hex commit the bundle must have been built from")
    ap.add_argument("--root", default=str(ROOT), help="extracted bundle directory (default: this bundle)")
    args = ap.parse_args(argv)
    problems, info = verify(Path(args.root), args.expect_commit)
    print(f"source commit: {info.get('commit')}  tree: {info.get('tree')}")
    print(f"checked {info.get('files', 0)} files; problems: {len(problems)}")
    for kind, detail in problems:
        print("  ", kind, detail)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
