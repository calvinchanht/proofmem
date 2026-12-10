# Memory links

Memory links make promotion, correction, forgetting, conflict, and supersession inspectable.

```powershell
python -m memory_api.cli list-links --db .data/memory.sqlite3 --record-type observation --record-id obs_x
python -m memory_api.cli get-link --db .data/memory.sqlite3 --link-id lnk_x
```

Links are append-only relationship records. They should be preferred over destructive rewrites when possible.


## Trace a record

```powershell
python -m memory_api.cli trace-record --db .data/memory.sqlite3 --record-type observation --record-id obs_x
```

`trace-record` returns the record, incoming/outgoing links, and linked record summaries.


## Bounded depth

```powershell
python -m memory_api.cli trace-record --db .data/memory.sqlite3 --record-type memory_link --record-id lnk_x --depth 2
```

Depth is bounded and cycle-protected.


## Latest conflict and Markdown trace

```powershell
python -m memory_api.cli latest-conflict --db .data/memory.sqlite3 --record-type observation --record-id obs_x
python -m memory_api.cli trace-record --db .data/memory.sqlite3 --record-type memory_link --record-id lnk_x --depth 2 --format markdown
```
