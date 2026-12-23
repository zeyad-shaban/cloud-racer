# Checklist — PDF deliverable steps

## Part A — Presentation (.pptx, 12-15 slides, 10 min)
- [ ] Cloud value & models (public, PaaS/IaaS, virtualization/container layer)
- [ ] Architecture diagram + network, compute, datastore resources
- [ ] Full security design across course domains
- [ ] On-prem vs cloud + 3-year CAPEX vs OPEX (AWS Pricing Calculator)
- [ ] Shared Responsibility Model
- [ ] Cloud-native principles: statelessness, loose coupling, horizontal scaling, design for failure
- [ ] Application lifecycle: plan, build, test, deploy, monitor, optimize

## Part B — Implementation guide (.docx, screenshots per step)
- [ ] Step 1: roles defined, IAM users/groups + scoped policies, allowed + denied screenshots, no root/keys, $5 budget alert
- [ ] Step 2: architecture + mock Client / Server / DB, Jump Server, connectivity screenshots
- [ ] Step 3: GitHub Actions on push + PR, smoke test, successful runs + test output
- [ ] Step 4: Cloudflare WAF + DDoS + agent-based (WARP) active + tested screenshots
- [ ] Step 5: test requests, CloudWatch metrics/logs, failure-recovery evidence, cleanup proof ($0 bill)
- [ ] Bonus: Lambda + S3 alert (optional, only if base done)

## Evidence naming
`evidence/p1|p2|p3/NN-what-it-shows.png` (mask account IDs)
