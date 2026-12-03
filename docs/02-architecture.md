# Architecture

**Status:** accepted 2026-11-18, after review of the open points (section 6). Covers Phase 2 decisions 5 (domain model and schema),
6 (MCP tool surface) and 7 (target estimation) for **increment 1: diet over MCP**. Decisions 1–4
are ADRs 0002–0005; this document builds on them and does not repeat them.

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
