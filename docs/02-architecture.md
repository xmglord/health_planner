# Architecture

**Status:** sections 1–6 accepted 2026-11-18, after review of the open points (section 6); section
7 (increment 2) accepted 2026-12-16. Sections 1–6 cover Phase 2 decisions 5 (domain model
and schema), 6 (MCP tool surface) and 7 (target estimation) for **increment 1: diet over MCP**.
Decisions 1–4 are ADRs 0002–0005; this document builds on them and does not repeat them.

Inputs: the provisional model and defect catalogue (`docs/01-research.md`, task 6), the target
rules (task 8), and the current workflow (task 3).

---

## 1. Shape of the system

```
Claude client (web, mobile, Claude Code)
        │  MCP over HTTPS, OAuth (ADR 0005)
        ▼
┌──────────────────────── one Python process (ADR 0002) ────────────────────────┐
│  MCP tools  ──►  application services  ──►  domain (pure functions)           │
│                         │                     totals, inventory, targets      │
│                         ▼                                                     │
│                 repositories (SQLAlchemy Core)  ──►  SQLite file (ADR 0003)   │
└───────────────────────────────────────────────────────────────────────────────┘
        Litestream ──► R2 (off-site, continuous)
```

- The **domain layer has no I/O**: it takes values and returns values. Every number the user sees
  comes from it, so it is where the test vectors of ADR 0002 apply.
- **Tools are thin.** A tool validates its input, calls one application service and returns the
  service's result. A tool never computes a number itself.
- The **import** (task 6) is a separate command that writes through the same services, so the
  invariants hold for imported rows as well.

---

## 2. Invariants

These are the rules increment 1 is tested against. Each one closes a defect class from task 6 or a
failure seen in the current workflow.

| # | Invariant | Closes |
|---|---|---|
| I1 | No stored total. Day, meal and plan totals, stock on hand and target adherence are computed on read | D8, LLM arithmetic |
| I2 | Every tool that writes returns the recomputed state it changed, such as the day's totals and what remains, so the model never sums anything | 550 writes in 66 days with sums done by the LLM |
| I3 | Every quantity has a unit from a closed set (`g`, `ml`, `piece`, `package`, and the household measures `tbsp`, `tsp`, `cup` at 15, 5 and 240 ml); conversion only goes through fixed factors and fields stored on the product | D11, D14 |
| I4 | Unknown is `NULL`, never 0. Totals report how much of the day they cover for each nutrient | D4, D12 |
| I5 | Every intake entry has a provenance: `weighed`, `label_portion`, `estimated_photo` or `estimated_description` | rule 1, ADR 0001 |
| I6 | A number transcribed by the model, such as a nutrition label, does not reach the catalog until the user confirms it | label transcription errors |
| I7 | Stock is the sum of inventory movements; consuming a catalog product writes a movement | D10 |
| I8 | Rows are never edited in place. A correction supersedes the old row and keeps it for audit | auditability, rule 1 |
| I9 | Write tools are idempotent through a client-supplied key, so a retried call does not log twice | about six HTTP requests per tool use (task 4) |
| I10 | Targets come only from the estimator and the bounds (section 5). A target outside the bounds cannot be saved | rule 4, D5 |
| I11 | A diet day is a local calendar date in a configured time zone, and it ends at a configured cutoff (default 04:00), not at midnight: a write before the cutoff belongs to the previous day unless it names its day explicitly | food eaten after midnight (task 6); the user's late dinners (Phase 3, task 1) |

---

## 3. Domain model and schema

Tables for increment 1. Types are SQLite affinities, written portably (ADR 0003). Every table has
`id INTEGER PRIMARY KEY` and `created_at`. Superseded rows carry `superseded_by` (I8).

### Catalog

**`product`**

| Column | Type | Notes |
|---|---|---|
| `name`, `brand` | TEXT | brand nullable; normalized at import (D15) |
| `category` | TEXT | `staple`, `occasional`, `one_off`, `candidate` |
| `unit` | TEXT | `g`, `ml`, `piece`: how quantities of this product are logged |
| `basis_quantity`, `basis_unit` | REAL, TEXT | 100 g, 100 ml or 1 piece: a label printed on another g or ml basis is rescaled to 100 by the server (2026-11-28) |
| `printed_basis_quantity`, `printed_basis_unit` | REAL, TEXT | nullable; the label's own basis when it was not 100 (0006) |
| `basis_state` | TEXT | `as_sold`, `thawed`, `prepared` (D11) |
| `kcal`, `protein_g`, `fat_g`, `carbs_g` | REAL | per basis; **nullable** (I4); fat is new (task 8); carbohydrates are the label's available carbohydrates |
| `saturated_fat_g`, `trans_fat_g`, `sugars_g`, `added_sugars_g`, `fiber_g`, `sodium_mg` | REAL | per basis; nullable; the rest of the NOM-051 label, totalled with coverage, never targeted (added 2026-11-20) |
| `source` | TEXT | `label`, `generic`, `third_party_db`, `estimated` |
| `source_detail` | TEXT | free text, e.g. the database name |
| `package_quantity`, `package_unit` | REAL, TEXT | nullable |
| `yield_ratio` | REAL | as sold to `basis_state`, e.g. thaw yield 0.94 (D14), or the edible portion of a product bought with the bone |
| `density_g_per_ml` | REAL | nullable; e.g. milk |
| `piece_weight_g` | REAL | nullable; slices, eggs |
| `status` | TEXT | `proposed` or `confirmed` (I6) |
| `supersede_reason` | TEXT | nullable; on a product superseded by a correction: `transcription_error` (entries resolve to the successor) or `label_changed` (entries keep this row); added 2026-11-19 |
| `corrects_id`, `correction_reason` | INTEGER, TEXT | nullable; on a **proposed** correction: the confirmed product it corrects and why, kept until confirmation writes `superseded_by` and `supersede_reason` on the old row; added 2026-11-20 (migration 0003) |

