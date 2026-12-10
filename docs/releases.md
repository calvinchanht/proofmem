# Durable release records

Release notes are useful files, but releases should also be searchable memory records.

Use:

```powershell
python -m memory_api.cli log-release --db ../../runtime/memory_usage.sqlite3 --version v0.1.5 --commit <commit> --status deployed --summary "deployed and validated"
```

`log-release` writes a source-linked `release` event. The source refs include version, commit, optional job ID, and optional extra JSON details.
