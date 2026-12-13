# Reuse library

Content in this folder is not published as pages. It is pulled into pages when the site,
the RAG index, or DITA-OT output is built.

| Mechanism | DITA equivalent | Write in a page | Defined in |
|---|---|---|---|
| Keys | `keydef` + `keyref` | `{{ api.v2.port }}` | `keys.yml` |
| Snippets | `conref` | `--8<-- "prereq-local-api.md"` or `--8<-- "prereq-local-api.md:token"` | `snippets/*.md` (sections marked `--8<-- [start:name]` … `--8<-- [end:name]`) |
| Conditional text | profiling attributes + DITAVAL | `<!-- if platform=windows -->` … `<!-- endif -->` | Attributes and channels in `channels.yml` |
| Channels | deliverables + DITAVAL files | `python -m docflow export --channel pdf` | `channels.yml` |

In snippets, write links to pages from the docs root, starting with `/`, for example
`[Run the API](/developers/get-started/windows-local-development/03-run-portal-and-api.md)`.
docflow rewrites them to the right relative path for each page that includes the snippet.

Run `python -m docflow reuse check` before committing. `docs-gate` runs it on every PR.
See "Content reuse and multi-channel output" in `docflow/README.md`.
