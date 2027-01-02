"""Prepare the release lines without writing to the lifecycle checkout."""

import re
import shutil
import subprocess

from .sources import (
    CATALOG,
    LIFECYCLE,
    ROOT,
    Source,
    digest,
    git,
    read_json,
    require,
    write_json,
)


def review_sources(tree, line, pages, directory, accepted):
    """Report known gaps in verifiedBy. Flag new missing paths against that revision."""
    checked = 0
    references = 0
    missing = {}
    groups = set(tree.files)
    for name in tree.files:
        while "/" in name:
            name = name.rsplit("/", 1)[0]
            groups.add(name)
    for page in pages:
        if not re.fullmatch(
            r"website/content/docs/(_index|(?:get-started|configure|security|operate|reference)/.+)\.md",
            page,
        ):
            continue
        checked += 1
        text = (directory / page.removeprefix("website/content/")).read_text()
        require(text.startswith("---\n") and "\n---\n" in text, f"missing front matter in {page}")
        header = text[4:].split("\n---\n", 1)[0] + "\n"
        listing = re.search(r"^verifiedBy:\n((?:  - .+\n)+)", header, re.MULTILINE)
        require(
            header.count("verifiedBy:") == int(bool(listing)),
            f"unsupported verifiedBy list in {page}",
        )
        if not listing:
            missing[page] = []
            continue
        for item in listing[1].splitlines():
            path = item[4:].strip()
            references += 1
            base, at, release = path.partition(" at ")
            if at:
                require(
                    line == "0.7.x" and release == LIFECYCLE["release"],
                    f"review cross-version evidence {path}",
                )
            if base not in groups:
                missing.setdefault(page, []).append(path)
    for page, paths in missing.items():
        require(
            accepted.get(page) == paths or (paths and set(paths) <= set(accepted.get(page, []))),
            f"review missing {line} source evidence in {page} {paths}",
        )
    if not tree.edits and tree.commit in (LIFECYCLE["commit"], LIFECYCLE["stableManual"]):
        require(missing == accepted, f"refresh source exceptions for {line}")
    return {
        "pages": checked,
        "references": references,
        "unresolved": sum(map(len, missing.values())),
        "withoutList": sum(not rows for rows in missing.values()),
    }


def stable_source(source, versions):
    """Allow manual updates while checking other changes against the reviewed release files."""
    refs = re.findall(r'^\s*sourceRef: "([^"]+)"', versions, flags=re.MULTILINE)
    require(len(refs) == 1, "expected one stable sourceRef")
    base = LIFECYCLE["stable"]
    commit = base if refs[0] == LIFECYCLE["release"] else refs[0]
    if source.commit == LIFECYCLE["commit"]:
        require(commit == LIFECYCLE["stableManual"], "review the stable manual commit")
    stable = Source(source.repo, commit)
    require(
        git(source.repo, "merge-base", base, stable.commit).decode().strip() == base,
        "the stable manual must descend from the release tag",
    )
    reviewed = LIFECYCLE["stableExtraBlobs"]
    extras = set()
    changed = git(source.repo, "diff", "--no-renames", "--name-only", "-z", base, stable.commit)
    for path in changed.decode().split("\0")[:-1]:
        if path in ("website/content/_index.md", "website/data/navigation.yaml"):
            continue
        if path.startswith("website/content/docs/") and path.endswith(".md"):
            continue
        # Compare Git object IDs without reading these files into the site.
        require(
            not path.startswith("website/") and path in reviewed,
            f"stable documentation commit also changes {path}",
        )
        require(stable.files.get(path) == "100644", f"unexpected stable file mode for {path}")
        blob = git(source.repo, "rev-parse", "--verify", f"{stable.commit}:{path}")
        require(blob.decode().strip() == reviewed[path], f"unreviewed stable change to {path}")
        extras.add(path)
    # Earlier manual-only revisions have no extra files. The pinned revision must match exactly.
    if extras or commit == LIFECYCLE["stableManual"]:
        require(extras == reviewed.keys(), "review the files outside the stable manual")
    return stable


