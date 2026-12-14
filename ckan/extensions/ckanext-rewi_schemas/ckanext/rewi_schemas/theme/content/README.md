# Shared page text

`about.md` is the text of the home page's **About the portal** block: a
short introduction, then the frequently asked questions. The documentation
site includes the same file (`docs/about.md`), so the text has one source.

- Start with the introduction: a few sentences of plain text, without a
  heading.
- Then one `##` heading per question, ending in `?`, followed by its
  answer. The home page shows each question as a row that opens to show
  the answer.
- Use absolute links (`/docs/...`, `/search`): the same text is served from
  `/` and from `/docs/`.
- Do not use tables: the portal renders the file without them.
- Edit the file here and deploy. There is no editor in the portal.
