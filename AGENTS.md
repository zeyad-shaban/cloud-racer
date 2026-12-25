# AGENTS.md — cloud-racer (ECE4307 Cloud Computing final project)

Universal context file for every AI coding agent working in this repo (Claude Code, Codex, OpenCode, Cursor, Gemini, etc.). Read this file and `docs/design.md` first.

## What we are doing

Mock prototype for the **ECE4307 Cloud Computing** final project (case study **#19: Multiplayer Online Game State & Matchmaking Backend**), built as a single-day team sprint with AI assistance. Three tracks (P1 build, P2 CI/CD + edge, P3 cost + docs + deck) are defined in `docs/design.md`.

**The game:** *Tap Race* — two browser tabs join one match, both mash a button for 10 seconds, the server decides the winner; scores land on a shared global leaderboard; player inventory lives in MongoDB; taps that are too high or arrive faster than a person could tap are rejected with `403` (anti-cheat mock). No WebSockets, no real game engine.

**Repository:** https://github.com/zeyad-shaban/cloud-racer (public)

## Requirements — read the PDF, don't rely on memory

The authoritative assignment requirements are in **`docs/ECE4307-Project-Guidelines.pdf`** (2 pages: Part A presentation, Part B implementation steps, optional bonuses). Read it before producing anything. `docs/checklist.md` is a checkbox extract of it — use it to track progress, not as a replacement.

### Case study brief (pasted from the course case-study sheet)

Source: https://docs.google.com/spreadsheets/d/1UWQmeBXszma9h14-oXwGu8ga0TNuCo1MLx7GEgm7yj4/edit?gid=103152140#gid=103152140 (row 19)

- **No:** 19
- **Industry sector:** Telecom & Digital Media
- **Organization type:** Mobile Gaming Studio
- **Title:** Multiplayer Online Game State & Matchmaking Backend
- **Purpose:** Operate low-latency authoritative multiplayer game servers, global skill-based matchmaking, and real-time player leaderboards for a competitive mobile game.
- **Scenario:** Player counts peak every evening per geographic region; servers must spin up close to players for <40 ms ping and scale down overnight to save costs.
- **Cloud environment architecture (target design — slides):**
  - Dedicated Game Server Fleet (IaaS): Compute-optimized VMs managed by a game-server orchestrator host stateful 60-tick match sessions across multi-region clusters.
  - Matchmaking & Social APIs (PaaS): Kubernetes microservices handle player lobbies, friend lists, and in-app purchases.
  - Leaderboard & Profile Store: In-memory Redis Sorted Sets power instant global leaderboards; NoSQL databases persist player inventories.
  - LiveOps & Anti-Cheat Role: Deploys DDoS shield protection against competitor attacks and runs server-side cheat detection.

**Scope split:** the full architecture above is the *target design for the presentation*. The *hands-on AWS build* is a small single-region mock (see `docs/design.md`) that proves the required steps in the PDF — it is not the production fleet.

## Pinned architecture (build — do not change without team agreement)

- Build region: `us-east-1` (slide-only secondary: `eu-west-1`)
- VPC `10.0.0.0/16`; public subnet `10.0.1.0/24` (`jump-server`, `game-api`); private subnet `10.0.2.0/24` (`game-db`); no NAT
- EC2 (all `t3.micro`): `jump-server`, `game-api` (Flask API, reached via Cloudflare Tunnel, port 80/443 closed), `game-db` (MongoDB in Docker, port 27017 only from `game-api` security group)
- Database: **MongoDB** (self-hosted Community in Docker on `game-db`) — database `cloudracer`, collections `players`, `leaderboard`, `matches`
- Static assets: S3 bucket + client page (`app/client/index.html`); bonus: Lambda alert on upload
- Edge: Cloudflare free plan — Tunnel, WAF custom rule, DDoS, Zero Trust + WARP agent
- CI/CD: GitHub Actions — smoke test on push + PR, deploy via AWS OIDC role (no AWS keys in repo)

### Hard NOs (free tier / one-day constraints)

EKS, ElastiCache, NAT Gateway, ALB/NLB, RDS, DynamoDB, AWS WAF, multi-region builds, real game servers / WebSockets, MSK/Kinesis.

## Mock API (Flask, single file `app/server/app.py`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Tap Race page + leaderboard (client) |
| GET | `/health` | `200 {"status":"ok"}` (smoke test) |
| GET | `/leaderboard` | Top 10 from MongoDB `leaderboard` |
| GET | `/players/<id>` | Coins + unlocked skins from MongoDB `players` |
| POST | `/match` | Create/join a Tap Race match (two tabs share one match) |
| POST | `/match/<id>/submit` | Submit tap count for a match |
| GET | `/match/<id>` | Poll both scores + winner |
| GET | `/match/<id>/receipt` | Decrypted receipt for a finished match (ML-KEM-768 + AES-256-GCM) |

## Repo layout & ownership

| Path | Owner | Contents |
|---|---|---|
| `app/` | P1 | `client/index.html`, `server/app.py`, tests |
| `infra/` | P1 | IAM policy JSONs, setup notes |
| `.github/workflows/` | P2 | CI/CD pipeline |
| `evidence/p1|p2|p3/` | each | Screenshots `NN-what-it-shows.png` (mask account IDs) |
| `docs/` | P3 | design, checklist, cost notes |
| `deliverables/` | P3 | final `.pptx` and `.docx` |

## Rules for every agent session

1. Read `AGENTS.md` and `docs/design.md` first. For task requirements read `docs/ECE4307-Project-Guidelines.pdf`. Only edit files in your own track's folder.
2. Never commit secrets, `.env`, `*.pem`, AWS keys, account IDs, or unmasked ARNs. Mask account IDs in screenshots.
3. Draft, then the human runs and screenshots it. No untested output goes in the deliverables.
4. Prefer Python stdlib + Flask + `pymongo`. No new paid services. Tag AWS resources `Project=gamebackend Owner=p1|p2|p3`.
5. Keep scope minimal — single-day deadline. When in doubt, pick the simpler option.
