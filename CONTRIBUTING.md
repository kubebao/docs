# Contribute to the OpenBao Operator handbook

Change prose, examples, navigation and API reference sources in
[openbao-operator](https://github.com/kubebao/openbao-operator/tree/main/website).
Follow its [editorial guide](https://github.com/kubebao/openbao-operator/blob/main/website/EDITORIAL.md).
Change the presentation and local build here.

## Preview a change

[Set up the two checkouts](README.md#run-the-compatibility-check) first.
Use a full operator commit ID to preview a different revision.
If the candidate pins a stable documentation fix, fetch that commit in the operator clone first.
The commit must descend from the release tag in the [catalog](catalog/lifecycle.json).
You can preview changes to the manual Markdown, homepage Markdown and manual navigation.
Other changes under `website/` fail the build. If the commit changes files outside
`website/`, those changes must exactly match the reviewed files in `stableExtraBlobs`.
The preview records the selected commit in `build.json`.

```sh
revision=$(git -C "$LIFECYCLE_REPO" rev-parse HEAD)
make docs-build LIFECYCLE_COMMIT="$revision"
```

To include local edits to existing Markdown files, run the following command
with the same checkout and revision.

```sh
make docs-serve LIFECYCLE_COMMIT="$revision" EDIT=1
```

Author mode reads tracked Markdown under `website/content/` once. It omits the
revision label for an edited page. Commit new pages, renames, deletions and
navigation changes in the operator repository before previewing them. Local
edits to release snapshots, layouts or scripts in that checkout have no effect.

Each build replaces its own output only after validation succeeds. A failed
build leaves the last successful output in place.

| Build | Site directory |
| --- | --- |
| Default build or preview | `.build/pinned/site/` |
| Different operator commit | `.build/candidate/site/` |
| Local Markdown edits | `.build/author/site/` |
| Published site comparison | `.build/compatibility/site/` |

## Check a renderer change

1. Edit [layouts](renderer/layouts/), [assets](renderer/assets/) or the
   [assembler](handbook/). Keep product prose in the operator repository.
2. Run `make test` to check source selection, URL handling and output replacement.
3. Run `make check` without overrides. It runs the tests, renders all three
   lines and compares them with the Pages snapshot. A candidate or author
   preview cannot replace this comparison.
4. For a presentation change, check the affected pages at narrow and wide
   widths. Follow the version switcher and search results. Verify keyboard
   focus and compare a copied command with the Markdown source.
5. Sign off commits with `git commit -s`. Include the revisions, check results
   and any intended output differences in the pull request.

### Compatibility contract

The assembler reads Git objects from the operator clone. It uses this
repository's Hugo configuration, templates, assets and scripts. It checks the
generated API pages before adding Git dates to the temporary copy.

The comparison covers every HTML route in the published root site. The
`edge/` and `nightly/` trees have separate publishers. The check preserves
canonical URLs, existing anchors, headings with IDs, final redirect targets,
sitemap URLs and dates. The search indexes, `CNAME` and `.nojekyll` must match
the published bytes. New output formats can coexist with the published HTML.

[Redirect corrections](catalog/redirects.json) remove intermediate hops from
legacy URLs in the staged ledger. Each correction records the original and
final destinations. The operator's ledger stays unchanged.

Each checked page needs a `verifiedBy` list. The renderer checks that the
paths exist. Review the referenced code to confirm the documented behavior.

The pinned build requires an exact match with the [source exceptions](catalog/lifecycle-evidence.json).
An empty object (`{}`) means the manual has no exceptions. An empty list
(`[]`) for a page means it has no source list. Previews can resolve existing
gaps. New gaps fail the build.

To reproduce an older manual with obsolete paths or missing lists, use the
revision of this repository that pinned that manual.

## Update the baseline

1. Find the `gh-pages` commit that published the root site for the intended
   operator commit. Check the source revision in the publication message.
   A later update to another channel can move the branch tip.
2. Update `commit` and `pages` together in [the catalog](catalog/lifecycle.json).
   Confirm that the release tag resolves to `stable`. Set `stableManual` to
   the commit selected by `sourceRef` in the operator’s `website/data/version_lines.yaml`.
   If that value names the release tag, use the same commit for both fields.
3. Compare the stable manual commit with the release tag. Review every change outside
   `website/` separately. For each such file, record its path and full Git blob ID in
   `stableExtraBlobs`. Use `git ls-tree <manual-commit> -- <path>` in the operator clone
   to check the file mode and blob ID. Only regular files with mode `100644` qualify.
   The renderer checks these files without importing them. Use `{}` when only the manual changed.
4. Review any changes to source exceptions or redirect destinations against
   those revisions. Correct the source when possible.
5. Run `make check`. Review `.build/compatibility/build.json` and the affected
   manual pages before proposing the update.

The operator repository controls the live site. A change here does not deploy it.
