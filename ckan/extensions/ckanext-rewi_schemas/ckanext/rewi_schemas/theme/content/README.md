# Shared page text

The text of the home page's **About** and **Frequently asked questions**
sections. The documentation site includes the same files
(`docs/about.md`, `docs/user/faq.md`), so each text has one source.

- Write plain Markdown with `##` section headings. The home page shows them
  one level lower, under its own section title.
- In `faq.md`, every `##` heading is a question ending in `?`; the home page
  shows each one as a row that opens to show the answer.
- Use absolute links (`/docs/...`, `/search`): the same text is served from
  `/` and from `/docs/`.
- Edit the files here and deploy. There is no editor in the portal.
