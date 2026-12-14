# Documentation

This site is MkDocs with the Material theme, built to meet [R31](../requirements.md#r31 "Documentation for four audiences"). The design
is in the architecture's
[Documentation](../architecture.md#14-documentation) section.
`mkdocs.yml` is at the repository root, the pages are in `docs/`, and on
the server Caddy serves the built site at `/docs/`.

## Figures

Every audience section has figures. There are three kinds, each with one
source:

| Kind | Source | Made by | Used for |
|---|---|---|---|
| Diagrams | `docs/diagrams/*.mmd`, in Mermaid | Material, in the browser | Components (requests, background work), Warehouse roles, containers and networks, pipeline, request states, tier decision, backup, harvest, download hook, app auth, package-type registration |
| Screenshots | `docs/assets/screenshots/*.png` | `docs/tools/screenshots.py`, with Playwright, against a seeded portal | Search, upload form, reports, dashboards, request queues, the simulator |
| ERD | `docs/assets/erd/*.svg` | `docs/tools/erd.py`, with eralchemy2, against `rewi_evidence` | [Warehouse schema](warehouse-schema.md) |

Pages include diagrams with `pymdownx.snippets`, so each one is written
once:

````markdown
```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```
````

The same mechanism includes the example files in the
[package-type tutorial](package-types.md#tutorial-adding-bat_acoustic_v1).

## Generated pages

| Page | Generated from | How |
|---|---|---|
| [Built-in package types](package-types/built-in.md), and one page per type | `ext/package_types/*/`: README, manifest, Table Schemas | `docs/tools/hooks.py`, at every build |
| The tables in [Configuration reference](../maintainer/config-reference.md) | `ckan/config/ckan.ini.d/*.ini`, `deploy/config/*/90-*.ini` | `docs/tools/hooks.py`, at every build |
| [DCAT crosswalk](dcat-crosswalk.md) | `ext/dcat/crosswalk.yaml` | `ckan rewi-dcat crosswalk-doc docs/developer/dcat-crosswalk.md`. CI fails when it is stale. |
| [About the portal](../about.md) | `ext/theme/content/about.md` (also shown on the portal's home page) | A `--8<--` snippet, at every build. Edit the file in `ext/theme/content/`, not the page. |

Do not edit the DCAT crosswalk page by hand.

`docs/tools/tests/` tests the hooks. It also checks that every `rewi.*`
setting the code reads is documented in the configuration reference, and
that the tutorial's package type loads in the real registry.

## Building the site

```sh
make docs                          # mkdocs build --strict into site/
.cache/venv-docs/bin/mkdocs serve  # live preview on http://127.0.0.1:8000
```

The first `make docs` creates `.cache/venv-docs` from the exact pins in
`docs/tools/requirements.txt`. After you change the pins, delete the venv.
The build is strict: a broken link, a missing image, a missing snippet or
a page in `nav` that does not exist fails it. CI runs `make docs` on every
push.

## Regenerating screenshots

Regenerate the screenshots whenever the theme or a captured page changes.
You need a running dev or staging stack with the demo data:

```sh
make up REWI_ENV=dev && make seed REWI_ENV=dev
pip install -r docs/tools/requirements-figures.txt
python -m playwright install chromium
PORTAL_URL=https://localhost REWI_SEED_PASSWORD=... python docs/tools/screenshots.py
python docs/tools/screenshots.py --list          # what is captured
python docs/tools/screenshots.py --only search   # one shot
```

The script logs in as the seeded users `admin_alpha`, `manager_alpha`,
`viewer_alpha`, `manager_beta`, `outsider` and `sysadmin_rewi`, with
`REWI_SEED_PASSWORD`. It outlines the parts each page describes in REWI
orange, and writes `docs/assets/screenshots/<name>.png`. Templates change,
so a missing outline target is reported but does not stop the run. Check
the list the script prints.

If Chromium's system libraries cannot be installed on the host, run the
script in the Playwright image on the host network:

```sh
docker run --rm --network host -v "$PWD:/work" -w /work \
  -e PORTAL_URL=https://localhost -e REWI_SEED_PASSWORD \
  mcr.microsoft.com/playwright/python:v1.48.0-jammy \
  python docs/tools/screenshots.py
```

If an app's proxy route is unusable, capture the app straight from its
container on the compose `web` network. With `--direct-app`, the script
sends the identity headers that `forward_auth` would add:

```sh
docker run --rm --network rewi_web -v "$PWD:/work" -w /work -e PORTAL_URL=https://localhost \
  mcr.microsoft.com/playwright/python:v1.48.0-jammy \
  python docs/tools/screenshots.py --only simulation \
    --direct-app solar-camtrap-sim=http://app-solar-sim:3838
```

## Regenerating the Warehouse ERD

Regenerate the ERD after every Warehouse migration:

```sh
REWI_EVIDENCE_URL=postgresql://wh_owner:...@<db-host>/rewi_evidence python docs/tools/erd.py
```

The script writes one SVG per schema to `docs/assets/erd/<schema>.svg`. It
needs Graphviz (`apt-get install graphviz libgraphviz-dev`). The `db`
container publishes no port, so run the script in a container on the
compose `db` network, as its docstring shows. Cross-schema links are drawn
by hand, in Mermaid, on the
[Warehouse schema](warehouse-schema.md#how-the-schemas-connect) page.

## Button styles

The theme (`theme/assets/css/rewi.css`) has three tiers of buttons. Pick
by the button's role, not its looks:

| Tier | Markup | Use for |
|---|---|---|
| Large | `.btn` with `btn-primary`, `btn-default` or `btn-danger`, no size class | The one main action of a page or form: the header and footer calls to action, form submits, **Request access**, **Download files**, **Send request** |
| Small | add `.btn-sm` | Actions repeated per row or item, or secondary to the content beside them: **Download** and **Explore** on a file, **Approve**, **Deny** and **Revoke** in queues, **Withdraw**, **Apply**, **Fill in from DOI**, **Request to join**, **Join requests** |
| Minimal | `.btn-link` or `.rewi-btn-minimal` (`.rewi-btn-minimal--danger` to remove something) | Helpers inside forms and text-like controls: **Remove**, **Add**, **Cancel**, **Start again**, **Use my own area instead** |

Small secondary (`btn-default btn-sm`) buttons stay white and outlined;
only small primary and danger buttons are filled. ckanext-scheming's
**Remove** controls (`.btn-multiple-remove`, `.btn-repeating-remove`) and
CKAN's **Cancel** links in `.form-actions` are mapped to the minimal tier
in CSS, so their templates need no change.

## Writing style

The pages follow the conventions of the PostgreSQL documentation. They
explain how the portal behaves, then what the reader does, in plain and
complete sentences. They give enough detail to act correctly and no more.
Design rationale belongs in the [architecture](../architecture.md), and a
page links to it instead of repeating it.

The portal has no static pages of its own. The home page's About the
portal text, an introduction and the frequently asked questions, is
`ext/theme/content/about.md`, and this site includes the same file
(`about.md`) with a `--8<--` snippet, so the text has one source. The access terms are this site's
`access-terms/` section, which the portal links to. See
[Home page and FAQ](../maintainer/portal-pages.md).

### Level of detail

Each section has one kind of reader, and a page gives that reader only
what they need:

| Section | Reader | Include | Leave out |
|---|---|---|---|
| Users | People who use the portal in a browser or through the API | What they can do, the labels they see, and what happens next | Settings, requirement numbers, internal names |
| Org Admins & Data Managers | Organization Administrators and Data Managers | The same, plus the rules behind their decisions | Settings (write "a sysadmin can change this"), internals |
| Maintainers | People with SSH access to the servers | Commands, settings, file paths, failure modes and recovery | Design rationale and source-code detail |
| Developers | People who change the code | Interfaces, modules, enforcement points, requirement and architecture references | Operational procedures (link to Maintainers) |

Requirement numbers ([R1](../requirements.md#r1 "Three ways to share data") to [R32](../requirements.md#r32 "Frictionless data packages, not Trapper")) and enforcement points (E1 to E19) appear
only in the architecture, the developer pages, the configuration reference
and the verification log. Where a page refers to the architecture, it links
to the section by name.

Write a requirement number as a link to its entry on the
[Requirements](../requirements.md) page, with its short title (from the
index there) as the link title, so it shows on hover:
`[R21](../requirements.md#r21 "The three sharing terms")`. Where the
sentence does not already say what the requirement asks, say it in a few
words too, as in "anonymous metadata discovery ([R2](../requirements.md#r2 "Metadata open to all, downloads for signed-in users"))". Keep
requirement numbers out of headings: put a *Requirements:* line under the
heading instead, listing each number with its title. When a client decision
changes what a requirement means, record it under that requirement on the
Requirements page, not only on the page that uses it.

### Page structure

A page starts with its title, which is the same as its entry in the
navigation, and one or two paragraphs that say what the page covers. The
sections that follow are in this order, and a page leaves out the ones it
does not need:

1. The concepts the reader needs first.
2. The tasks, one section each.
3. Reference material, such as settings, commands or fields, in tables.
4. Troubleshooting, as a table of symptom, cause and fix.

The index page of a section says who the section is for and lists its
pages in a table, one line each.

### Headings

Headings are in sentence case and carry no codes or end punctuation. A task
section has a gerund for a name ("Restoring a backup"), and a concept or
reference section has a noun phrase ("Access tiers", "Scheduled jobs").
When you rename a heading, update every link to its anchor.

### Sentences and paragraphs

Write complete sentences, in the present tense and the active voice.
Address the reader as "you" in tasks. Keep to one idea per sentence; most
sentences have fewer than 25 words. A paragraph has one topic and at most
five or six sentences.

Avoid parenthetical asides. If the information matters, give it a sentence
of its own; if it does not, leave it out. Describe the normal case first,
and put exceptions in a note or in Troubleshooting. When another page
explains something, link to it rather than repeating it.

### Procedures

Introduce a procedure with a sentence that says what it achieves, and list
what is needed before the first step. Number the steps. Each step is one
instruction, followed by what the reader sees when it worked. Put a
condition before its instruction: "If the diff prints anything, recreate
the proxy." Keep explanations short, and place them after a command rather
than between commands.

### Lists and tables

Introduce a list with a complete sentence that ends in a colon. The items
of one list are either all complete sentences, each ending with a period,
or all short phrases with no end punctuation. Use a table instead of a list
when every item has the same attributes. Table cells may be short phrases;
use full sentences in a cell only when a phrase would be unclear.

### Code, names and emphasis

- Shell commands go in fenced `sh` blocks, without a prompt. Placeholders
  are in angle brackets, such as `<slug>`. A comment after a command says
  briefly what it does or prints.
- File names, commands, settings, service names, database objects and
  literal values are in inline code. UI labels are not.
- UI labels are in bold, exactly as the portal shows them, such as
  **Request access to the files**. Bold is not used for emphasis.
- A term is in italics where it is defined.

### Notes and warnings

Use admonitions sparingly, with their default titles:

| Type | For |
|---|---|
| `note` | Something useful that is easy to miss |
| `tip` | A shorter or better way to do something |
| `warning` | An action that can break the portal or lose work if done wrong |
| `danger` | An action that destroys data |

### Terms

| Use | Not |
|---|---|
| portal | site, platform, or CKAN when the portal as a whole is meant |
| log in (verb), login (noun) | log on, sign in |
| select (a button, link or menu item) | click, press, hit |
| sysadmin | system administrator, site admin |
| Administrator, Data Manager, Viewer | admin, editor, member (as role names) |
| Public, Restricted Access, Private (as tier names; the stored values `public`, `meta_only`, `private` only in code formatting) | upper-case tier names, Metadata only, meta-only |
| the Warehouse | the database, the evidence DB |
| file (Users and Org Admins pages), resource (developer pages) | |
