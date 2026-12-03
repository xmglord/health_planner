# Runbook: the cutover import

How the sheets' history and the recount reach the production database on day D (requirements
§4.3, steps 2 and 3). The import runs on the Fly machine, as the app's user, against the database
the server uses: `scripts/fly_import.sh` uploads the inputs to a scratch directory outside the
volume, runs `python -m health_planner import` there, brings the report and the recount list back
and removes the scratch directory whatever the result. Without `--apply` it is a dry run and
opens no database.

The import runs once: `--apply` refuses a database that already holds an import, a plan with
`needs_decision` rows, a recount with blank or invalid counts, and a database not at the Alembic
head. A refusal writes nothing.

## What you need

| Item | Where |
|---|---|
| Docker and this repository | the laptop; commands run from the repository root |
| Fly login | `scripts/fly.sh auth login` (see `runbook_restore.md`) |
| Overrides and the recount list | `import/overrides.toml` and `import/recount.csv` in the data repository |
| The exports of D's morning | Despensa and Registro as `.xlsx`, saved in `exports/` of the data repository |

The commands below set `DATA=~/health_planner_data` and `D=2026-11-26`.

## Night of D−1, after the last meal

1. The old diet chat closes D−1 in the sheets, as usual.
2. The recount: fill the counted column of `import/recount.csv` at the pantry, in one pass and
   without the chat. A count is in g, ml, piece or package. A blank is zero, except for a product
   the sheet shows with stock, whose blank stops the import (R4.7).

## Morning of D, before breakfast

1. Export both sheets to `$DATA/exports/despensa_$D.xlsx` and `$DATA/exports/registro_$D.xlsx`.
2. Dry run on the laptop, which also refreshes the recount list and keeps its counts:

       docker compose run --rm -v $DATA:/data dev python -m health_planner import \
         /data/exports/despensa_$D.xlsx /data/exports/registro_$D.xlsx /data/import/overrides.toml \
         --report /data/import/report_$D.md --recount /data/import/recount.csv

   It must print `clean: True; recount: True`. If not, the report says which rows need a
   decision or a count: settle them in the overrides or the list and repeat.
3. The same dry run on the machine; it must print the same line:

       scripts/fly_import.sh $DATA/exports/despensa_$D.xlsx $DATA/exports/registro_$D.xlsx \
         $DATA/import/overrides.toml $DATA/import/recount.csv /tmp/fly_import_$D

4. The import:

       scripts/fly_import.sh $DATA/exports/despensa_$D.xlsx $DATA/exports/registro_$D.xlsx \
         $DATA/import/overrides.toml $DATA/import/recount.csv /tmp/fly_import_$D \
         --apply --cutover $D

   It prints `applied: {...}` with the rows written per table, or `refused, nothing written:` and
   the reason.
5. The backup and the restore check (ADR 0003), the daily check first, so the replica holds the
   import before it is restored:

       scripts/fly.sh ssh console -C "su app -s /bin/sh -c 'cd /app && python -m health_planner ops-check daily'"
       scripts/fly.sh ssh console -C "su app -s /bin/sh -c 'cd /app && python -m health_planner ops-check weekly'"

   Both exit 0 and ping Healthchecks.io green.
6. In the diet chat, `get_inventory` shows the counted pantry and `get_day` for D−1 the sheet's
   totals as `legacy_summary`.
7. Commit the report and the recount list in the data repository. The `/tmp/fly_import_$D` copy
   can go.

## If it goes wrong

- **A refusal** wrote nothing: fix what it names and run step 4 again.
- **An import that went in wrong** has no undo command, and a second import is refused. The
  sheets stay untouched until step 5 of §4.3, so the old chat can keep logging (R4.8) while the
  database is put right; decide how with Claude before writing anything.

## Rehearsed

- **2026-11-24, dry run on the machine** (Fly release v12, built from a commit that predates the
  history rewrite, so its image label matches no commit here; the 2026-11-21 exports and the
  unfilled recount list): `clean: True; recount: False`, as expected with 34 blank counts. The
  report and the recount list came back byte for byte equal to a dry run on the laptop, and the
  scratch directory was gone afterwards. `--apply` has run only on a throwaway local database
  (2026-11-20); on the machine it runs for the first time on D.
- **2026-11-26, D:** `--apply` on the machine, after both dry runs printed `clean: True;
  recount: True`; both checks passed. Exports through the Drive connector (download with the
  xlsx export type) work as well as a manual download.
