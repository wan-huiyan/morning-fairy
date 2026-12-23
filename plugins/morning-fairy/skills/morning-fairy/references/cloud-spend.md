# 8. Cloud spend (optional)

A "Cloud spend" chapter: what BigQuery queries have cost this month in each Google Cloud project the owner is
working in. **Off unless the routine prompt asks for it** (step 8 of `routine-prompt.md`), and it needs the `gcloud`
and `bq` command-line tools, signed in.

Run `python3 -I <skill>/digest/measure_gcp_spend.py --json` (add `--bill-to <a project of the owner's own>` so that
watching a client's project never lands on the client's bill). It takes a minute or two. It finds the projects
where the owner's own login ran a BigQuery query in the last 30 days, reads each project's whole job log
(`INFORMATION_SCHEMA.JOBS_BY_PROJECT`), and refuses any read over 5 GB, saying so on that project's row rather
than dropping it.

**Shape.** Paste the script's output unchanged as one chapter, placed after Hours:

```json
{"id": "spend", "nav": "Spend", "title": "Cloud spend",
 "blurb": "What BigQuery queries have cost this month in the GCP projects you are working in.",
 "spend": <the script's JSON>}
```

Each row and the summary split the spend into **"Your patch"** (the owner's own login, plus any account listed in
`<home>/spend_accounts.json` as `{"mine": ["my-pipeline@example.iam.gserviceaccount.com"]}`, `*` allowed; their
own pipelines' service accounts belong there) and **"The neighbours"** (everyone else in the same projects).

Never edit, round or invent a figure in it; if the script fails, leave the chapter out and say so under Sources.
The figures are **estimates of BigQuery query cost only** (bytes billed at the on-demand list price): not storage,
Cloud Run or other services, and before any free tier or credits. Never call them the bill. The page draws one row
per project with a little bar per day, folds projects under $0.50 into one line, names the account that spent
most, and calls out a day that jumped. A spike is worth a Needs attention item only when it is new since the last
brief, with a read-only ask such as "trace which job and schedule drove the jump".
