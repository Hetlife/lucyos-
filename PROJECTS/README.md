# Companies and projects

A company holds projects; every task, memory, approval and money entry belongs to
one project. Anything without a project goes to `default`, in the built-in
`personal` workspace.

```
aion company create acme --name "Acme Interiors"
aion project create acme-site --company acme --objective "Finish the site office"
aion company limits acme daily_cap_inr=100 monthly_cap_inr=1500
aion company show acme
aion task-add "Draft the site note" --project acme-site
aion tasks --company acme
aion search "rate card" --project acme-site      # --all crosses companies and is recorded
aion company pause acme                          # and: resume, archive, rename
```

## Limits

Set on a company or a project. A project is held to its own limits and its
company's, whichever is tighter. `name=` with nothing after it removes a limit.
Work over a limit waits, and restarts by itself once the limit allows it.

| Limit | Meaning |
|---|---|
| `daily_cap_inr`, `monthly_cap_inr` | paid model work stops once this much is recorded; `0` means none |
| `max_model_class` | highest class that may run: `DET`, `A`, `B` or `C` |
| `data_class_ceiling` | most sensitive data class that may run: `PUBLIC` to `SECRET` |
| `allowed_executors` | any of `DET`, `ollama`, `auxiliary`, `cloud` |
| `approval_required_kinds` | task kinds that wait for the owner every time |

A cap counts recorded cost only. The cloud worker does not report its cost, so
record it with `aion usage <model> <class> --cost <INR> --task-id <ID>`.

## Definition files (optional)

`COMPANIES/<id>/workspace.json` and `PROJECTS/<id>/project.json` describe a company
or project in git. `aion project sync` registers them; it never runs by itself.
Once registered from a file, limits and names are changed in the file. Keep client
names and anything confidential out of these files, and use the commands instead.

## What this does not do

It separates companies inside one database. Reports such as `aion status` still show
the owner everything, stored secrets are still shared, and a program that can read
LucyOS's files can read every company. Encrypted storage per company comes later.