### Inventory

**`inventory_movement`**: `product_id`, `kind` (`opening_balance`, `purchase`, `consumption`,
`adjustment`, `waste`, `other_use`), `quantity` (signed, in the product's unit), `occurred_at`,
`intake_entry_id` (nullable, set on consumption), `note`. Stock on hand is
`SUM(quantity) GROUP BY product_id` (I7). A recount writes an `adjustment` equal to the difference.

### Plan

**`plan_template_item`** (added 2026-11-19): `day_type`, `meal`, `planned_time`, `product_id`
(nullable), `quantity`, `placeholder_text`, `note`. One template per day type.

**`plan_item`**: `day` (date), `meal` (`breakfast`, `lunch`, `dinner`, `snack`), `planned_time`,
`product_id` (nullable), `quantity`, `placeholder_text` (nullable, for "eating out, log the real
thing"; it carries no numbers), `note`. The planned day type lives on **`day`**.

Both plan tables gain `removed_at` (added 2026-11-20, migration 0004): replacing a plan or a menu,
or dropping a line at confirmation ("the bread line is dropped"), has no one-to-one successor, so
the row is marked and kept for audit (I8). A plan line is pending until a live entry links to it
through `plan_item_id`.

`plan_item` also gains `prepared_quantity` and `prepared_at` (added 2026-12-24, migration 0009): a
meal weighed ahead of eating it, in the line's own unit. The planned amount stays as it was.
Weighing again overwrites the first weight, which nothing had used; what is audited is the entry
written when the meal is confirmed (R9.17). `adjusted_quantity` and `adjusted_at`, in the same
migration, hold what a line went down to after eating more than planned (R9.20); `quantity` keeps the
first plan, so it can be put back. `prepared_g` (migration 0010) is what a line planned in pieces
weighed; its `prepared_quantity` is then the pieces.

**`model_call`** (added 2026-12-25, migration 0012): `called_at`, `purpose`, `model`,
`input_tokens`, `output_tokens`, `cost_usd`. What each label read for the phone cost, to stop at the
month's limit (ADR 0010). It never holds what was read.

### Log

**`day`**: `date` (unique), `planned_type` (set by the plan), `actual_type` (`strength`, `cardio`,
`rest`, `strength_cardio`, extensible; null until it differs from the plan or the day closes),
`flags` (`travel`, `atypical`; D4, D7; `fast` dropped 2026-11-19 under rule 4), `closed_at`
(nullable), `note`. The day's target follows `actual_type`, falling back to `planned_type`.
Closing is a marker, not a lock: writes after it are accepted and their result says the day had
been closed.

**`intake_entry`**: `day`, `meal`, `logged_at`, `product_id` (nullable), `quantity`, `unit`,
`quantity_state` (`as_sold`, `thawed`, `prepared`: the state the quantity was measured in;
defaults to the product's `basis_state`; added 2026-11-19), `pieces` (nullable; added 2026-12-03,
migration 0008: the whole pieces eaten when `quantity` is their measured weight, which the
consumption movement follows, requirements R2.18), `provenance` (I5), `confidence` (nullable, 0–1, for estimates), `free_item_name` (nullable) and
`free_kcal`, `free_protein_g`, `free_fat_g`, `free_carbs_g` (nullable), `price` (nullable; one
configured currency; added 2026-11-19 for eating out), `occasion` (nullable label grouping the
dishes of one outing; added 2026-11-19). The `free_*` columns are
used only when no product fits an estimate. `plan_item_id` (nullable) links an entry to the plan
line it confirms. `removed_at` (nullable; added 2026-11-20, migration 0003) marks an entry that
`correct_entry` removed: it is superseded by nothing, so it cannot use `superseded_by`, and the
row stays for audit (I8). Idempotency lives in `idempotency_record`, per tool and key (I9).

**`legacy_daily_summary`** (import only): `day`, `kcal`, `protein_g`, `provenance` =
`legacy_llm_total` (D9).

### Body and targets

**`body_measurement`**: `measured_at`, `weight_kg`, `fat_pct`, `muscle_pct`, `visceral_fat`,
`condition` (defaults to the user's usual one), `counts_for_day` (one per day; D18).

**`target_set`**: `effective_from` (date), per day type `kcal`, `protein_g`, `fat_g_min`, and
`protein_g_max`, the user's protein ceiling (added 2026-11-19; at or above `protein_g`),
`method` (`imported`, `estimated`, `respread`, or `manual` for a set the operator writes with a
reason, added 2026-12-02), the `weekly_pattern` it was spread with (added 2026-11-20), the
estimator inputs it was computed from (window, trend slope, mean intake, energy density) or a
manual set's reason and inputs, `accepted_at`. A day's target is the latest set with
`effective_from <= day` (D5).

### What a day's total is

For each entry, convert the quantity from its `quantity_state` to the product's `basis_state` with
`yield_ratio`, and to the basis unit with `density_g_per_ml` or `piece_weight_g`, then scale the
nutrients by quantity over basis. Consumption leaves stock as sold, so a quantity measured thawed or
prepared is converted back through `yield_ratio`. Free
estimated items add their `free_*` values. The result reports, per nutrient, the total plus
**coverage**: the share of the day's logged mass whose value for that nutrient is known (I4). A
free item measured in millilitres has no density, so it counts as 1 g/ml, and the result says so. It
also splits the totals into weighed and estimated. This function is the first entry in the shared
test vectors.

---

## 4. MCP tool surface

Grouped by the loop the user runs today: plan, confirm, log the unexpected, keep the catalog and
the pantry, review. Every tool result is JSON with the recomputed state (I2). The signatures below
are a summary; the contracts in `docs/03-requirements.md` §2 are authoritative.

| Tool | Writes | Purpose |
|---|---|---|
| `get_day(day)` | no | Targets, plan, logged entries, totals with coverage, remaining to target |
| `search_products(query, limit)` | no | Catalog matches for the model to pick from. The model chooses an id; it never invents values. `one_off` products appear only when asked for |
| `get_inventory()` | no | Stock per product, from movements |
| `get_trends(days)` | no | Weight trend, mean intake, current expenditure estimate with its window, target history |
| `get_weight_trend(from_day, to_day, window_days)` | no | *(2026-12-03, requirements R2.20)* The weight part of `get_trends`, taken ahead: counting weigh-ins with their moving average per measure, the last window against the one before, and the smoothed trend of §5 |
| `propose_plan(day, items, solve)` | no | Checks a candidate plan against stock and targets and returns totals and gaps. With `solve`, it also computes the quantities of the items marked to solve so the meal meets a goal (energy, or energy and protein; by default the meal's planned values), within the bounds the user gives, rounded to practical steps. Planning stays conversational; the arithmetic does not |
| `save_plan(day, items, key)` | yes | Stores the plan, replacing that day's plan; with only a day type, fills it from that type's template |
| `save_plan_template(day_type, items, key)` | yes | Stores the menu of a day type, applied by `save_plan` (added 2026-11-19, Phase 3 task 2) |
| `confirm_planned(day, meal, adjustments, key)` | yes | The common case: "eaten as planned, except these weights". Writes intake entries and consumption movements |
| `log_intake(day, meal, items, key)` | yes | Unplanned food. Each item is either a product with a quantity, or an estimate: preferably a product with an estimated quantity, and only as a last resort a free item with estimated nutrients. Always with provenance and confidence |
| `propose_product(fields)` | yes | A label transcription becomes a `proposed` product, and the tool returns it for the user to check (I6) |
| `confirm_product(product_id, key)` | yes | The user confirms it and the product can be used |
| `record_purchase(product_id, quantity, key)` | yes | A purchase movement |
| `recount(product_id, counted_quantity, key)` | yes | An adjustment to the counted stock; the import cutover uses it |
| `record_stock_out(product_id, quantity, reason, key)` | yes | Stock that leaves without being eaten by the user: `waste`, or `other_use` (cooked for someone else, a one-off product written off). Writes a movement, never an intake entry |
| `get_shopping_list(from_day, to_day)` | no | Planned quantities minus stock on hand per product, rounded up to whole packages where the package size is known |
| `log_body_measurement(fields, key)` | yes | Morning weigh-in; returns the updated trend |
| `update_day(day, planned_type, actual_type, flags, close, key)` | yes | What the day is planned to be, with no plan or template needed (2026-11-28), and what it turned out to be, at any time (plans change: an illness cancels a workout), and closing it. Returns the day's totals against the target of its type |
| `propose_targets()` | no | Runs the estimator (section 5) and returns new targets, checked against the bounds and the cadence |
| `accept_targets(key)` | yes | Stores the proposed set (I10) |
| `correct_entry(entry_id, fields, key)` | yes | Supersedes an entry (I8) |

**Increment 1 ships seventeen of them** (revised 2026-11-19, see section 6): `get_day`,
`search_products`, `get_inventory`, `get_shopping_list`, `propose_plan`, `save_plan`,
`save_plan_template`,
`confirm_planned`, `log_intake`, `correct_entry`, `propose_product`, `confirm_product`,
`record_purchase`, `recount`, `record_stock_out`, `log_body_measurement` and `update_day`. Only
`propose_targets` and `accept_targets` wait: imported target sets cover the first 14 days, until
`propose_targets` is due. How reliably the model picks the right tool is measured
in the agent evaluation, and that measurement decides whether tools merge or split.

**Photos:** the model looks at the photo and calls `log_intake` with an `estimated_photo` item.
Whenever a catalog or generic product fits, the estimate is a quantity of that product, so the
nutrients still come from the catalog. This narrows what the model estimates to a portion size.

---

## 5. Target estimation

Decision 7. Implements the rules of task 8, all as pure functions:

1. **Trend weight:** exponential smoothing at 10% over the weights that count for each day; days
   without a measurement carry the trend forward.
2. **Expenditure:** mean intake over the window, minus the trend's least-squares slope (kg/day,
   negative when losing) times the energy density, over a **28-day** window. Intake comes from
   entries, or from legacy summaries for imported days. Windows that contain flagged days are reported as flagged. With fewer than
   28 days, the prior is used: Mifflin-St Jeor times an activity factor.
3. **Energy density: 7,700 kcal/kg.** It overestimates the energy of weight lost for leaner people
   (Hall, 2008), so it inflates expenditure and therefore the targets. The error falls on the side
   of eating more and losing more slowly, which is the safe side for rule 4. It is a named
   constant, recorded with every target set, so it can be revisited with data.
4. **Weekly target** = expenditure minus the deficit for the chosen rate, with the rate clamped to
   **0.5–1% of body weight per week**. It is spread across day types with the user's configured
   offsets and weekly pattern (days of each type), and then each day type's target must stay at
   or above **1,500 kcal**. A new pattern re-spreads the weekly average in force, outside the
   cadence; a week that differs from the pattern does not (requirements R3.11–R3.12).
5. **Protein** between 1.6 and 2.2 g/kg of trend weight, at the user's chosen value, under a
   ceiling bounded per day type by 2.5 g/kg and 35% of that type's energy (requirements R5.23,
   added 2026-11-20). **Fat** has
   a floor of 20% of the energy target, checked once the catalog carries fat. Carbohydrates fill
   the rest; they are not targeted.
6. **Cadence:** at most one new target set every 14 days, and at most a 150 kcal/day change in the
   weekly average per set. These are design choices: they keep noise from steering the targets.

The user chooses the rate and the day-type offsets; the code computes everything else.

---

## 6. Review outcome (2026-11-18)

1. **I6 stays:** the user confirms every label transcription before the product is used.
2. **7,700 kcal/kg stays** as the energy density for now, recorded with every target set.
3. **Start with eleven tools and measure** (section 4), rather than all seventeen or merging up front.
   *Revised 2026-11-19:* the chat history shows actions the eleven did not cover on most days
   (closing the day with its type on 51 of 66 days, a shopping list on 14, a recount on 13, stock
   leaving uneaten on 6, corrections on at least 6, counted by keyword in Phase 3, task 1).
   Without tools the model would do that arithmetic, against rule 1. Increment 1 therefore ships
   sixteen: `update_day` (named `set_day_type` until then), `recount` and `correct_entry` move
   in, and `get_shopping_list` and `record_stock_out` are new. The agent evaluation still decides
   merges and splits. Task 2 added a seventeenth, `save_plan_template`, because the user plans
   from a fixed menu per day type.
4. **Day-type offsets** default to today's targets (strength +450, cardio +350 over rest) until the
   user sets others.
5. **Training tables** are out of scope; increment 2 adds them next to `day` without changing it.

---

## 7. Increment 2: training

**Status:** accepted 2026-12-16, after review with the user in four parts (task 4 of increment 2 in
`docs/00-phase-plan.md`). Builds on ADR 0007 (progression rules) and ADR 0008 (Garmin) and does
not repeat them. Sections 1–5 stay as they are: training adds tables, tools and one adapter.

Inputs: the training chat export (how sessions are prescribed and reported today), the strength
activities on the watch since the first structured sets, the Garmin spikes (`docs/01-research.md`,
task 9) and the decisions of 2026-12-14 and 2026-12-16.

### 7.1 Scope

- **In:** strength, planned onto the watch and read back set by set; running, planned onto the
  watch as structured workouts (easy zone 2 runs, the long run, intervals; decided 2026-12-16)
  and read back as a summary, under the cap of ADR 0007 decision 6; and every other activity the
  watch records (walks, hikes, climbing, rowing), read back as a summary. Commute walks are
  stored but are not training: they count toward neither the day type nor the run cap.
- **Out:** flexibility and mobility, which the watch does not measure; they stay a free-text note
  on the session. The old free-text strength log is not imported (decided 2026-12-14).
- **How the user works today, and what the design keeps:** sessions follow a weekly split of
  session types, each with a stable list of exercises, but every session is assembled on its day,
  with small changes most days and large ones on some: an outdoor station unusable in the rain,
  a trip without some implements, an illness, a sore joint. One day often holds a strength part
  and a run. The prescription is read before starting, with the notes first, each change against
  the last session marked next to its exercise, and stop criteria stated objectively (a heart
  rate in bpm, a technique breakdown), never as "if you can hold it". The report after it is
  "done as prescribed" for most exercises and a short deviation for the rest. Skill practice
  (balance holds) is logged as attempts with their seconds. (Measured on the training chat export
  of 2026-12-16 and the training project's memory.)

### 7.2 Shape

```
MCP tools ──► training services ──► domain: progression (ADR 0007), session builder,
                    │                        set matching, run cap  (pure functions)
                    ├──► repositories ──► SQLite (same file, same replica)
                    └──► Garmin adapter ──► python-garminconnect ──► Garmin Connect
                              tokens file on the volume (ADR 0008)
```

- The **Garmin adapter** is the only code that imports the client. It translates between Garmin
  payloads and domain values, and it raises one error type that the tools turn into the message
  of ADR 0008 decision 3. Tests replace it with a fake; nothing else knows Garmin exists.
- The **session builder** is pure: from a planned session it produces the watch workout (steps,
  repeats, open rests, timed holds with their transition, sides, drop segments, loads rounded to
  0.5 kg, step descriptions). Its output is checked by test vectors, not against Garmin.
- **Set matching** is pure: from the planned sets and the sets read back, it produces the
  pairing, the differences and whether the counts match (ADR 0008 decision 4.2).

### 7.3 Invariants

Increment 1's invariants hold for training (I1 no stored totals, I8 supersede instead of edit,
I9 idempotency keys, I11 the day and its cutoff). New ones:

| # | Invariant | Why |
|---|---|---|
| T1 | Every prescribed load, repetition count, duration and variation comes from the progression rules (which honour the user's open holds), or from an override the user stated, recorded with its reason. The model never proposes a number of its own | rule 1; today the chat chose the next step |
| T2 | A prescription stores the parameter set and the inputs it was computed from (the sets it read, the rule that fired), so it can be recomputed later | ADR 0007 decision 8 |
| T3 | An override may hold or lower what the rule computed, or choose another rung or exercise; it may not raise a load by more than the rule's step bound | rule 4; ADR 0007 bounds hold by construction |
| T4 | Every logged set has an origin: `watch_planned`, `watch_relabelled`, `manual` or `imported` | ADR 0008 decision 4 |
| T5 | The exact load is the backend's. A set read from the watch takes the exact load of its planned set when the watch value equals that load rounded to 0.5 kg; otherwise it keeps the watch value and is marked as changed on the watch | ADR 0008 decision 5 |
| T6 | A Garmin activity is stored once: its id is unique. Reading it again is an explicit request that supersedes the stored sets and returns the differences | ADR 0008 decision 4 |
| T7 | Before any write that replaces an activity's sets in Garmin, the sets it replaces are stored | `set_activity_exercise_sets` replaces all of them |
| T8 | A session linked to a planned session belongs to the planned session's day, whenever it was done. An unplanned one follows I11 | sessions moved to the next morning keep their day |
| T9 | Progression reads stored sets only, never a live Garmin read | ADR 0008 decision 6 |

### 7.4 Domain model and schema

Same conventions as section 3: portable SQL, `id` and `created_at` on every table,
`superseded_by` where rows are corrected.

#### Catalog

**`exercise`**: one row per variation the user can be prescribed.

| Column | Type | Notes |
|---|---|---|
| `name` | TEXT | the user's own name, in the language they use; unique |
| `ladder_id`, `rung` | INTEGER, INTEGER | nullable; the variation ladder it sits on and its position, easiest first (ADR 0007 decision 2) |
| `measure` | TEXT | `reps` or `seconds` |
| `laterality` | TEXT | `bilateral`, `unilateral` (two sets per round, one per side), `alternating` (one set, one side's count) |
| `bodyweight` | INTEGER | 1 when the body is the base load and implements add to it; 0 when the implement is the whole load |
| `garmin_category`, `garmin_name` | TEXT | the exact Garmin pair; `garmin_name` null means the generic category, with `name` in the step note (ADR 0008 decision 5) |
| `garmin_weighted_name` | TEXT | nullable; the name used when the set carries load (2026-12-24) |
| `big_jump` | INTEGER | 1 when the variation is much harder than the one before it, so it starts without load (2026-12-24) |
| `garmin_aliases` | TEXT | JSON list of other pairs that map here on read: the watch's guesses and names used in the past |
| `setup_note` | TEXT | nullable; how it is set up, printed in the step description |
| `setup_offset_s` | INTEGER | timed exercises only; seconds the watch counts while the user gets into position, which the transition step does not remove (reviewed 2026-12-16). Default 0; the user sets it |
| `retired_at` | TEXT | nullable; no longer prescribed, kept for history |

**`ladder`**: `name`. A ladder orders the variations of one movement (ADR 0007 decision 2).

**`implement`**: `name`, `kind` and `unit` (`kg` or `lb`, the unit it is labelled in).

| `kind` | Meaning | Its loads |
|---|---|---|
| `fixed_set` | separate fixed loads, such as a rack of dumbbells | one row per available load |
| `configurable` | one implement with removable parts, such as a vest with bags | one row per part (the shell, each bag), each weighed; a configuration is the list of parts worn |
| `ordinal` | bands and other tools whose effect is an order, not a load (ADR 0007, B3) | one row per level, no kilograms |
| `equipment` | what an exercise needs but adds no load: rings, a bench, a box, a treadmill | none |

**`exercise_slot`** (2026-12-24): `exercise_id`, `implement_id`, `count`: the implements an exercise
can carry as load, and how many of each (two dumbbells of a pair). The next load is searched here.

**`exercise_equipment`**: `exercise_id`, `implement_id`: what an exercise cannot be done without.
On a day when the user says some implement is unavailable (rain on an outdoor station, a trip),
`propose_session` marks the exercises that need it, and the user picks substitutes.

**`exercise_region`**: `exercise_id`, `region` (a closed list, such as `shoulder_right`,
`elbow_left`, `wrist_right`, `lower_back`, `knee_left`): the body regions an exercise loads.

**`restriction`**: `from_day`, `to_day` (nullable), `regions` (JSON list), `reason` (free
text). `propose_session` marks, never removes, every exercise that loads a restricted region on
the day; the chat decides with the user what to do with it (open point 7).

**`implement_load`**: `implement_id`, `label` ("two small bags"), `load` (in the implement's
unit; null for `ordinal`), `level` (order within the implement), `measured` (1 when weighed, 0
when taken from the label: a vest's real weight differed from its nominal one in the chat
history, while dumbbells are used at their printed weight; reviewed 2026-12-16), `retired_at`.
For a `fixed_set` the next load of ADR 0007 decision 1 is the next `level` up; for a
`configurable` it is the next heavier combination of parts. Its size against 10% of the current
load decides between load and repetition progression.

A set's load is a list of **load components**, each an `implement_load` and a count (two
dumbbells of a pair, the vest shell and two bags). The total in kilograms is computed on read (I1);
the components are what the step description shows.

**`progression_params`**: the parameters of ADR 0007 for one exercise, effective-dated like
target sets: `exercise_id`, `effective_from`, `rule` (`double_progression`, `ladder`, `none`),
`r_min`, `r_max` (repetitions or seconds), `p` (load step, 0.02–0.10), `sessions_to_advance`
(2), `revert_margin` (2), `jump_margin` (2, before a large load step), `max_sets` (6), `stall_exposures` (3), `working_sets`, `reason`. A prescription
references the row it used (T2).

**`progression_hold`** (reviewed with the user 2026-12-16): `exercise_id`, `from_day`, `reason`,
`released_on` (nullable). The user decides after a hard session to stay where they are, and only
after several sessions decides the exercise is consolidated. While a hold is open, the rule
prescribes the same values with outcome `hold`, and those exposures count neither toward a stall
(ADR 0007 decision 4) nor toward the consecutive sessions needed to advance; the rule resumes on
release from the last values. A one-off change on a single day stays a prescription override
(T1, T3).

#### Program

**`session_type`**: `name` (the user's, such as "push" or "legs and core"), `note`. The weekly
split lives as a pattern of session types per weekday, like the diet's weekly pattern, and
suggests the type of a day; it never forces it.

**`session_template_item`**: `session_type_id`, `position`, `exercise_id`, `set_type`,
`station` (nullable label that groups consecutive items done in one place or setup, such as
"rings, pull-up setup"; the station's first item carries its setup note), `transition_note`
(nullable; "take the vest off here"), `removed_at`. The template is a starting list: it holds
order and grouping, never numbers. Numbers come from the rules on the day.

#### Plan

**`planned_session`**: one part of a day's training, sent to the watch as one workout. A day can
hold several, such as a strength part and a run. `day`, `kind` (`strength` or `run`),
`position` (order in the day), `session_type_id` (nullable for a one-off), `status` (`draft`,
`saved`, `on_watch`, `done`, `skipped`), `notes_before` (what the user reads before starting:
the changes of the day and reminders), `garmin_workout_id` and `scheduled_on` (nullable),
`removed_at`.

**`prescription`**: one exercise in a planned session.

| Column | Type | Notes |
|---|---|---|
| `planned_session_id`, `position` | INTEGER | the order the user does them in |
| `exercise_id` | INTEGER | the rung of the day, for a ladder |
| `set_type` | TEXT | `working`, `drop`, `max_test`, `warmup` (ADR 0007 decision 5), and `skill`: practice attempts, prescribed as a number of attempts and logged with each attempt's seconds, with no progression rule |
| `params_id` | INTEGER | the `progression_params` row used (T2) |
| `rule_outcome` | TEXT | `progress_reps`, `progress_load`, `advance`, `hold`, `revert`, `step_back`, `deload`, `first_time`, `none` |
| `rule_inputs` | TEXT | JSON: the exposures read and the values the rule saw |
| `override_reason` | TEXT | nullable; set when the user changed what the rule computed (T1, T3) |
| `tempo`, `note` | TEXT | nullable; pauses and tempo are part of the variation (ADR 0007, B4), shown in the step description |
| `station`, `transition_note` | TEXT | copied from the template, editable on the day |

**`prescribed_set`**: `prescription_id`, `round`, `side` (`left`, `right`, null), `segment`
(drop-set segment, null otherwise), `target` (repetitions or seconds), and its load components.
These rows are what the watch workout is built from and what set matching pairs against, so a
unilateral exercise has two per round and a drop set one per segment (ADR 0008 decision 5).

**`run_prescription`**: the run of a `planned_session` of kind `run`. `run_type` (`easy`,
`long`, `intervals`, and others as the running rules define them), `warmup_s`, `cooldown_s`,
`main` (JSON: a duration or a distance, or the interval structure: repeats, work, recovery),
`intensity` (an upper heart rate in bpm for easy runs, a zone or pace range for intervals),
`stop_criteria` (text built from the numbers, such as "above 150 bpm, slow down until 140"),
`surface` (`treadmill` or `outdoor`), the rule inputs and outcome as for strength (T2).

**`hr_zones`**: the user's heart-rate settings, effective-dated: `max_hr`, `resting_hr`,
`lthr`, `method` (as set on the watch) and the zone bounds in bpm derived from them. Every run
intensity is printed in bpm from these.

#### Log

**`training_session`**: one activity done.

| Column | Type | Notes |
|---|---|---|
| `day` | TEXT | by T8 |
| `kind` | TEXT | `strength`, `run`, `walk`, `hike`, `climb`, `row`, `other` |
| `counts_as_training` | INTEGER | 0 for commute walks; set by kind, editable per session |
| `planned_session_id` | INTEGER | nullable |
| `garmin_activity_id` | INTEGER | nullable, unique (T6) |
| `source` | TEXT | `garmin` or `manual` |
| `started_at`, `duration_s`, `active_s` | | active time is the sum of active sets for strength, moving time for cardio |
| `avg_hr`, `max_hr`, `kcal` | | nullable (I4) |
| `distance_m`, `elevation_gain_m`, `avg_cadence`, `max_cadence` | | nullable; cardio |
| `indoor` | INTEGER | treadmill or outdoors; the watch's own value |
| `incline_pct` | REAL | nullable; treadmill incline as the user reports it, so treadmill runs compare with each other. Speed is not stored: the user calibrates the treadmill distance on the watch, and distance and pace come from the watch |
| `note` | TEXT | what the watch lacks: incline, flexibility work done, how it felt |

**`logged_set`**: `training_session_id`, `position`, `exercise_id` (nullable while unmatched),
`prescribed_set_id` (nullable), `set_type`, `side`, `reps`, `seconds` and `watch_seconds` (for a
timed set read from the watch, `seconds` = `watch_seconds` − the exercise's `setup_offset_s`,
floored at 0, and the offset applied is stored with the set so the value stays reproducible),
its load components or,
for an imported or changed set, `load_kg` alone (T5), `load_precision` (`exact` or
`watch_rounded`), `rir` (nullable, ADR 0007 decision 3; reported for every working set, in a
compact format the chat asks for after the session, reviewed 2026-12-16), `origin` (T4),
`garmin_set_index`,
`note` ("feet down at rep 7 in the last set").

**`garmin_snapshot`**: `garmin_activity_id`, `kind` (`read` or `replaced_before_write`),
`payload` (the JSON as Garmin returned it), `read_at`. Every read is kept: it is the audit trail
for T5 and T6, the backup of T7, and lets a mapping bug be fixed by re-deriving without calling
Garmin again.

**Amendments of the first slice** (2026-12-25, migration 0013; the schema in code is the
reference):

- **`track`** (new): `name`, `rule`, `exercise_id` (where it starts), `start_load`. It is what
  progresses. Two exercises of one ladder advance independently, and one exercise in two session
  types shares its history, so history hangs from neither the exercise nor the template:
  template items, prescriptions, holds and logged sets point at a track. `rule` moved here from
  `progression_params`.
- A load is stored as JSON, the parts used by implement (`{implement: [part]}`), not as component
  rows: it is what the rules read and write. A part some past session used cannot be taken away.
- `implement_load.base` marks the part an implement is never used without (a vest's shell).
- **`training_proposal`** (new) keeps what was proposed; `planned_session.request` keeps what the
  user asked for, so an older plan can be computed again (R8.20a).
- `logged_set.kind` says how the rules read a set (`regular`, `hold`, `override`, `deload`).
- The segments of a drop set are template items of one position, each with its own track.
- `garmin_snapshot` keeps every read with the workouts the activity was recorded from. A set read
  from the watch always ends with a load made of parts, matched or stated by the user, so there is
  no `load_kg` nor `load_precision`.
- Not created until something needs them: `restriction`, `run_prescription` and `hr_zones`, and the
  columns that only a run fills.
- The program is loaded whole from a private JSON file by `python -m health_planner program`,
  which prints the changes and writes them only with `--apply`.

### 7.5 What the rules compute

The pure functions, each with shared test vectors (ADR 0002):

1. **Next prescription** of an exercise: from its last exposures (logged working sets of the
   same exercise or ladder, deload weeks excluded) and its parameters, the outcome of ADR 0007
   decisions 1, 2 and 4 and the prescribed sets it implies. A first exposure has no history and
   takes `r_min` at the load the user names, marked `first_time`.
2. **Stall and deload**: whether the last `stall_exposures` show no progress in the key measure,
   and the deload week's sets and loads.
3. **Runs**: the next easy, long or interval session from the running rules, never longer than
   1.10 × the longest run of the last 30 days (ADR 0007 decision 6). ADR 0007 has only that cap:
   the rules for zone 2 volume, the long run and intervals are still to be researched and
   adopted (7.8). The session builder writes a run as a structured running workout.
4. **Load total and rounding**: components to kilograms, and kilograms to the watch's 0.5 kg.
5. **Session builder and set matching** (7.2).

### 7.6 MCP tools

Same rules as increment 1: thin tools, every write returns the recomputed state (I2), keys on
every write (I9). Proposed, to be cut or merged by the agent evaluation as in increment 1:

| Tool | Writes | Purpose |
|---|---|---|
| `get_training_day(day)` | no | The day's planned session with its prescriptions and notes, the sessions done with their sets, the run cap, the suggested session type from the weekly pattern, and the day type derived for the diet |
| `propose_session(day, session_type, changes)` | no | Builds the session (strength from the template, a run from the running rules) and its prescriptions, applies the user's changes (drop or add an exercise, another rung, a hold with its reason), and returns it as the user will read it. Nothing is stored |
| `save_session(day, session, send_to_watch, key)` | yes | Stores the planned session; with `send_to_watch`, uploads it and schedules it for its day, replacing a workout already sent for that day |
| `read_session(day or activity, key)` | yes | Reads the day's activities from Garmin. Strength sets are matched to the plan: when they ran the planned workout they are stored; otherwise it returns the proposed mapping and stores nothing (ADR 0008, amendment of 2026-12-24). Other activities are stored as summaries. Returns each exercise against its prescription and what the rules will do next |
| `confirm_mapping(activity, mapping, key)` | yes | The user's answer to a proposed mapping: relabels in Garmin and stores |
| `annotate_sets(session, notes, key)` | yes | What the watch lacks: RIR for every working set, deviations per set, treadmill incline, the session note. Returns the working sets still missing RIR, so the chat asks only for those |
| `log_session(day, kind, sets or summary, key)` | yes | The manual path: a session or sets the watch did not record |
| `get_progress(exercise, from_day)` | no | An exercise's history: exposures, outcomes, stalls, overrides |
| `edit_program(changes, key)` | yes | Exercises, ladders, implements and their loads, parameters, templates and the weekly pattern. Rarely used; one tool keeps the surface small |

Nine tools, next to increment 1's seventeen. Whether training lives in the diet's chat or in its
own claude.ai project is a client setting, not an architecture decision: the connector is the
same. Training starts in its own project with the connector on (reviewed 2026-12-16); with the
day type derived, nothing is copied between the two chats any more. Merging them into one is
left to real use and the agent evaluation.

### 7.7 Import

- **Strength:** every strength activity on the watch since the first structured sets, read once
  through the adapter. Exercises map through `garmin_name` and `garmin_aliases`; sets that map to
  nothing are listed for the user, as the diet import listed its defects. Loads are
  `watch_rounded`; the origin is `imported`. The snapshot of each activity is kept (7.4).
- **Other activities:** the watch's history of runs, walks, hikes and climbs as summaries, from
  the start of the user's current training plan (reviewed 2026-12-16). The sheet's
  cardio rows are not imported: the watch holds the same activities without the sheet's defects
  (D1–D3).
- **Catalog and program seed:** drafted from the training project's memory, the training chat
  and the sets on the watch, kept in the private data repository, reviewed with the user in parts
  (agreed 2026-12-16), and loaded through an operator command before the import runs, so the
  import has names to map to.
- **Parameters:** each exercise starts with ADR 0007's defaults and the rep range it is prescribed
  in today.

### 7.8 Open points for the review

1. ~~**Overrides (T1, T3).**~~ Resolved 2026-12-16: a hold is set after a session and lasts
   until the user releases it (`progression_hold`); one-day changes stay overrides. Ladders are
   the usual case; a variation chosen outside its ladder is an override. Vest parts are weighed,
   dumbbells taken from their label.
2. ~~**Day type.**~~ Resolved 2026-12-16: derived. The diet's `planned_type` keeps coming from
   the fixed weekly pattern; `actual_type` is derived from the sessions stored for the day
   (strength, a run or other cardio, both, none) and the user marks only the exceptions, which
   win over the derived value. Today the user already gives the diet chat a fixed pattern and
   reports only exceptions.
3. **Running rules.** Decided 2026-12-16: the backend plans runs (zone 2, long run, intervals),
   as the training chat does today. Two things are missing before requirements: (a) the rules,
   with sources, for each run type's duration, intensity and progression, as an amendment to
   ADR 0007, which today has only the 1.10 × cap; (b) a spike showing that the client uploads
   and schedules a running workout with heart-rate or pace targets and that the watch runs it,
   since spikes so far covered strength only. Intensity targets also need the user's heart-rate
   zones, read from Garmin or set once.
4. ~~**Template granularity.**~~ Resolved 2026-12-16: one template per session type; the user
   keeps the same list and adjusts it on the day. No variants.
5. **Tool count.** Nine tools is a guess; `confirm_mapping` and `annotate_sets` could merge into
   `read_session`. The evaluation decides, as in increment 1.
6. ~~**Drop sets.**~~ Resolved 2026-12-16: mechanical drop sets are the user's main overload
   tool, so each segment progresses by its own repetitions under decision 1 or 2 of ADR 0007.
   This reverses the part of its decision 5 that keeps drop sets out of the progression measure
   and needs an amendment to ADR 0007 before requirements.
7. ~~**Temporary restrictions.**~~ Resolved 2026-12-16: the backend tags, the chat judges.
   Exercises carry the body regions they load; `propose_session` marks the exercises a
   restriction covers, never removes them, and the chat chooses what to do with them with the
   user. The point is to take the bookkeeping off the model, not the judgement.
