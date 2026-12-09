# Documentation site (docs.jakerobb.org)

**Done (2026-09-28). Goes live when merged.** The repo's Markdown, rendered with MkDocs Material, behind Authelia
forward-auth, with a tile on Homepage. Every `*.md` file in the repo is a page, read from where it already lives, and
the pod rebuilds itself within 5 minutes of each merge to `main`. CI builds the site with `--strict` on every PR, so
broken links and anchors fail the PR. Building it found and fixed four broken links in the existing docs. Also added
three new pages as the site's entry points: [How it fits together](../../overview.md),
[Getting access](../../access.md) and [Troubleshooting](../../troubleshooting.md). Design and trade-offs:
[`../../../argocd/README.md`](../../../argocd/README.md#docs-site-added-2026-09-28).
