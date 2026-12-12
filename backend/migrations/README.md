# Database migrations

New installations should set `AUTO_CREATE_SCHEMA=false`, then run from `backend/`:

```bash
alembic upgrade head
```

The baseline migration is idempotent for databases previously initialized with
`AUTO_CREATE_SCHEMA=true`. New schema changes must be added as explicit Alembic
revisions. Back up production data before applying migrations. The initial
baseline intentionally cannot be downgraded because dropping the application
schema would destroy user data.
