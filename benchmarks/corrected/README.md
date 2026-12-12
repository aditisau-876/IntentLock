# Benchmark B — corrected password reset

The same feature request as benchmark A, implemented properly. Every
acceptance criterion has at least one test, and all tests pass.

| Behaviour | Where |
| --- | --- |
| Token generation | `reset_service.create_reset_token` |
| Email ownership verification | `reset_service.verify_email_ownership` |
| Token expiry | `reset_service.token_is_expired`, `reset_service.reset_password` |
| One-time use | `reset_service.reset_password` (`TOKENS.pop`) |
| Salted password hashing | `reset_service.hash_password` (PBKDF2-HMAC-SHA256) |
| Invalid token handling | `reset_service.InvalidResetToken` |

## Run the tests

```bash
python -m pytest -q tests
```

Expected: 6 passed.
