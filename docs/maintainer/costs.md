# Hosting costs (R30)

The requirement is hosting for **under $10,000 per year**. The design meets
it with one production VM running Docker Compose, a small staging VM, and
object storage for backups (architecture.md 13), including paid
maintenance hours.

## Memory budget

| Component | Memory limit |
|---|---|
| db | 4.0 GB |
| solr | 1.5 GB |
| ckan | 1.5 GB |
| two workers | 2.5 GB |
| cron and harvest | 1.0 GB |
| redis | 0.25 GB |
| two Shiny apps | 4.0 GB |
| r-batch (transient) | 4.0 GB |
| OS and page cache | about 3 GB |

That is about 22 GB at peak. **Use 32 GB.** 16 GB is workable at launch if
`app-spatcovext` is off and only one Shiny app runs.

## Yearly cost

| Item | Option A: AWS Lightsail (prices checked 2026-10-14) | Option B: budget host *(unverified; re-price before purchase)* |
|---|---|---|
| Production VM, 8 vCPU / 32 GB | $164/mo → $1,968/yr | Hetzner CCX33-class, about $70–100/mo → $840–1,200/yr |
| Block storage, 256 GB (filestore, archive, PG growth) | $25.60/mo → $307/yr | about $15–25/mo → $180–300/yr |
| Off-site backup storage (restic, about 250 GB to 1 TB, object lock) | $5–15/mo → $60–180/yr | B2 or Wasabi, $6–15/mo → $72–180/yr |
| Staging VM (4 GB) | $24/mo → $288/yr | about $10/mo → $120/yr |
| Transactional email, DNS/domain, monitoring (free tiers) | about $10/mo → $120/yr | about $10/mo → $120/yr |
| **Infrastructure subtotal** | **about $2,750/yr** | **about $1,350–1,900/yr** |
| Contracted maintenance (patches, upgrades, restore drills): 40–50 h at about $120/h | $4,800–6,000 | $4,800–6,000 |
| **All-in** | **about $7,500–8,750/yr** | **about $6,150–7,900/yr** |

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

## What keeps it cheap

- One Postgres cluster for all three databases.
- Solr heap capped at 1 GB.
- Redis instead of RabbitMQ.
- No DataPusher+ (it needs `qsv`) and no BI server.
- Camera-trap media are not hosted: Camtrap DP `filePath` links to the
  uploader's storage.
- `ckan.max_resource_size = 1024` MB.
- R jobs run in transient containers.
- Covariates are precomputed and cached.
- The Warehouse archive keeps only two loads per package.

## When costs would grow

| Trigger | Response | Rough cost |
|---|---|---|
| Warehouse past about 200 GB, or competing with CKAN for CPU | Move `rewi_evidence` to its own VM or a managed Postgres | +$1,000–2,500/yr |
| Many concurrent simulator users | Increase the app's memory, or run a second replica | +$500–1,000/yr |
| Object storage past 1 TB | Review the restic retention; look at the media policy | +$100–300/yr per TB |