def prepare(site, source):
    # Only the central renderer can provide templates, executable tools and Hugo config.
    shutil.copytree(ROOT / "renderer", site)
    for filename in ("navigation.yaml", "navigation_0_6_x.yaml", "version_lines.yaml"):
        source.copy("website/data/" + filename, site / "data" / filename)
    versions = (site / "data/version_lines.yaml").read_text()
    stable = stable_source(source, versions)
    require(
        source.read(".hugo-version").strip() == (ROOT / ".hugo-version").read_bytes().strip(),
        "Hugo version mismatch",
    )
    for path in (
        "generated/api-reference.md",
        "redirects/legacy_redirects.tsv",
        "static/CNAME",
        "static/.nojekyll",
    ):
        source.copy("website/" + path, site / path)
    tracked = {}
    shared_dates = {}
    accepted = read_json(CATALOG / "lifecycle-evidence.json")
    require(accepted["schemaVersion"] == 1, "unsupported source evidence catalog")
    evidence = {}
    for slug, tree, line, prefix in (
        ("content", source, "next", "website/content"),
        ("snapshots/0.6.x", source, "0_6_x", "website/snapshots/0.6.x"),
        ("release-lines/0.7.x/content", stable, "0_7_x", "website/content"),
    ):
        names = tree.markdown(prefix, site / slug)
        if line != "0_6_x":
            label = line.replace("_", ".")
            evidence[label] = review_sources(tree, label, names, site / slug, accepted[label])
        dates, revisions = tree.history(names, prefix)
        if line != "0_7_x":
            tracked[site / slug] = dates
            write_json(site / f"data/revisions_{line}.json", revisions)
        if line == "next":
            # The root site combines shared pages from main with the released manual.
            shared_dates = {k: v for k, v in dates.items() if not k.startswith("docs/")}
        if line == "0_7_x":
            dates = {
                **shared_dates,
                **{k: v for k, v in dates.items() if k.startswith("docs/")},
            }
        write_json(site / f"data/lastmod_{line}.json", dates)
    stable.copy("website/data/navigation.yaml", site / "release-lines/data/navigation_0_7_x.yaml")
    subprocess.run(
        ["bash", site / "scripts/sync-api-reference.sh", "--check"], cwd=site, check=True
    )
    # Reconstruct Git timestamps only for the paths tracked by the publisher.
    # Run the generator check first, while all pages still match their source bytes.
    for folder, entries in tracked.items():
        for name, date in entries.items():
            path = folder / name
            text = path.read_text()
            require(text.startswith("---\n") and date, f"missing date or front matter in {name}")
            header = text.split("\n---", 1)[0]
            require(
                not re.search(r"^lastmod:", header, re.MULTILINE), f"conflicting date in {name}"
            )
            path.write_text(f'---\nlastmod: "{date}"\n' + text[4:])
    return evidence, stable.commit


def redirect(site, dest):
    # Resolve known aliases only in the staged ledger. Keep every legacy entry point.
    ledger = site / "redirects/legacy_redirects.tsv"
    catalog = read_json(CATALOG / "redirects.json")
    require(digest(ledger.read_bytes()) == catalog["ledgerSha256"], "review new redirect ledger")
    text = ledger.read_text()
    for path, (old, target) in catalog["overrides"].items():
        before = "\n" + path + "\t" + old + "\t"
        require(text.count(before) == 1, f"stale redirect override {path}")
        text = text.replace(before, "\n" + path + "\t" + target + "\t")
    ledger.write_text(text)
    command = ["bash", site / "scripts/apply-legacy-redirects.sh", "--destination", dest]
    subprocess.run(command, cwd=site, check=True)
    subprocess.run([*command, "--check"], cwd=site, check=True)
