# Hosting costs

Hosting the portal must cost under $10,000 a year, including paid
maintenance hours. The portal meets this with one production VM running
Docker Compose, a small staging VM, and object storage for backups. This
page gives the memory budget that sizes the production VM, the yearly cost
of two hosting options, and what would make costs grow. The architecture's
section on [hosting and cost](../architecture.md#13-hosting-and-cost-r30)
explains the design.

## Memory budget

Each service has a memory limit in `deploy/compose.yaml`:

| Component | Memory limit |
|---|---|
| `db` | 4.0 GB |
| `solr` | 1.5 GB |
| `ckan` | 1.5 GB |
| The two workers | 2.5 GB |
| Cron and the harvest consumers | 1.0 GB |
| `redis` | 0.25 GB |
| The two Shiny apps | 4.0 GB |
| `r-batch`, which is transient | 4.0 GB |
| The operating system and page cache | About 3 GB |

That is about 22 GB at peak, so use 32 GB. 16 GB is workable at launch if
`app-spatcovext` is off and only one Shiny app runs.

## Yearly cost

Option A is AWS Lightsail, with prices checked on 2026-10-14. Option B is a
budget host. Its prices are not verified, so check them again before you
buy.

| Item | Option A: AWS Lightsail | Option B: budget host |
|---|---|---|
| Production VM, 8 vCPU and 32 GB | $164/mo, $1,968/yr | Hetzner CCX33 class, about $70–100/mo, $840–1,200/yr |
| Block storage, 256 GB, for the filestore, the archive and database growth | $25.60/mo, $307/yr | About $15–25/mo, $180–300/yr |
| Off-site backup storage for restic, about 250 GB to 1 TB, with object lock | $5–15/mo, $60–180/yr | B2 or Wasabi, $6–15/mo, $72–180/yr |
| Staging VM, 4 GB | $24/mo, $288/yr | About $10/mo, $120/yr |
| Transactional email, DNS and domain, and monitoring on free tiers | About $10/mo, $120/yr | About $10/mo, $120/yr |
| Infrastructure subtotal | About $2,750/yr | About $1,350–1,900/yr |
| Contracted maintenance for patches, upgrades and restore drills: 40–50 hours at about $120/h | $4,800–6,000 | $4,800–6,000 |
| All-in | About $7,500–8,750/yr | About $6,150–7,900/yr |

```mermaid
pie showData
  title Option A, upper estimate ($/yr)
  "Production VM" : 1968
  "Block storage" : 307
  "Backup storage" : 180
  "Staging VM" : 288
  "Email, DNS, monitoring" : 120
  "Maintenance (50 h)" : 6000
```

## What keeps the cost low

These choices keep the cost down:

- One PostgreSQL cluster for all three databases
- A Solr heap capped at 1 GB
- Redis instead of RabbitMQ
- No DataPusher+, which needs `qsv`, and no BI server
- No hosting of camera-trap media: Camtrap DP `filePath` links to the
  uploader's storage
- An upload limit of 1024 MB, set by `ckan.max_resource_size`
- R jobs in transient containers
- Precomputed and cached covariates
- An input archive that keeps only two loads per package

## When costs would grow

| Trigger | Response | Rough cost |
|---|---|---|
| The Warehouse passes about 200 GB, or competes with CKAN for CPU | Move `rewi_evidence` to its own VM or a managed PostgreSQL | +$1,000–2,500/yr |
| Many concurrent simulator users | Raise the app's memory, or run a second replica | +$500–1,000/yr |
| Object storage passes 1 TB | Review the restic retention and the media policy | +$100–300/yr per TB |
| REWI starts minting production DOIs ([DOI minting](config-reference.md#doi-minting)) | Join DataCite through a consortium such as the Lyrasis DataCite US Community, or directly | Through a consortium, DataCite's infrastructure fee of about €200–700/yr plus any consortium charge; directly, about €2,000/yr plus that fee. DataCite dropped per-DOI fees in April 2026. Check current fees before joining. |
