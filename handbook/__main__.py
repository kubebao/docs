"""Build the OpenBao Operator handbook from a local Git repository."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import check, lifecycle
from .sources import (
    LIFECYCLE,
    ROOT,
    digest,
    git,
    read_json,
    require,
    select,
    write_json,
)


def command():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hugo", default=os.environ.get("HUGO", "hugo"))
    parser.add_argument(
        "--edit", action="store_true", help="preview tracked Markdown edits in website/content"
    )
    parser.add_argument(
        "--compare-pages",
        action="store_true",
        help="compare the pinned build with its published Pages snapshot",
    )
    parser.add_argument(
        "--serve", action="store_true", help="serve the checked output on the loopback interface"
    )
    parser.add_argument("--port", type=int, default=1313)
    return parser.parse_args()


def toolchain(binary):
    path = shutil.which(binary)
    version = (ROOT / ".hugo-version").read_text().strip()
    require(path, f"provide Hugo {version} with HUGO=/path/to/hugo")
    label = subprocess.check_output([path, "version"], text=True).split()[1]
    require(
        re.fullmatch(r"v" + re.escape(version) + r"(-[^+]+)?\+extended(?:\+.*)?", label),
        f"expected Hugo Extended {version}, got {label}",
    )
    return path, label


def inventory(root):
    result = {}
    seen = set()
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        require(
            name.casefold() not in seen and not path.is_symlink(),
            f"duplicate or linked output {name}",
        )
        seen.add(name.casefold())
        if path.is_file():
            raw = path.read_bytes()
            if path.suffix in (".html", ".md", ".js", ".css", ".json", ".txt", ".yaml", ".xml"):
                # The frozen cluster API describes the operator-managed unseal file URI.
                text = raw.replace(b"file:///etc/bao/unseal/key", b"")
                for marker in (b"/Users/", b"/.t3/", b"file://"):
                    require(marker not in text, f"local content in {name}")
            result[name] = digest(raw)
    return result


def promote(staged, output):
    """Replace only a previous generated preview. Restore it if installation fails."""
    previous = staged.parent / "previous"
    require(not output.is_symlink(), "linked build output")
    if output.exists():
        manifest = output / "build.json"
        require(manifest.is_file() and not manifest.is_symlink(), "unrecognized output directory")
        previous_build = read_json(manifest)
        require(
            isinstance(previous_build, dict)
            and previous_build.get("localPreview") is True
            and previous_build.get("schemaVersion") == 1,
            "refusing to replace an unknown build",
        )
        output.rename(previous)
    try:
        staged.rename(output)
    except OSError:
        if previous.exists():
            previous.rename(output)
        raise


def assemble(args, source, work):
    binary, version = toolchain(args.hugo)
    docs = work / "website"
    staged = work / "verified"
    root = staged / "site"
    staged.mkdir()
    evidence, stable_commit = lifecycle.prepare(docs, source)
    subprocess.run(
        [
            binary,
            "--source",
            docs,
            "--destination",
            root,
            "--noBuildLock",
            "--panicOnWarning",
            "--minify",
        ],
        check=True,
    )
    lifecycle.redirect(docs, root)
    documents = check.read_site(root)
    check.inspect_site(docs, root, documents)
    parity = check.compare_lifecycle(source.repo, root, documents) if args.compare_pages else None
    content = inventory(root)
    body = "".join(f"{h}  {p}\n" for p, h in sorted(content.items()))
    digest_all = digest(body.encode())
    (staged / "SHA256SUMS").write_text(body)
    renderer = git(ROOT, "rev-parse", "HEAD").decode().strip()
    modified = bool(git(ROOT, "status", "--porcelain", "--untracked-files=normal"))
    meta = {
        "schemaVersion": 1,
        "localPreview": True,
        "renderer": renderer,
        "modified": modified,
        "hugo": version,
        "python": sys.version.split()[0],
        "release": LIFECYCLE["release"],
        "stable": stable_commit,
        "inputs": {"lifecycle": source.commit},
        "editedFiles": {path: digest(raw) for path, raw in source.edits.items()},
        "html": len(documents),
        "pages": LIFECYCLE["pages"] if args.compare_pages else None,
        "lifecycleComparison": parity,
        "lifecycleEvidence": evidence,
        "siteSHA256": digest_all,
    }
    write_json(staged / "build.json", meta)
    return meta


def main():
    args = command()
    require(1 <= args.port <= 65535, "invalid preview port")
    commit = os.environ.get("LIFECYCLE_COMMIT", LIFECYCLE["commit"])
    pinned = commit == LIFECYCLE["commit"]
    require(
        not args.compare_pages or (pinned and not args.edit),
        "compare only the pinned build. Unset LIFECYCLE_COMMIT and EDIT for make check",
    )
    source = select(os.environ.get("LIFECYCLE_REPO"), commit)
    if args.edit:
        source.preview_edits()
        name = "author"
    elif args.compare_pages:
        name = "compatibility"
    else:
        name = "pinned" if pinned else "candidate"
    parent = ROOT / ".build"
    require(not parent.is_symlink(), "linked build directory")
    parent.mkdir(exist_ok=True)
    output = parent / name
    with tempfile.TemporaryDirectory(prefix=f".{name}-", dir=parent) as tmp:
        work = Path(tmp)
        meta = assemble(args, source, work)
        promote(work / "verified", output)
    print(f"OpenBao Operator {source.commit}")
    if args.edit:
        print(f"Author preview with {len(source.edits)} changed Markdown files")
    if args.compare_pages:
        print(f"Compared with Pages {LIFECYCLE['pages']}")
    for line, review in meta["lifecycleEvidence"].items():
        print(
            f"{line} has {review['unresolved']} known unresolved references "
            f"and {review['withoutList']} pages without a verifiedBy list"
        )
    print(f"Renderer {meta['renderer']}" + (" (working tree)" if meta["modified"] else ""))
    print(f"Hugo {meta['hugo']} · {meta['html']} pages · {meta['siteSHA256']}")
    print(f"Local {name} site at {output / 'site'}")
    if args.serve:
        handler = partial(SimpleHTTPRequestHandler, directory=output / "site")
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            print(f"Preview on http://127.0.0.1:{args.port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as err:
        sys.exit(f"Documentation build stopped. {err}")
