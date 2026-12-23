# CLAUDE.md — ECE4307 Cloud Computing Final Project

## Project
- Case study #19: **Multiplayer Online Game State & Matchmaking Backend** (mobile game studio)
- Deliverables: `deliverables/ECE4307_GameBackend_Presentation.pptx` (12-15 slides, 10 min) and `deliverables/ECE4307_GameBackend_Implementation.docx` (step-by-step AWS build with screenshots).
- Deadline: single-day build. Keep everything minimal and shippable.

## Pinned architecture (do not change without team agreement — see docs/design.md)
- Build region: `us-east-1` (slide-only secondary: `eu-west-1`)
- VPC `10.0.0.0/16`, public subnet `10.0.1.0/24`, no NAT
- EC2 `jump-server` (public) + EC2 `game-api` (Flask mock API, reached via Cloudflare Tunnel)
- Datastore: **DynamoDB** tables `players`, `leaderboard` (no RDS)
- S3 bucket for static assets (client page + images); Lambda alert on upload
- Edge: Cloudflare free plan — Tunnel, WAF custom rule, DDoS, Zero Trust + WARP agent
- CI/CD: GitHub Actions, smoke test on push + PR, deploy via OIDC role (no AWS keys in repo)

## Hard NOs (free tier / one-day constraints)
EKS, ElastiCache, NAT Gateway, ALB/NLB, multi-AZ RDS, AWS WAF, multi-region builds, real game servers / WebSockets, MSK/Kinesis.

## Mock app endpoints (Flask, single file)
- `GET /` -> leaderboard page (client)
- `GET /health` -> `200 {"status":"ok"}`
- `POST /score` -> validates 0..100000; rejects impossible values with `403` and logs `cheat_suspected` (anti-cheat mock)
- `GET /leaderboard` -> top 10 from DynamoDB
- `GET /players/<id>` -> player inventory from DynamoDB
- `GET /assets/*` -> static assets from S3 (or cached copy)
- **Tap Race (2-tab mock multiplayer, polling — no WebSockets):** `POST /match` (create/join match, DynamoDB `matches`), `POST /match/<id>/submit` (tap count), `GET /match/<id>` (both scores + winner)

## Rules for Claude Code sessions
1. Read `CLAUDE.md` and `docs/design.md` first. Only edit files in your own folder (`app/` P1, `.github/` + `infra/policies/edge/` P2, `docs/` + `deliverables/` P3).
2. Never put secrets, account IDs, ARNs with account numbers, or `.pem` files in the repo. Mask account IDs in screenshots.
3. Draft, then the human runs and screenshots it. No untested output goes in the deliverables.
4. Every deliverable step needs a screenshot in `evidence/p1|p2|p3/` named `NN-what-it-shows.png`.
5. Prefer Python stdlib + Flask + boto3. No new paid services. Tag every AWS resource `Project=gamebackend`.
