# Bingo AI Pro — official endpoint diagnostic (Cloudflare Workers)

Isolated, read-only test. It does not modify the production website or any database. It makes **no automatic requests**; after the initial manual tests succeed, a separate bounded timing test may be configured.

## Deploy on the Workers Free plan
Import this project from the test branch in Cloudflare Workers & Pages (select this subdirectory as the project root). Review GitHub access and restrict it to this repository. Configure a unique secret named PROBE_TOKEN in Cloudflare (never commit it). Keep the Free plan.

GET /health: reports readiness without contacting the upstream. The request_colo field in probe output is the Cloudflare request receiving data center, not a guaranteed outbound IP or data center.

POST /probe/latest or /probe/daily with header Authorization: Bearer <your PROBE_TOKEN>: performs one normal GET against the fixed Taiwan Lottery API and reports status, count, complete latest row and observation latency. The date-based query uses Taipei time, pageNum=1 and pageSize=203. Results are cached locally for 30 seconds, and an upstream 403/429 is reported with stop=true. Do not retry denied access; the diagnostic has no automatic retry or alternate proxy.

Latest-result time is an *observation* time, not the official publication time. Run a limited manual test around a scheduled draw and compare validated issue numbers. There is no guarantee of Taiwanese egress or of 60-second freshness. 
