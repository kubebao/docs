"""Read explicitly selected files from immutable local Git objects."""

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://docs.kubebao.org"
CATALOG = ROOT / "catalog"


class Invalid(ValueError):
    """An input or generated artifact cannot be used."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


LIFECYCLE = read_json(CATALOG / "lifecycle.json")


def safe_path(name):
    require(
        isinstance(name, str)
        and re.fullmatch(r"[a-zA-Z0-9._/-]+", name)
        and all(part not in ("", ".", "..") for part in name.split("/")),
        f"invalid relative filename {name!r}",
    )
    return name


def git_env():
    return {
        **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    }


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), "--literal-pathspecs", *args],
        env=git_env(),
    )


@dataclass
class Source:
    repo: Path
    commit: str

    def __post_init__(self):
        require(self.repo.is_dir(), f"missing repository {self.repo}")
        require(
            isinstance(self.commit, str) and re.fullmatch(r"[0-9a-f]{40}", self.commit),
            "use a full Git commit ID",
        )
        require(
            git(self.repo, "cat-file", "-t", self.commit).strip() == b"commit",
            f"{self.commit} is not a commit",
        )
        entries = git(self.repo, "ls-tree", "-rz", self.commit).split(b"\0")
        self.files = {}
        self.edits = {}
        for entry in entries:
            if entry:
                info, name = entry.split(b"\t", 1)
                self.files[name.decode()] = info.split()[0].decode()

    def read(self, name):
        safe_path(name)
        mode = self.files.get(name)
        require(mode in ("100644", "100755"), f"missing or non-regular input {name}")
        if name in self.edits:
            return self.edits[name]
        return git(self.repo, "cat-file", "blob", f"{self.commit}:{name}")

    def preview_edits(self):
        """Overlay tracked Markdown from the selected working tree for this build only."""
        require(not self.edits, "working copy already selected")
        head = git(self.repo, "rev-parse", "HEAD").decode().strip()
        require(head == self.commit, "select the checked-out commit to preview local edits")
        names = [
            name
            for name in self.files
            if name.startswith("website/content/") and name.endswith(".md")
        ]
        root = self.repo.resolve()
        for name in names:
            path = root / safe_path(name)
            require(
                path.resolve() == path and path.is_file() and not path.stat().st_mode & 0o111,
                f"expected a regular Markdown source at {name}",
            )
            raw = path.read_bytes()
            if raw != self.read(name):
                self.edits[name] = raw

    def copy(self, name, path):
        data = self.read(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def markdown(self, prefix, destination):
        """The reviewed lifecycle input includes three lines and shared pages."""
        selected = sorted(k for k in self.files if k.startswith(prefix + "/") and k.endswith(".md"))
        require(selected, f"no pages at {prefix}")
        for key in selected:
            self.copy(key, destination / key.removeprefix(prefix + "/"))
        return selected

    def history(self, names, prefix):
        """Record the last change to each page without staging a second Git checkout."""
        dates = {}
        revisions = {}
        for name in names:
            entry = git(self.repo, "log", "-1", "--format=%aI %H", self.commit, "--", name)
            date, _, revision = entry.decode().strip().partition(" ")
            require(date and revision, f"missing history for {name}")
            relative = name.removeprefix(prefix + "/")
            dates[relative] = date
            if name not in self.edits:
                revisions[relative] = revision
        return dates, revisions


def select(repo, commit):
    require(repo, "set LIFECYCLE_REPO to a full openbao-operator clone")
    source = Source(Path(repo).expanduser().resolve(), commit)
    require(
        git(source.repo, "rev-parse", "--is-shallow-repository").strip() == b"false",
        "use a full clone for page dates and revision IDs",
    )
    tag = git(
        source.repo, "rev-parse", "--verify", "refs/tags/" + LIFECYCLE["release"] + "^{commit}"
    )
    require(tag.decode().strip() == LIFECYCLE["stable"], "unexpected release tag commit")
    return source
