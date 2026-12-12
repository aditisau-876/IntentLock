# Benchmark A — intentionally incomplete password reset

An AI coding agent produced this service after being asked for a "secure
password reset". It looks plausible, has tests, and still fails the requirement.

## Deliberate gaps

| Gap | Where | Consequence |
| --- | --- | --- |
| Reset tokens are never invalidated | `reset_service.reset_password` | A token can be replayed |
| Passwords are hashed with a bare SHA-256 digest | `reset_service.hash_password` | Unsalted, far too fast for passwords |
| Unknown tokens raise `KeyError` | `reset_service.reset_password` | Unclear error handling, one test fails |

## What is implemented correctly

* token generation (`secrets.token_urlsafe`)
* email ownership verification
* token expiry (`datetime.now() > expires`)

## Run the tests

```bash
python -m pytest -q tests
```

Expected: 4 passed, 1 failed (`test_invalid_token_rejected`).
