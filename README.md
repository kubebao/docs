# KubeBao docs

This repository renders the [OpenBao Operator handbook](https://docs.kubebao.org/docs/).
Use it to change the Hugo layouts, styles, search and Markdown output, or to check a
renderer change against the published site.

The [operator repository](https://github.com/kubebao/openbao-operator/tree/main/website)
owns the handbook text, navigation, release policy and GitHub Pages deployment.
This repository builds local sites only.

## Run the compatibility check

Use Git, Make, Bash, awk, Perl, Python 3.11 or later and Hugo Extended
[at the pinned version](.hugo-version). The Python code uses the standard library.

From the root of this repository, point `LIFECYCLE_REPO` at a full operator clone.
If you already have one, skip the clone and set the path to that checkout.

```sh
git clone https://github.com/kubebao/openbao-operator.git ../openbao-operator
export LIFECYCLE_REPO="$(cd ../openbao-operator && pwd)"
make check
```

If Hugo is outside your `PATH`, set `HUGO` to the executable's absolute path.
The build reads local Git objects. It needs the release tag, the stable manual
commit from `release-0.7`, page history and the `gh-pages` branch.
It leaves the operator checkout unchanged.

A successful check prints the operator and Pages commits and writes the site
to `.build/compatibility/site/`. The adjacent `build.json` records the inputs,
renderer revision, checks and known source gaps. `SHA256SUMS` lists the site files.

## Preview the handbook

Run `make docs-serve` and open <http://127.0.0.1:1313/>. Set `PORT` to change
the port. Stop the server with Ctrl+C and run the command again after edits.
Use `make docs-build` to build without serving.

Both commands use the [pinned operator commit](catalog/lifecycle.json) by
default. The checked-out branch and uncommitted changes do not affect that build.

| Reader path | Source at the pinned revisions |
| --- | --- |
| `/docs/` | Stable 0.7.x manual for `0.7.1` with the [recovery corrections](https://github.com/kubebao/openbao-operator/pull/1188) and [migration guidance](https://github.com/kubebao/openbao-operator/pull/1196) |
| `/0.6.x/docs/` | Previous stable manual from `website/snapshots/0.6.x` |
| `/next/docs/` | Operator development manual from `website/content/docs`, marked unreleased |
| `/project/`, `/releases/`, `/contribute/` | Shared pages from `website/content` |

Each manual page has an HTML page and an `index.md` file. Open `/llms.txt` to
choose a version or `/docs/llms.txt` to browse the stable Markdown index.

See [Contributing](CONTRIBUTING.md) to preview a different commit, test local
edits or update the compatibility baseline.

## License

[Apache License 2.0](LICENSE). See the [renderer origin](renderer/ORIGIN.md)
for attribution and changes from the operator website.
