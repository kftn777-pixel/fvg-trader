# Auth testing (FVG Trader)
- Credentials: /app/memory/test_credentials.md
- API: curl -c ck -X POST $API/api/auth/login -H 'Content-Type: application/json' -d '{"email":"...","password":"..."}' ; curl -b ck $API/api/auth/me
- Every /api route except /api/auth/*, /api/health, /api/webhook/*, /api/telegram/update*, /api/cron/*, /api/ea/*, /api/sync/remote/*, /api/stripe/webhook, /api/billing/status/* returns 401 without a cookie/Bearer token
- Expired subscription: GET allowed, POST/PUT/PATCH/DELETE → 402 (except /api/auth/*, /api/billing/*)
- /api/admin/* → 403 for non-admin
- Google: Emergent auth (https://auth.emergentagent.com) → #session_id → POST /api/auth/google; browser test can't complete real Google login — test email/password instead
- Isolation: each user has own collections (prefix t<slug>_); admin keeps original ones
