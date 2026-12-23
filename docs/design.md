# Design — Multiplayer Game Backend (case study #19)

## Story (slides: full target architecture; build: single-region prototype)
- Target: game-server fleet (compute-optimized VMs, 60-tick match sessions) across multi-region clusters in us-east-1 + eu-west-1; K8s microservices for matchmaking/lobbies/friends/in-app purchases; Redis sorted sets for global leaderboards; NoSQL for inventories; Cloudflare DDoS shield + server-side anti-cheat.
- Prototype: single-region (us-east-1) mock proving IAM least privilege, 3-tier data flow (client -> API -> DynamoDB), jump-server access, GitHub Actions CI/CD, Cloudflare zero-trust protections, monitoring + cleanup.
- Mock game: **Tap Race** — two browser tabs join one match via `POST /match`, both submit tap counts for a 10s round, `GET /match/<id>` polling returns both scores + winner. Shared global leaderboard, player inventory, anti-cheat `403` on impossible scores. No WebSockets, no real game engine.

## Resources (build)
| Resource | Name | Notes |
|---|---|---|
| VPC | `gamebackend-vpc` | 10.0.0.0/16, public subnet 10.0.1.0/24, IGW, no NAT |
| Security group | `gamebackend-sg` | 22 only from team IP to jump; 80/443 closed on app (Tunnel is outbound) |
| EC2 | `jump-server` | t3.micro, public IP |
| EC2 | `game-api` | t3.micro, Flask + nginx, cloudflared tunnel, Docker Redis (leaderboard demo only) |
| DynamoDB | `players`, `leaderboard`, `matches` | on-demand, PAY_PER_REQUEST (`matches` = Tap Race two-tab state) |
| S3 | `gamebackend-assets-<initials>` | client `index.html` + images |
| Lambda | `gamebackend-alert` | S3 `ObjectCreated` -> SNS/email alert (BONUS) |

## IAM roles / users (least privilege demo)
| Role | Group/user | Allowed | Denied proof |
|---|---|---|---|
| Game API Dev (p1) | `group-gameapi-dev` | `dynamodb:*` on `players`/`leaderboard`, `s3:GetObject` on assets | `ec2:RunInstances` denied |
| LiveOps / Frontend (p2) | `group-liveops` | `s3:GetObject` on assets, `cloudwatch:GetMetricData` | `dynamodb:DeleteTable` denied |
| DBA / Jump (p3) | `group-dba` | `dynamodb:GetItem/Query` on tables, `ssm:StartSession` (or SSH via jump) | `iam:CreateUser` denied |
- Setup: admin IAM user for building + one OIDC role for GitHub Actions (`github-actions-deploy`). Root: MFA only, billing. Budget alert $5.

## Tags
`Project=gamebackend`, `Owner=p1|p2|p3`

## Ownership
- P1: AWS infra, EC2, mock API, IAM roles, failure/recovery test.
- P2: GitHub Actions (OIDC), Cloudflare (Tunnel, WAF, DDoS, Zero Trust, WARP), Lambda+S3 bonus, CloudWatch.
- P3: AWS Pricing Calculator (3-yr CAPEX vs OPEX, us-east-1 + eu-west-1), Word guide, PPTX.
