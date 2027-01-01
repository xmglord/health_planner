# Requirements

Sections 1–7 are increment 1, diet over MCP. Section 8 is increment 2, training over MCP: strength
in draft, running to be written (spike 6 passed on 2026-12-24). Section 9 is increment 3, the Android client, in draft.

**Status:** complete (Phase 3). Sections 1–7 are tasks 1–7 of `docs/00-phase-plan.md`, all
reviewed with the user on 2026-11-19 and 2026-11-20.

The architecture (`docs/02-architecture.md`) says what the system is. This document says what it
must do, and how increment 1 is accepted. Every requirement is a testable statement with an
identifier (`R1.3`) that tests and later documents can cite.

---

## 1. Daily-loop scenarios

### Where the scenarios come from

Five real days from the current diet chat (exported 2026-11-17), chosen by the user as
representative and reviewed with the user step by step on 2026-11-19. The repository holds only their **shape** and a **synthetic catalog**. The
products resemble the user's, but every nutrition value and quantity here is invented, so the
scenarios can run in CI. The real days stay in the private data repository, and they become the
agent evaluation set of task 6.

Every number below comes from `test_vectors/reference.py`, which applies the rules of
architecture §3 to the synthetic catalog. After changing a scenario, run the script again and copy
its output. Targets used: rest 2,000 kcal, strength 2,450, cardio 2,350, protein 170 g. These are
synthetic, built with the default day-type offsets.

How often each part of the loop happens, counted by keyword over the 66 active days of the chat
(2026-09-13 to 2026-11-17). Keyword counts miss phrasings, so these are lower bounds:

| Action | Days | Tool |
|---|---|---|
| Morning weigh-in | 65 | `log_body_measurement` |
| Close the day ("cerramos") | 51 | `update_day` |
| A photo (food, label, menu) | 35 | `log_intake`, `propose_product` |
| Confirm a meal with weights | ≥32 | `confirm_planned` |
| Ask for the next meal | 21 | `get_day` |
| Purchase | 19 | `record_purchase` |
| Eating out | 16 | `log_intake`, `propose_plan` |
| Shopping list | 14 | `get_shopping_list` |
| Recount ("quedan N", "inventario real") | 13 | `recount` |
| Ask what is left for the day | 13 | `get_day` |
| Stock leaves uneaten | 6 | `record_stock_out` |
| Correct an entry | ≥6 | `correct_entry` |

### S1 — Rest day at home

Modelled on 2026-11-16. It covers a weigh-in, a plan changed mid-meal, confirmation with weights,
stock used for someone else, closing the day, and eating after midnight once it is closed.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | Morning weight and body fat | `log_body_measurement` | Stored, and it counts for the day |
| 2 | "Drop the bread from breakfast; how many eggs and grams of boneless then?" | `propose_plan` with the bread removed, the eggs fixed at 4 and the boneless marked to solve for energy | The planned breakfast is 755.2 kcal and 52.9 g protein. **The tool returns the quantity**: boneless 179.1 g, rounded to **179 g**, so the meal is 754.9 kcal and 57.1 g protein. Solving both eggs and boneless for energy *and* protein gives 2 eggs and 258 g instead (765.0 kcal), which is why the user's constraints matter. *(2026-11-20: rounded to the gram per R2.8; first written with 5 g steps, 180 g and 260 g.)* The model neither guesses quantities nor iterates |
| 3 | "4 eggs 242 g, boneless 106 g" | `confirm_planned` with adjustments; the bread line is dropped | Two weighed entries, two consumption movements; returns the day's totals |
| 4 | "Take 2 more eggs out of the pantry; they were for someone else" | `record_stock_out(egg, 2 piece, other_use)` | One movement of −120 g; no intake entry, and the day's totals do not change |
| 5 | Lunch weights: burger 238 g, cheese 31 g, bun 125 g | `confirm_planned` | Three weighed entries |
| 6 | "Only the shake for dinner. Rest day, close it" | `confirm_planned`, `update_day(rest, close)` | Day total **1,666.8 kcal and 126.0 g protein**. Remaining against rest: **333 kcal and 44.0 g protein**. Coverage 100%; all of it measured |
| 7 | At 00:40, after closing: "I had a yogurt after all" | `log_intake` with no explicit day | Before the 04:00 cutoff, so it lands on the closed day. The result says the day had been closed and returns its new totals |

Stock check: egg stock falls by 362 g, which is 6.03 pieces at 60 g per piece.

### S2 — Shopping day

Modelled on 2026-11-10. It covers a substitution with a looked-up product, tiny items, an unknown
nutrient, writing off a one-off product, a shopping list, a purchase typed from a label, and a
recount.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | Breakfast weights, "milk confirmed" | `confirm_planned` | Milk is 1 L a day or none, by the user's rule, so it is confirmed as one 1 L package (`label_portion`) without a weight; the weighed items carry theirs |
| 2 | "Swap the bread for this filled donut, look up how much it is; it weighs 99 g" | `propose_product` (source `third_party_db`), then `confirm_product` once the user accepts, then `save_plan` | The donut is unusable until it is confirmed (I6). The plan replaces the bread |
| 3 | "Log 4.5 g of gum, and 2 melon cubes", then "2 more cubes" | `log_intake` | The gum is weighed, with protein and fat unknown. Each melon item is a product with an estimated quantity (20 g, `estimated_description`), not a free item |
| 4 | "A teaspoon of lemon pie" | `log_intake` with a free item | Free item with 35 kcal and the other nutrients `NULL` (I4) |
| 5 | "I can't buy that cut again, take it out of the pantry" | `record_stock_out(ribeye, all, other_use)` | Stock goes to zero; the product stays in the catalog, marked `one_off` |
| 6 | "Give me the shopping list for the next 3 days" | `get_shopping_list` | Egg: 720 g needed, 300 g on hand, short 420 g, so **1 package**. Cheese: short 30 g, so **1 package**. Bread and buns: nothing to buy |
| 7 | Typing a new product from its label at the store, then what was bought | `propose_product`, `confirm_product`, `record_purchase` | One purchase movement per product |
| 8 | Recount at night: "8 new buns and 5 left from before" | `recount(bun, 13 piece)` | Stock was 4 + 8 = 12 pieces, so an **adjustment of +1 piece (+62 g)**. Within the warning threshold, so no warning |
| 9 | Dinner, "the yogurt left can't be weighed" | `confirm_planned`, `get_inventory` | Remaining yogurt comes from movements; nobody needs to weigh it |
| 10 | Close as strength | `update_day(strength, close)` | Day total **2,530.6 kcal and 181.1 g protein**. Protein coverage **99.4%**: the gum and the pie lack it. 2,482 kcal measured, 49 estimated. **81 kcal and 11.1 g protein over** the target |

### S3 — Eating out

Modelled on 2026-11-13. It covers two weigh-ins, snacks estimated from a photo, choosing from a
menu photo against what is left, a large beer, and logging late after an outage.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | Weighs in, then again after the bathroom: "the second one is better" | `log_body_measurement` twice, then `update_day` with `counting_weigh_in` | Both are stored. The second result says the day already has a weigh-in and which one counts, so the model asks the user; the user picks the second, and only it counts for the trend (D18) |
| 2 | The server is unreachable; breakfast is logged two hours later | `confirm_planned` with an explicit `day` | `logged_at` is the late time and `day` is the breakfast's day (I11). Nothing is duplicated when the client retries (I9). Had the late logging been forgotten, the breakfast would still show as planned and unconfirmed when the day closes |
| 3 | A photo of two snacks: "a 3 × 1 cm piece of one, and 4–5 pieces of the other" | `log_intake` | Two items of a catalog product with estimated quantities (5 g and 20 g, `estimated_photo`) |
| 4 | "I'm eating out; which of these suits me?" with a menu photo | `propose_plan` with each option as an estimated free item with its menu price | Before the restaurant, 1,216 kcal and 77.8 g protein remain. Philly: 316 kcal and 32.8 g left after it. Crispy chicken: 466 kcal and 42.8 g. Each option also returns its price and the difference from the cheapest. **The tool computes the comparison**; the model estimates each dish, reads the prices, and weighs nutrition against price with the user |
| 5 | "I ordered the crispy chicken and a 1 L dark beer", then a photo of a stuffed chile | `log_intake` | Sandwich and chile as `estimated_photo` free items; beer as 1,000 ml of a generic product |
| 6 | "Dinner confirmed, close it" | `confirm_planned`, `update_day(strength, close)` | Day total **2,994.1 kcal and 175.2 g protein**, **544 kcal over** the target. 1,819 kcal measured, **1,175 estimated** |

### S4 — Cooking at home

Modelled on 2026-10-31. It covers identifying an unlabelled product from a photo, a product
weighed in a different state than it is bought, and an ingredient measured in spoons.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | Breakfast weights | `confirm_planned` | Four weighed entries |
| 2 | A photo of a cut with no label: "rib eye or New York?" | `propose_product` (source `generic`, values from a reference table such as USDA or the Mexican table), `confirm_product` | A `proposed` product until the user confirms it (I6). It is a reference product, not an estimate: the values come from a table and the weight is measured. Marked `one_off`, it keeps its stock but stays out of default searches |
| 3 | "Rib eye 212 g, shrimp 225 g, bread 76 g" | `confirm_planned` | The user always weighs shrimp thawed, which is the product's basis state, so the state is not said. 225 g gives **191.2 kcal**. Stock is kept as sold (the frozen weight on the label), so it falls by **264.7 g** (yield 0.85) |
| 4 | "I cooked it with a tablespoon of salsa macha" | `log_intake` with 1 `tbsp` | The model records the measure, not a weight. Code converts it: 15 ml at 0.92 g/ml is 13.8 g, so **88.3 kcal**, still marked `estimated_description` because a spoon is not a scale |
| 5 | Close as strength | `update_day(strength, close)` | Day total **2,056.7 kcal and 182.9 g protein**; 393 kcal left, protein 12.9 g over |

### S5 — Night out across midnight

Modelled on 2026-11-14 and 15. It covers a purchase and a bite at the same moment, food and
drinks logged after midnight, an estimate corrected later, a prepared product bought by weight,
and a meal confirmed the next morning.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | "I bought 29 eggs; with the one left that's 30" | `record_purchase(egg, 29 piece)` | Returns stock of 30 pieces. A count the user gives that disagrees with the computed stock is reported, not silently accepted |
| 2 | "I bought 100 g of cheese and ate 10 g of it right away" | `record_purchase(100 g)`, `log_intake(10 g)` | Stock +100 g, then −10 g; 10 g in the day |
| 3 | "How much do I have left for lunch and the party?" | `get_day` | The remaining kcal and protein, computed |
| 4 | At 03:30 on the 15th: photos of half a pizza and a sangria, two 355 ml beers, "2 L of paloma" | `log_intake` with `day` = the 14th | Every entry belongs to the 14th (I11). Before the correction the day is **3,367.2 kcal**, 1,920 of it estimated |
| 5 | "The 2 L was mostly ice, the soda was a small bottle" | `correct_entry` | The paloma entry is superseded, not edited (I8). The day becomes **2,987.2 kcal**, **987 over** the rest target, and the old row stays for audit |
| 6 | Next day: rotisserie chicken bought prepared, 223 g eaten, "185 g left" later eaten; half a bag of popcorn | `record_purchase` (408 g, `prepared`), `log_intake` | The chicken is a prepared product weighed boneless, its basis state; skin on or off is a different product, and the model picks the one the user names. Weighed with the bone, the quantity converts through the product's edible yield, as thawing does for shrimp. Half a bag is 0.5 `package`, which code converts with the package size (80 g, so 40 g), marked estimated |
| 7 | Next morning: "I forgot to confirm last night's dinner" | `confirm_planned` with `day` = the 14th | Past the cutoff, so the model names the day. The closed day accepts it, says it had been closed, and returns its new totals; the dinner had been listed as unconfirmed when the day closed (R1.12) |

### Requirements from the scenarios

**Arithmetic stays in code (rule 1)**

- **R1.1** Every tool that writes returns the day's totals, remaining against target, coverage per
  nutrient, and measured against estimated energy, recomputed after the write (I2). Verified by
  S1–S5 against the `day_total` vectors (section 3).
- **R1.2** `propose_plan` accepts catalog items and estimated free items, and returns totals and
  the gap to the target for each candidate, so the model compares options without arithmetic.
  Given items marked to solve, optional bounds or fixed quantities for the others, and a goal
  (energy only, or energy and protein; by default the meal's planned values), it computes their
  quantities, rounded to practical steps (whole pieces, whole grams; R2.8), and reports how far
  the rounded
  result lands from the goal, or that no solution within the bounds exists. Verified by S1
  step 2 and S3 step 4.
- **R1.3** `get_shopping_list` computes planned quantity minus stock per product, rounds up to
  whole packages when the package size is known, and lists nothing for products with enough
  stock. Verified by S2 step 6.
- **R1.4** Stock is never typed. Purchases, consumption, stock-outs and recounts are movements,
  and a recount writes the difference (I7). Verified by S1 step 4, S2 steps 5 and 8, S5 steps 1–2.
- **R1.5** A recount whose difference exceeds 1 piece, for products counted in pieces, or 10% of
  the computed stock otherwise, still writes the adjustment and returns a warning with both
  figures, so a missed log or a miscount surfaces in the conversation. Verified by S2 step 8 (no
  warning at +1 piece) and a test at +2 pieces.
- **R1.6** An estimated free item can carry the price paid or listed, in one configured currency.
  `propose_plan` returns each option's price and its difference from the cheapest; it does not
  rank options, because trading nutrition against money is the user's call. Groceries carry no
  price in increment 1. Verified by S3 step 4.

**Estimates are visible and replaceable (rules 1 and I5)**

- **R1.7** An estimate is a catalog product with an estimated quantity whenever one fits. A free
  item with model-supplied nutrients is the last resort, and nutrients it does not know stay
  `NULL`. Verified by S2 steps 3–4, S3 steps 3–5, S4 step 4.
- **R1.8** A product transcribed from a label, looked up online or identified from a photo is
  `proposed` until the user confirms it. A proposed product cannot be logged, planned or bought.
  Verified by S2 steps 2 and 7, S4 step 2.
- **R1.9** `correct_entry` supersedes an entry, keeps the old row, and returns the recomputed day.
  Verified by S5 step 5.

**Days, time and retries**

- **R1.10** A diet day ends at a configured cutoff, 04:00 by default, not at midnight. A write
  before the cutoff belongs to the previous day, and any write can name its day explicitly, as
  when logging late after an outage (I11). Verified by S1 step 7, S3 step 2 and S5 steps 4 and 7. The
  cutoff fits the chat: the user sent 31 messages between 00:00 and 03:59 and none between 04:00
  and 04:59.
- **R1.11** A retried write with the same idempotency key changes nothing and returns the same
  result (I9). Verified by S3 step 2.
- **R1.12** `get_day` and closing a day list the planned items that were neither confirmed nor
  replaced, so a meal not logged during an outage, or simply forgotten, surfaces before the day
  is left behind. Verified by S3 step 2, with the late logging skipped.
- **R1.13** A single weigh-in counts for its day on its own. When another one arrives, the first
  keeps counting until the user chooses, and the result says so, so the model asks. Two weigh-ins
  are rare and the reason for preferring one is the user's. Verified by S3 step 1.
- **R1.14** A day's type comes from the plan for its date. `update_day` sets the planned type
  without a plan or a template, which planning needs before anything is saved (2026-11-28), and
  the actual type at any time,
  as when an illness cancels a workout, and the target and remaining follow at once. Closing the
  day returns its final totals. A write after closing is still accepted, and its result says the
  day had been closed. Verified by S1 steps 6–7 and the last step of S2–S5.

**Units and states (I3)**

- **R1.15** A quantity can be given in any unit the product can convert: grams, pieces through
  `piece_weight_g`, millilitres through `density_g_per_ml`, and household measures (`tbsp` 15 ml,
  `tsp` 5 ml, `cup` 240 ml) through millilitres, and `package` through `package_quantity`, so
  "half a bag" is 0.5 `package`. The model records the measure; code converts it.
  A product without a density converts at 1 g/ml, and the result says so. Stock reports grams
  and, where a piece weight exists, pieces. Verified by S1 step 4 (egg: −6.03 pieces) and S4
  step 4 (1 tbsp: 13.8 g).
- **R1.16** An entry records the state its quantity was measured in, defaulting to the product's
  basis state, so the user names it only when it differs. Nutrients use the basis state, and
  stock leaves as sold through `yield_ratio`, which covers both thawing and the edible portion of
  a product bought with the bone. Verified by S4 step 3 (225 g thawed gives 191.2 kcal and
  −264.7 g of stock) and S5 step 6.
- **R1.17** A product without a label gets its values from a reference table, not from the model,
  and goes through confirmation like any other (R1.8). A `one_off` product keeps its stock and
  history but stays out of default search results. Verified by S4 step 2.

### Findings for the architecture

Applied or proposed as a result of this task:

1. **Five tools moved into increment 1** (applied 2026-11-19, architecture §4 and §6):
   `update_day` (named `update_day` then), `recount`, `correct_entry`, and the new `get_shopping_list` and
   `record_stock_out`. Movement kinds gain `other_use`.
2. **`intake_entry` gains a `quantity_state` column** (applied 2026-11-19, R1.16). Without it the
   system has to assume a state: a thawed weight read as frozen gets a conversion it should not,
   and a frozen weight read as thawed misses one it needs.
3. **Coverage for free items in millilitres** (applied 2026-11-19, architecture §3). Coverage is
   mass-based, and a free drink has no density. It counts as 1 g/ml, as in the reference script,
   and the tool result says so.
4. **Non-food items stay out.** The chat's shopping lists include cat litter and other
   non-food items. They are not products: the shopping list covers catalog food only, and the
   model keeps anything else in the conversation.
5. **Medical context stays out** (rule 4). Clinical remarks in the real days carry over to no
   scenario, and no tool stores them.

---

## 2. Tool contracts

The seventeen tools of increment 1 (architecture §4). This section fixes what each one takes,
returns and refuses; Phase 4 turns it into typed input and output schemas, which the MCP SDK
publishes to the client as each tool's `inputSchema` and `outputSchema`.

### 2.1 Conventions for every tool

**Types**

| Type | Shape |
|---|---|
| `Day` | Local date `YYYY-MM-DD`. When omitted, the current diet day: today in the configured time zone, or yesterday before the 04:00 cutoff (R1.10) |
| `Meal` | `breakfast`, `lunch`, `dinner`, `snack` |
| `Quantity` | `{value, unit, state?}`. `value` > 0. `unit` is one of `g`, `ml`, `piece`, `package`, `tbsp`, `tsp`, `cup` (I3). `state` is `as_sold`, `thawed` or `prepared`, and defaults to the product's basis state (R1.16) |
| `Provenance` | `weighed`, `label_portion`, `estimated_photo`, `estimated_description` (I5) |
| `Nutrients` | `{kcal, protein_g, fat_g, carbs_g}` plus the label fields `saturated_fat_g`, `trans_fat_g`, `sugars_g`, `added_sugars_g`, `fiber_g`, `sodium_mg` (R4.12), each a number or `null` for unknown (I4). A free item's nutrients are the first four only |
| `Item` | Either a **product item** `{product_id, quantity, provenance, confidence?, occasion?}` or a **free item** `{name, quantity, nutrients, provenance, confidence, price?, occasion?}`. A free item's provenance must be an estimate (R1.7), and its quantity is in grams, millilitres or a household measure (R3.6). An estimate needs a `confidence` from 0 to 1. `occasion` is an optional label, such as a restaurant's name, that groups items for a subtotal |
| `Key` | Idempotency key: a string of 8–64 characters chosen by the client, unique per write |

**The day state.** Every tool that writes to a day, and `get_day`, returns a `DayState` (I2,
R1.1):

| Field | Content |
|---|---|
| `day`, `closed` | The diet day, and whether it has been closed (R1.14) |
| `day_type` | `{planned, actual, effective}`. The target follows `effective` |
| `target` | `{kcal, protein_g, protein_g_max, fat_g_min}` for the effective type |
| `totals` | Per nutrient: `{value, coverage_pct}` (I4) |
| `energy_split` | kcal `{measured, estimated}` |
| `remaining` | `{kcal, protein_g, protein_g_to_max}` against the target and the protein ceiling, negative when over |
| `unconfirmed_plan` | Planned items neither confirmed nor replaced (R1.12) |
| `assumptions` | Every default the computation used, as `{code, entry}`, e.g. `density_defaulted` for a free drink counted at 1 g/ml (R1.15, R3.4) |
| `legacy_summary` | Only on a day imported from the sheets: `{kcal, protein_g, provenance}` with provenance `legacy_llm_total` (D9). It stays apart from `totals`, which count entries only, and `remaining` is null on such a day, since the target would be compared with entries the day never had (added 2026-11-21, slice 6d) |

**Warnings and errors.** A result can carry `warnings`, a list of `{code, message, details}`: the
write happened, and something deserves the user's attention. An error means nothing was written;
the tool result is an MCP error (`isError: true`) whose structured content is
`{code, message, details}`. Codes are a closed set:

| Code | Kind | When |
|---|---|---|
| `invalid_argument` | error | A field is missing, malformed or contradicts another, e.g. a free item marked `weighed` |
| `not_found` | error | An id that does not exist |
| `product_not_confirmed` | error | A `proposed` product used in a plan, an intake or a purchase (R1.8) |
| `unit_not_convertible` | error | The product lacks the field the conversion needs, e.g. `piece` without `piece_weight_g` |
| `out_of_range` | error | A value outside the sane bounds below (rule 4) |
| `idempotency_conflict` | error | A key already used with a different payload |
| `quantity_required` | error | A planned item measured in grams or millilitres confirmed without its measured quantity (R2.10) |
| `low_confidence` | error | An estimate below the confidence threshold, without `accept_low_confidence` (R2.11) |
| `day_closed` | warning | A write to a closed day (R1.14) |
| `negative_stock` | warning | A movement leaves stock below zero: a purchase was not logged, or the package yielded more than its label. A recount settles it |
| `over_protein_max` | warning | `propose_plan` or a write leaves the day above the protein ceiling |
| `recount_difference` | warning | A recount differs by more than 1 piece or 10% (R1.5) |
| `stated_total_mismatch` | warning | A total the user stated does not match the computed stock |
| `multiple_weigh_ins` | warning | The day already has a weigh-in (R1.13) |
| `macro_energy_mismatch` | warning | A proposed product's energy differs by more than 15% from 4·protein + 4·carbs + 9·fat, a common transcription error |

**Sane bounds** (rule 4; errors, not warnings): body weight 30–300 kg, body fat 2–70%, one item at
most 5,000 g or ml, nutrients per 100 g at most 900 kcal and 100 g of each macro.

**Idempotency** (I9, R1.11). Every write takes a `key`. The server stores `(tool, key)` with a
hash of the payload and the result. Repeating the call returns the stored result and writes
nothing; the same key with another payload is `idempotency_conflict`.

**MCP annotations.** Read tools are marked `readOnlyHint`. Write tools are marked
`idempotentHint` (through the key) and not `destructiveHint`: nothing is deleted, corrections
supersede (I8).

### 2.2 Read

**`get_day(day?)`** — Everything about one diet day.
- Returns `DayState`, plus `plan` (items per meal, each marked confirmed, replaced or pending),
  `entries` (each with its id, values, provenance and confidence), subtotals per meal and per
  `occasion`, and `weigh_ins` with the one that counts.
- *(2026-11-21, after the evaluation's pilot)* Each plan line carries the kcal, protein, fat and
  carbs of its planned quantity, and `planned_by_meal` subtotals every planned product line per
  meal: asked for the next meal, the model copied an old agent's figures because the tool had
  none. `previous_weigh_in` is the last counting weigh-in before the day, and
  `change_since_previous` its difference with the day's counting one: the model had subtracted
  two days' body fat itself (R6.10).
- *(2026-12-03, R2.20)* `moving_average`: the counting weigh-ins of the 7 days ending on the day,
  averaged per measure with how many entered, so a noisy weigh-in is read against a mean.
- Used in S5 step 3; every write returns the same `DayState`.

**`search_products(query, limit = 10, include_one_off = false, include_proposed = false)`**
- Matches name and brand, case- and accent-insensitive, best first.
- Each match: `id`, `name`, `brand`, `unit`, `basis` (quantity, unit, state), `nutrients` per
  basis, `source`, `status`, `category`, `piece_weight_g`, `package_quantity`.
- `one_off` and `proposed` products appear only when asked for (R1.17, R1.8).

**`get_inventory(product_ids?)`**
- Stock per product, computed from movements (I7): in the product's unit and, where defined, in
  pieces and packages (R1.15). Negative stock is reported as it is.
- *(2026-12-03, R2.19)* A product counted in pieces also gives its `piece_weight_g` and
  `measured_piece_weight`: grams over pieces of the live entries logged with both.

**`get_weight_trend(from_day?, to_day?, window_days = 7)`** *(2026-12-03, R2.20)*
- Per diet day of the range (27 days before `to_day` by default, `to_day` the current day): the
  counting weigh-in, the moving average of each measure (weight, fat, muscle, visceral fat) with
  its count, and the smoothed weight of §5.
- `summary`: the window ending on `to_day` against the one before it, their difference per
  measure, and the weight change per week. `smoothed`: the smoothed weight on `to_day` and its
  28-day slope per week, the trend the target estimator reads, named apart so the two rates are
  not confused.
- `window_days` is 3-28; a range is at most 366 days.

**`get_shopping_list(from_day, to_day)`** (R1.3)
- For each product with pending plan items in the range: `planned`, `on_hand`, `short` and
  `packages_to_buy`, rounded up when the package size is known.
- Plan items already confirmed are excluded, because their stock has already left.
- Catalog food only (§1 findings, item 4).

### 2.3 Plan

**`propose_plan(day, meal?, alternatives, solve?)`** — Evaluates without writing (R1.2, R1.6).
- `alternatives`: a list of `{label, items}`, one or more. For each, the result gives the meal's
  totals, the projected `DayState` with it (entries so far plus the pending plan plus the
  alternative), the stock it would leave short, and `price` with `price_vs_cheapest` when every
  item carries a price.
- `solve`: `{items: [product_id…], goal: "energy" | "energy_and_protein" | Nutrients, bounds?:
  {product_id: {min?, max?}}}`. Quantities not listed to solve stay fixed. The goal defaults to
  the meal's planned values. The result gives exact and rounded quantities (whole grams or
  millilitres, whole pieces), the residual of the rounded solution, or `no_solution` with the reason (no non-negative
  solution, or a bound in the way).
- Used in S1 step 2 and S3 step 4.

**`save_plan(day, items?, meal?, planned_type?, key)`**
- `items`: product items with a meal, a quantity and an optional time, or placeholders
  `{meal, text}` for "eating out, log the real thing", which carry no numbers.
- Replaces the plan of that day, or only of `meal` when given. Confirmed items cannot be replaced.
  `planned_type` sets the day's planned type. Given `planned_type` and no `items`, the day is
  filled from that type's template, then adjusted with further calls.
- One day per call: a week is seven calls, so an error in one day does not void the others.
- Returns the new plan and the projected `DayState`. Used in S2 step 2.

**`save_plan_template(day_type, items, key)`**
- Stores or replaces the menu of a day type: product items per meal, and placeholders. The day
  types and their weekly pattern come from the training side and change only for exceptional
  days, so menus are kept per type rather than retyped per day.
- Returns the template and its totals against that type's target.

### 2.4 Log

**`confirm_planned(day?, meal, adjustments?, key)`** — The common case (S1–S5).
- `adjustments`: per planned product, a measured `quantity`, or `removed: true`; with a quantity in
  grams, `pieces` for a product counted in pieces (R2.18, 2026-12-03). An unmentioned
  item planned in pieces or packages is confirmed at its planned quantity as `label_portion`, as
  with "milk confirmed" (one 1 L package) or the shake. An unmentioned item planned in grams or
  millilitres is `quantity_required`: the user weighs or sends a photo, and does not eyeball
  (R2.10).
- Writes one entry per confirmed item, linked to its plan item, and one consumption movement per
  catalog product (I7). Returns `DayState` and the entries written.

**`log_intake(day?, meal, items, key)`** — Anything not on the plan (R1.7).
- Product items are preferred; free items need an estimated provenance and a `confidence`.
- *(2026-12-03, R2.18)* A product item of a product counted in pieces takes `pieces` next to a
  quantity in grams: the grams give the values, the pieces the consumption movement.
  `correct_entry` takes the same item.
- An estimate below the confidence threshold (0.6 by default, configurable) is refused with
  `low_confidence`, so the model asks for another photo or a detail. With
  `accept_low_confidence: true`, set only when the user says to keep it, it is stored (R2.11).
- Product items write consumption movements; free items do not, because they have no stock.
- Returns `DayState` and the entries written. Used in S2 steps 3–4, S3 steps 3 and 5, S4 step 4,
  S5 steps 2 and 4.

**`correct_entry(entry_id, replacement | remove, key)`** (R1.9, I8)
- `replacement` is a full `Item`; `remove: true` supersedes the entry with nothing.
- The old row is kept with `superseded_by`; its consumption movement is reversed by a new
  movement, never edited.
- *(2026-11-21, labelling 2026-11-12 and 11-17)* A correction of an entry that confirmed a plan
  line keeps the line confirmed: the replacement takes the link, and a removal marks the line
  removed, as `removed: true` does in `confirm_planned`. Before, the line fell back to pending,
  so the close listed it and a model could log it twice.
- Returns `DayState`, the new entry, and the superseded one. Used in S5 step 5.

### 2.5 Catalog

**`propose_product(fields, source, source_detail?, supersedes?, reason?, key)`** (R1.8, R1.17,
R2.13)
- `fields` are the `product` columns of architecture §3, including nutrients per basis, package,
  piece weight, density, yield and category. `source` is `label`, `generic`, `third_party_db` or
  `estimated`.
- With `supersedes`, the proposal corrects a confirmed product, and `reason` is required:
  `transcription_error` (the old values were never true) or `label_changed` (they were true for
  what was bought before, including a new package size). It takes effect on confirmation.
- Takes a `key` like every write, so a retry does not leave duplicate proposals. Stores a
  `proposed` product and returns it, with `macro_energy_mismatch` when it applies, for the user to
  check.

**`confirm_product(product_id, key)`**
- Marks it `confirmed`; from then on it can be planned, logged and bought. Returns the product.
- For a correction, it also supersedes the old product. With `transcription_error`, past entries
  resolve to the corrected values, closed days included, and the result lists the days whose
  totals changed. With `label_changed`, past entries keep the old values. Whatever the reason,
  stock, pending plans and templates move to the new product *(2026-11-21, labelling
  2026-10-31: a transcription error left the stock on the old row, so the corrected product
  read negative)*.

### 2.6 Inventory

All four write movements (I7) and return the product's new stock (R1.4).

**`record_purchase(product_id, quantity, stated_total?, key)`**
- A `purchase` movement, converted as sold.
- `stated_total` is the count the user gives ("with the one left, that's 30"). It is compared with
  the computed stock and raises `stated_total_mismatch` when they differ. Used in S2 step 7, S5
  steps 1, 2 and 6.

**`recount(product_id, counted, key)`** (R1.5)
- An `adjustment` movement for the difference, with `recount_difference` past the threshold.
- `counted` may be 0, "none left", the commonest count ("se acabó"); a negative count is
  `invalid_argument` *(2026-11-21, slice 7a: the pilot's label of 2026-11-16 needed it)*.
  Used in S2 step 8 and at cutover.

**`record_stock_out(product_id, quantity | all, reason, key)`**
- `reason` is `waste` or `other_use`. Writes a movement, never an entry; the day's totals do not
  change. Used in S1 step 4 and S2 step 5.

### 2.7 Body and day

**`log_body_measurement(measured_at, weight_kg, fat_pct?, muscle_pct?, visceral_fat?,
condition?, key)`**
- Stores the measurement for the diet day of `measured_at`. The first of a day counts; a later one
  raises `multiple_weigh_ins` and says which counts (R1.13).
- `condition` defaults to the user's usual one (configured), so only exceptions are stated.
- Returns the stored measurement and whether it counts, nothing more: the user does not want a
  trend update after every weigh-in (R2.15). Used in S1 step 1 and S3 step 1.

**`update_day(day?, planned_type?, actual_type?, flags?, close?, counting_weigh_in?, key)`** (R1.14)
- `planned_type` sets what the day is planned to be, so its target exists before a plan is
  saved; the actual type, once set, wins, and the planned one stays for comparison.
- Changes what the day turned out to be, at any time; `close: true` closes it; reopening is not
  needed, because writes after closing are accepted with `day_closed`.
- `counting_weigh_in` picks which weigh-in counts (R1.13, S3 step 1).
- Returns `DayState`; on closing, the final one, with `unconfirmed_plan` listing anything left
  pending (R1.12).

### 2.8 Requirements from the contracts

- **R2.1** Every tool's input and output is a typed schema published through MCP. A call that
  does not match its input schema is `invalid_argument` and writes nothing. *(2026-11-20: such a
  call is refused by the MCP SDK before the tool runs, as an error result whose text names the
  failing fields; it writes nothing, but carries no structured `code`. Every refusal raised by
  the tools themselves carries `{code, message, details}`.)*
- **R2.2** Errors and warnings use only the codes in §2.1. An error writes nothing; a warning
  accompanies a completed write.
- **R2.3** The sane bounds of §2.1 are enforced on every write, including the import.
- **R2.4** Choosing which weigh-in counts belongs to `update_day`, so `log_body_measurement` only
  ever adds a measurement.
- **R2.5** A consumption movement is reversed, never edited, when its entry is corrected or
  removed.
- **R2.6** Protein has a target and a ceiling. The ceiling is the user's choice, at or above the
  target, and every `DayState` reports the room left under it. The user had agreed a ceiling with
  the diet agent, above the target, and the agent enforced it by hand. Its sane upper bound comes from task 5: 2.5 g/kg and 35% of energy (R5.23).
- **R2.7** Stock may go negative. Blocking would stop the user from logging what was eaten because
  a purchase is missing; the warning and a recount settle it instead.

- **R2.8** The solver rounds weighed products to the gram and piece products to whole pieces;
  the user weighs whenever possible, so coarser steps would only add error. A quantity the user
  fixes is never solved. Milk is the example: by rule it is 1 L a day or none, because it cannot
  be measured at home, and the user prefers no estimate over "about 500 ml".
- **R2.9** Plans are built from per-type templates (`save_plan_template`, then `save_plan` with
  `planned_type`), one day per call.
- **R2.10** Confirming without a measured quantity is allowed only for items planned in pieces or
  packages, which are fixed portions. In the chat the user confirmed without a weight only for
  such portions: "milk confirmed" 8 times, the shake at dinner, or after giving the weights earlier
  in the thread. The user weighs or sends a photo, never eyeballs.
- **R2.11** An estimate carries a numeric confidence, and below the threshold (0.6) it is refused
  until the user adds a photo or a detail, or says to keep it. The confidence is the model's own
  and is not calibrated: the threshold is a prompt to ask, not a guarantee. The agent evaluation
  (task 6) measures how well it tracks real error, and the threshold moves with that.
- **R2.12** Each dish eaten out is its own entry, so each keeps its estimate, confidence and price
  and can be corrected alone. An optional `occasion` groups them, and the subtotal is computed.
  A single "meal out" entry would need the model to add the dishes up, against rule 1.
- **R2.13** A product correction states its reason, because the two cases need opposite
  handling. A transcription error fixes history: the old values were never true. A changed
  label keeps history: the old values were true for what was bought. Nothing is edited in place
  (I8); totals are computed on read (I1), so fixing history rewrites no entry.
- **R2.14** A different flavour or variety is a different product, even with identical nutrition
  facts. A new package size of the same product is a `label_changed` correction.
- **R2.17** *(2026-11-20, slice 5)* A category change, such as marking a product the user can no
  longer buy as `one_off` (S2 step 5), is a correction with the reason `recategorized`, decided
  with the user over a separate write tool. It changes nothing but the category (anything else is
  `invalid_argument`), keeps history, and moves stock and pending plans to the new row like
  `label_changed`.
- **R2.15** Trends and charts are a separate view, not a side effect of logging: a weigh-in
  returns only what was stored. The view comes with `get_trends` (after increment 1) and a charts
  surface, MCP Apps in the chat or the Android client. *(2026-12-03: its weight part is
  `get_weight_trend`, R2.20; a weigh-in still returns only what was stored.)*
- **R2.18** *(2026-12-03, reported by the user from daily use)* A product counted in pieces is
  logged with the pieces eaten and their measured weight together: the weight gives the values
  and the mass, and the pieces are the stock that leaves. Before, one quantity did both: in
  grams, the pantry lost the weight over the average piece and kept fractions (10.16 eggs on
  2026-12-03); in pieces, the values came from the average piece. Grams a piece outside 0.5-2
  times the piece weight are `out_of_range`, so a slipped digit is not stored; `pieces` with a
  product kept in grams or a quantity not in grams is `invalid_argument`. Plans stay in pieces at
  the average weight. Products kept in grams with pieces derived move to pieces by a product
  correction (decided by the user, 2026-12-03). Vectors: `measured_pieces`.
- **R2.19** *(2026-12-03, decided by the user)* The measured weight of a piece is reported, never
  applied: a new `piece_weight_g` is a product correction the user confirms, because it changes
  every past day logged in pieces (`days_changed`) and every plan in pieces.
- **R2.20** *(2026-12-03, reported by the user; amends R2.15 and D14)* Weight progress is read
  from means, not from one weigh-in against the previous, because bioimpedance is noisy. The
  moving average of a day is the mean of the counting weigh-ins in the window ending on it, over
  the days that have one, with the count; a window with none has no mean. The rate per week is
  the difference of the last two windows over the window times 7, and null unless each window has
  3 weigh-ins. The smoothed trend of §5 is returned beside it, named apart. This is the weight
  part of `get_trends`, taken ahead of increment 2 as `get_weight_trend`; mean intake,
  expenditure and target history stay for later. Vectors: `weight_average`.
- **R2.21** *(2026-12-24, reported by the user)* A weigh-in typed wrong is corrected from the phone:
  a new row with the same moment and condition, and the wrong one marked and kept, as with entries.
  Taking back the one that counted makes the first left that day count (R1.13).
- **R2.16** Day flags are `atypical` and `travel`. They mark days the target estimator treats with
  care; no flag names a clinical state (rule 4). *(2026-11-21: stored, and read by
  no code yet.)*
- **R2.16a** *(2026-11-21, labelling 2026-11-07)* Food eaten out is a free item even when the
  catalog holds the same product: a product item writes a consumption movement, and the
  restaurant's tortillas never left the user's pantry. The server's instructions say so, and
  that a label shown for a one-off eaten out stays a free item (2026-11-13's jerky).
- **R2.16b** *(2026-11-21, after the first full pass, decided by the user)* The server's
  instructions add three rules of the user's own workflow, which the model broke in that pass:
  weights the user reports are of food being eaten and are logged, and only when the user says
  they will eat later do they update the plan; a day is closed only when the user asks; a plan
  the assistant showed and the user accepted is saved. Tuning instructions against the set risks
  fitting it; the acceptance run judges. *(Amended after the second pass: the first wording,
  "weights given before eating update the plan", made the model put every reported weight in
  the plan and cost about 7 points of tool choice. Amended after the third pass: "a plan the user
  accepted is saved" made the model save plans on turns that only reported food or asked a
  question, 5 of that pass's 25 tool-choice failures; the rule now names explicit acceptance of
  a plan for meals or days still ahead.)*
---

## 3. Shared test vectors

ADR 0002 makes the arithmetic one specification with several implementations: the backend now, the
Android client later. This section defines the vectors that specification is tested with. They
live in `test_vectors/`:

| File | Content |
|---|---|
| `reference.py` | The rules in executable form: short, literal, no dependencies. It is the specification, not the product, and it also prints the numbers quoted in section 1 |
| `generate.py` | Writes the JSON files from `reference.py`; `--check` fails when a committed file is stale |
| `catalog.json` | The synthetic catalog every suite refers to by product key |
| `unit_conversion.json`, `day_total.json`, `weight_trend.json`, `expenditure.json`, `targets.json` | One suite each |

### 3.1 Format

Every suite file has `format_version`, `suite`, `description`, `requirements` (the identifiers it
verifies), `tolerance` and `cases`. Every case has an `id` unique in its suite, a `description`, an
`input` and an `expected`. `expected` is either the full output or `{"error": code}`, with a code
from section 2.1. Dates are ISO strings; an unknown value is `null` (I4).

A case can carry a `derivation`: the expected values worked out by hand. `generate.py` asserts
that the reference agrees with every derivation, so the vectors do more than restate the reference.
53 of the 82 cases carry one.

### 3.2 Rules every implementation follows

- **R3.1** An implementation passes a suite when every case gives the expected error code, or
  every expected field within the suite's tolerance (absolute 1e-6), with lists in the same order.
  Values are compared unrounded. Rounding for display happens at the edge and is not specified by
  the vectors.
- **R3.2** Where rounding changes a result (targets, solver quantities, packages to buy), it is
  half up: `floor(x / step + 0.5) * step`. Python's `round()` and Kotlin's `round()` send ties to
  the even neighbour and Kotlin's `roundToInt()` sends them up, so no language's default is used.
  Packages to buy round up (ceiling).
- **R3.3** CI runs every implementation against every suite it implements, and runs
  `generate.py --check`. An implementation that leaves a suite out lists it by name, and its tests
  fail when a suite is neither implemented nor listed (2026-12-24: the Kotlin module leaves out
  what needs the server's data). A rule
  change is a change to `reference.py`, regenerated vectors and the implementations, in one commit.
- **R3.4** Every default a computation takes is reported as a code with the entry it applies to,
  never silently: `density_defaulted` (no density, 1 g/ml) and `yield_defaulted` (a state differs
  from as sold and the product has no `yield_ratio`, taken as 1). The `DayState.assumptions` of
  section 2.1 carries these codes.

### 3.3 Rules the vectors pin down

These were implicit in the architecture and the contracts; writing the vectors forced a choice.

- **R3.5** A quantity converts in this order: household measure to millilitres, package to the
  product's unit, then between grams, millilitres and pieces through grams. States convert only
  between as sold and the basis state, through `yield_ratio`; any other pair is
  `unit_not_convertible`. Stock leaves in the product's unit and as sold.
- **R3.6** A free item is measured in grams, millilitres or a household measure. Pieces or
  packages need a product, so a free item in either is `invalid_argument`; the model estimates the
  grams instead.
- **R3.7** An empty day totals 0 with coverage `null`. A day with entries where none knows a
  nutrient totals `null` for it, with coverage 0, and its remaining is `null` too (I4).
- **R3.8** Expenditure uses the 28 complete diet days before the day it is computed on. Days
  without intake are left out of the mean and counted (`intake_days`); flagged days are listed,
  not dropped. If any day of the window lacks a trend value, the prior is used instead.
- **R3.9** Target kcal round to 50, as the user's targets do today (2,050, 2,400 and 2,500 in the
  diet chat); protein and the fat floor round to the gram. The floor of 1,500 kcal applies per day
  type after rounding, and can lift the weekly average above the computed one.
- **R3.10** The cadence cap compares weekly averages, each weighted by the weekly pattern its set
  was spread with. A rate or protein value outside its bounds is clamped and reported in
  `adjustments`; a protein ceiling below the protein target is `out_of_range`.
- **R3.11** The weekly pattern (days of each type in a usual week) is configured, and every target
  set records the pattern it was spread with. When the routine changes, the new pattern re-spreads
  the weekly average of the set in force: the energy balance did not change, so the cadence does
  not apply and protein stays. A respread with an unchanged pattern is `invalid_argument`.
- **R3.12** A week that turns out different from the pattern changes nothing in the set. Each day
  takes its own type's target (R1.14), so a week with an extra rest day has a lower weekly total,
  computed from its days and never stored (I1).

### 3.4 Coverage of the first set

| Suite | Cases | Errors | What it covers |
|---|---|---|---|
| `unit_conversion` | 19 | 6 | Grams, pieces, packages, household measures, density and its default, both state directions, yield default, and each refusal |
| `day_total` | 17 | 3 | The seven scenario days of section 1, the empty day, unknown and partial coverage, a label field with its own coverage, a free drink in millilitres, over target, and the three free-item refusals |
| `weight_trend` | 5 | 0 | Start, step, gap, leading gap, two noisy weeks |
| `measured_pieces` | 9 | 5 | Pieces with their weight, half a piece, a piece basis, the lower ratio, a slipped digit, a piece too heavy, a product in grams, a quantity in pieces, zero pieces (added 2026-12-03, R2.18) |
| `weight_average` | 5 | 1 | Gaps, two weeks with a rate, too few weigh-ins for a rate, an empty window, a window out of bounds (added 2026-12-03, R2.20) |
| `expenditure` | 7 | 1 | Flat weight, steady loss, missing intake, flagged days, the prior, a trend starting inside the window, no weight |
| `targets` | 11 | 3 | First set, rate clamp, change within and over the cap, not due, kcal floor, protein clamp, a respread after a routine change, and the three refusals |
| `solver` | 8 | 0 | S1 step 2 both ways, energy scaling a meal by one factor, a bound taking over, and the four `no_solution` reasons (added 2026-11-20, slice 3) |
| `stock` | 16 | 2 | S5's purchase with a stated total and one off by a piece, a prepared purchase, a purchase with no state taken as sold (R3.16), the movement bound, S2's recount at +1 piece and one at +2, a recount to zero (added 2026-11-21), recounts in grams within and over 10%, S1's and S2's stock-outs, all of nothing, stock below zero, and two shopping lists (added 2026-11-20, slice 4) |

Not yet covered, and added with the work that needs them: the day boundary at the cutoff (I11).

- **R3.13** *(2026-11-20, slice 3)* The solver changes the plan least: it minimises
  Σ e_j·((q_j − q0_j)/q0_j)², with e_j the item's planned energy (equal weights if any is unknown
  or not positive). With energy as the only goal, every solved item moves by the same factor, so
  the meal is scaled; with as many items as goals, the solution is exact. An item outside its
  range is fixed at the bound it crossed and the rest are solved again. `no_solution` gives one
  reason: `fewer_items_than_goals`, `unknown_value`, `dependent_goals`, `bound_in_the_way` (a
  bound the user gave) or `no_non_negative_solution`.
- **R3.14** *(2026-11-20, slice 4)* One stock movement is at most 50 kg: the 5 kg bound of §2.1 is
  for one item eaten, and a purchase can be a 10 kg sack. Taking out "all" of a stock at or below
  zero is `invalid_argument`.
- **R3.15** *(2026-11-20, slice 4)* A stated total is compared with the stock after the purchase.
  Stated in pieces, it is reported when it is more than half a piece off, so one egg of
  difference surfaces (the recount's 1-piece threshold would hide it); otherwise past 10% of the
  stated amount. The shopping list leaves out products with enough stock (R1.3), and counts
  negative stock as none.
- **R3.16** *(2026-11-20, slice 5)* A purchase or stock-out quantity without a state is as sold:
  it is what the package says. R1.16's default, the basis state, is for what is eaten. Found by
  S4: 1 kg of frozen shrimp, read as thawed, had become 1,176.5 g of stock.

### 3.5 Findings for the architecture

1. **The sign of the expenditure rule was wrong** (applied 2026-11-20, architecture §5 rule 2).
   It read "plus the slope times the energy density"; a loss is a negative slope, so it is minus,
   as `docs/01-research.md` task 8 has it. The `steady_loss` case would have caught it.
2. **The prior needs a profile the schema does not hold**: sex, birth date, height and an
   activity factor. They go in configuration, like the time zone and the cutoff, not in a table.
   With the history imported the prior is rarely used, but a new deployment starts on it.
3. **The weekly pattern of day types** (how many rest, strength and cardio days) spreads the
   weekly target and weights the cadence cap (applied 2026-11-20, architecture §3 and §5). It is
   configured, `target_set` records it, and a routine change re-spreads the targets (R3.11).
   Respreading belongs to `propose_targets` and `accept_targets`, so it ships with them, after
   increment 1; until then the imported set stays in force.
4. **Meat is weighed raw** (the user, 2026-11-20). The synthetic rib eye changed from cooked to
   raw with the same values, so S4's numbers stand; `yield_defaulted` stays for the rare product
   whose basis state differs from how it is sold without a known yield, such as one bought
   prepared.

---

## 4. Import and cutover

Increment 1 replaces the diet half of the current workflow: the **Despensa** spreadsheet and the
**Dieta** and **Composición Corporal** tabs of **Registro**. The training tabs stay where they
are, written by the training agent, until increment 2 imports them. Counts below were measured on
the sheets on 2026-11-20; task 6 of `docs/01-research.md` has the full defect catalogue.

### 4.1 What comes in, and what does not

| Source | Becomes | Not imported |
|---|---|---|
| Productos (75 rows, 1 blank) | `product`, after the review of §4.4 | — |
| Dieta (99 days, no gaps) | per day: `day` with `actual_type`, and a `legacy_daily_summary` (kcal, protein); the target columns become effective-dated `target_set` rows | Semana, Fase, the difference columns (derived), Notas |
| Composición Corporal (100 days, 1 without a measurement) | `body_measurement` | the 7-day averages (the trend is recomputed), Notas |
| Inventario | nothing: a recount gives the opening balance (§4.3) | every row (D10) |
| Plan semanal | nothing: the menus are re-entered as templates at cutover (§4.3) | every row (D8) |
| Lista de compras, Referencias | nothing | D5: targets come from the Dieta columns, not Referencias |
| Fuerza, Sesiones de Fuerza, Cardio, Escalada, Flexibilidad | nothing in increment 1 | imported with increment 2 (D1–D3, D17) |

Notes columns are not imported. They mix product facts, context and clinical remarks, and sorting them would take a model or a hand pass per row. The sheets stay
in Drive, read-only, as the record of everything not imported.

### 4.2 How the import runs

- **R4.1** The import is a command in the backend image. Its input is the two spreadsheets
  exported as `.xlsx` by the user, plus an **overrides file** with the user's decisions (§4.4).
  Both live in the private data repository. It does not call the Sheets API: the server's Google
  sign-in asks only for `openid email` (ADR 0005), and an export is a fixed, re-readable input.
- **R4.2** It runs as a dry run by default: it writes the review report and nothing else. With
  `--apply` it writes everything in one transaction, and it refuses a database that holds any
  row not written by the import. After go-live it is never run again. In practice (decided
  2026-11-20, slice 6b) it refuses any domain row, an earlier import's included, so it runs
  once; every table of the schema is domain except the OAuth tokens, and Alembic's and
  Litestream's tables are outside the schema.
- **R4.3** It is deterministic and has no model in its path (rule 1): the same exports and
  overrides give a byte-identical report and the same rows. Free text such as "~61 g c/u" or
  "1 kg (~33 pzas)" is parsed by fixed patterns, and whatever does not match one is a decision for
  the user, never a guess.
- **R4.4** The review report lists every source row with its tab and row number, its action
  (`imported`, `transformed`, `dropped`, `needs_decision`), the defect codes that applied, and
  each changed field as before and after; then counts per defect. `--apply` is refused while any
  row is `needs_decision`.
- **R4.5** The sane bounds (R2.3) apply to imported rows; a row outside them is `needs_decision`.
- **R4.6** The import is tested in CI against a synthetic pair of workbooks, generated by a
  script in the repository, with at least one row for each defect class of §4.5. The expected
  report is committed beside it, like the test vectors.

### 4.3 Cutover procedure

The cutover is a day boundary: the old flow logs up to the end of day D−1, the backend from the
start of day D. There is no parallel run, because logging twice is exactly the work the system
removes.

1. **Before (any days ahead):** export, dry run, settle every `needs_decision` in the overrides
   file, repeat until the report is clean. This is the review of §4.4, the longest step.
2. **Night of D−1, after the last meal:** the diet chat closes D−1 in the sheets as usual. The
   user recounts the pantry (R4.7).
3. **Before breakfast on D:** fresh export, dry run (it must still be clean), `--apply` against
   the deployed database, then a backup and a restore check (ADR 0003).
4. **First conversation on D:** D is planned with `save_plan`. *(Amended 2026-11-23, decided by
   the user: no plan templates, since one menu per day type would repeat the same food too often;
   each day is planned in the chat from the pantry. The plans the sheet already holds for D and
   D+1 are entered as they are.)*
5. **From D on:** the Despensa sheet and the two Registro tabs are made read-only, and the diet
   chat's instructions are retired. The training agent keeps its own tabs; when it needs the
   user's weight, which is occasional, the user gives it (decided 2026-11-20), so increment 1
   needs no body-measurement read beyond `get_day`.

- **R4.7** The recount is a pre-filled list that the dry run writes: every product with its unit
  (and pieces where it has a piece weight), with the sheet's Inventario detail beside it only as
  a reminder of what may be there, never as a value (D10). The user fills in the counted column
  at the pantry, in one pass and without the chat, and `--apply` writes each count as an
  `opening_balance` movement dated at the cutover. A blank count is zero, except for a product
  the sheet shows with stock, whose blank is `needs_decision`, so nothing is forgotten silently.
  Built in slice 6b (2026-11-20): the list is a CSV that a later dry run refreshes while keeping
  the counts; a count is in g, ml, piece or package; the movement is dated D at the day cutoff;
  a zero count writes no movement, because stock without movements is already zero (I7).
- **R4.8** Rollback stays possible for the first days: the sheets are untouched until step 5,
  and `get_day` gives each backend day's totals to copy back if the diet chat has to resume.

### 4.4 What the user reviews

Everything here is a value the system cannot know or must not guess. Each decision is a line in
the overrides file, keyed by the sheet's product name or date.

| Decision | Rows | Defect |
|---|---|---|
| **Products as a whole**: the review report is the confirmation of I6. Products the user signs off are imported `confirmed`; the rest stay `proposed` | 75 | I6 |
| Source class: label, generic, third-party database, estimated, plus detail ("Etiqueta (fatsecret)" is a third-party database; "Estimado (pesado)" is estimated) | 75, 16 with a qualifier in parentheses | D13 |
| Category: Base → staple, Ocasional → occasional, Único → one-off, Opción → candidate | 75 | — |
| Brand spellings, one name per brand | a few | D15 |
| Conversions parsed from Presentación, Rendimiento and Notas: package size, piece weight, density, yield, and the basis state ("los valores los aplico por 100 g descongelado") | about 15, counted by reading | D11, D14 |
| **Piece weight for every product logged in pieces** (R4.9) | 6, 2 with no weight anywhere | D19 |
| Products valued prepared but stocked dry: the yield from dry to prepared | 3 | D11 |
| Body measurement conditions: which wording is the usual one, which is an exception; clinical remarks are dropped (rule 4) | 100 | D15 |
| The second measurement of 2026-11-13, kept only in a note | 1 | D18 |
| The protein ceiling agreed in the chat and not in any sheet; the import bounds it per day type (R5.23), so rest days start lower | 1 | D5 |

- **R4.9** A product logged in pieces must have `piece_weight_g`: without it the piece has no mass,
  so coverage cannot count it (architecture §3). `propose_product` refuses a piece product without
  it (`invalid_argument`), and the import makes it a decision.
- **R4.10** Imported fat and the label fields of R4.12 are unknown (`NULL`) for every product,
  because the sheets never tracked them, and carbohydrates are blank on 47 of 75 products (D12,
  counted by reading). They are filled in progressively, as each product's label is at hand,
  through a `propose_product` correction with a third reason, `missing_value`: a value that was
  always true but never recorded, so history resolves to it as with `transcription_error`.
  Coverage reports how much of each day's value is known, and the fat floor of the targets is
  reported only on days whose fat coverage reaches 90%.
- **R4.12** A product stores the full Mexican nutrition label (NOM-051): energy, protein, total
  fat, saturated fat, trans fat, available carbohydrates, sugars, added sugars, fiber and sodium.
  Only energy, protein and fat have targets; the others are totalled with coverage, as
  information. The model transcribes the label **as printed**, on the basis it prints (100 g,
  100 ml or one portion with its size), and code converts; a model never rescales a label, which
  is what "Etiqueta (por rebanada)" in the sheet records it doing today (rule 1). A free item
  estimates only the first four, because a photo cannot tell sugars or sodium. The list of fields
  was written from memory of the 2020 revision and is checked against a real label in Phase 4.
  *(2026-11-28, decided by the user: the catalog stores a label per 100 g, or per 100 ml for a
  liquid, as NOM-051 prints it; the server rescales a portion basis on proposal and keeps the
  printed one. A generic product counted by the piece, such as the egg, stays per piece. The
  diet chat had rescaled two imported labels itself, with code execution, on 11-27.)*

### 4.5 Handling per defect class

The classes that touch the diet half. D1–D3 and D17 are training data and wait for increment 2.

| # | Defect | Handling in the import |
|---|---|---|
| D4 | A real zero indistinguishable from missing | The 0 kcal day imports as a summary of 0 with the day flagged `atypical`; its context is not imported (rule 4, R2.16). The day without a weigh-in has no measurement row |
| D5 | Reference targets stale | Targets come from the Meta columns of Dieta: a new `target_set` (method `imported`) wherever any day type's target changes. Today that gives three sets, from 2026-08-13, 2026-09-10 and 2026-11-06. A type the sheet never used in a range has no value in that set; `strength_cardio` appears once, on 2026-11-17 |
| D6 | Week and phase numbering | Not imported |
| D7 | Planned and actual type in one field | The Dieta type is the `actual_type`; `planned_type` is null for imported days |
| D8 | Plan sheet layout | Not imported |
| D9 | Daily totals not auditable | `legacy_daily_summary` with provenance `legacy_llm_total`; the estimator uses them as intake, and no accuracy claim includes them |
| D10 | Inventory contradicts itself | Not imported; recount (R4.7) |
| D11 | Mixed nutrient basis | Basis state and yield from the overrides; three products. A label valued prepared with a liquid the user replaces (D'Gari, skim milk) becomes the package alone: the importer subtracts the liquid, at reference-database values, from the label's batch (`prepared_with`, 2026-11-20) |
| D12 | Missing macros | Blank carbohydrates are `NULL`, a typed 0 stays 0; fat is `NULL` everywhere (R4.10) |
| D13 | Source as free text | Enum plus detail, from the overrides |
| D14 | Conversions in notes | Parsed by fixed patterns, confirmed in the overrides; unparsed is a decision |
| D15 | Naming drift | Normalization table in the overrides; no fuzzy matching |
| D16 | Blank row | Dropped, listed in the report |
| D18 | Several measurements in a day | Each becomes a row; the one the user marks counts |
| D19 | Piece products without a structured piece weight (new, 2026-11-20) | A decision per product (R4.9) |

- **R4.11** Imported measurements and summaries carry their day explicitly. The sheets have dates
  without times, and a time invented for them could fall before the 04:00 cutoff and move the row
  to the previous day (I11). `body_measurement` therefore stores its diet day, as `intake_entry`
  does, and `measured_at` is null for imported rows.

### 4.6 Findings for the architecture

1. **`body_measurement` gains `day`**, and `measured_at` becomes nullable for imported rows
   (R4.11).
2. **`product` requires `piece_weight_g` when its unit is `piece`** (R4.9).
3. **`target_set.protein_g_max` and per-type values are nullable for imported sets**, which predate
   the ceiling and may lack a day type.
4. **Product corrections gain the reason `missing_value`** (R4.10), alongside
   `transcription_error` and `label_changed` (R2.13).
5. **`product` gains six label columns** (R4.12; applied 2026-11-20, architecture §3). The
   reference and the vectors total them like the core four.

---

## 5. Non-functional requirements

### 5.1 Authorization

ADR 0005 decides the design; this section turns it and the carry-overs of spikes 4 and 4a
(`docs/01-research.md`) into checks. The spike's scripted client (`spikes/mcp_cimd/test_flow.py`,
28 checks) grows into the regression suite, and CI runs it against every build.

- **R5.1** An unauthenticated request to `/mcp` gets a 401 with `WWW-Authenticate: Bearer
  resource_metadata="…"`. The protected resource's `resource` equals the connector URL exactly,
  and the authorization server metadata's `issuer`, the `iss` of every authorization response and
  the first entry of `authorization_servers` are the same string, byte for byte (RFC 9207; spike
  4a failed on a trailing slash).
- **R5.2** Client registration is CIMD only, with no `registration_endpoint`. A client ID that is
  not on the allowlist is refused, and the refusal is logged as a `client_rejected` event with
  the client ID, so a new Claude surface shows up in the logs. The allowlist is the two clients
  of spike 4a.
- **R5.3** Client documents are pinned in the repository and never fetched by the server (ADR
  0005, amendment of 2026-11-20: `claude.ai` challenges requests from Fly). Every pinned document
  is validated at startup, and an invalid one stops the server. Every `redirect_uri` must match
  the document; a loopback redirect matches on any port.
- **R5.4** `/authorize` and `/token` refuse a `resource` other than the connector URL (the SDK
  only checks it at `/mcp`; spike 4a), and `/mcp` rejects tokens issued for another audience.
- **R5.5** Access tokens live 1 hour. Refresh tokens rotate; presenting a used one returns
  `invalid_grant` and revokes every token descended from the same login, since a reuse means a
  copy exists (RFC 9700, §4.14.2). A refresh token expires after **30 days without use** (decided 2026-11-20); daily use keeps the
  session alive, and a token left on a forgotten device dies within a month.
- **R5.6** The server stores a hash of each access and refresh token, never the token, so a copy
  of the database or its replica grants nothing. Tokens survive a restart (spike 4: no new login
  after a restart).
- **R5.7** Sign-in is Google OpenID Connect with PKCE, `state` and `nonce`, scopes `openid email`.
  The ID token's issuer, audience, expiry and nonce are checked; the account must be the configured
  email with `email_verified` true. Any other account gets a refusal that does not reveal which
  account is allowed.
- **R5.8** The consent page shows the redirect's host and warns when it is a loopback address.
- **R5.9** A command revokes every token at once, for a lost phone or a suspected leak; the next
  use of any client then needs a Google sign-in.

### 5.2 Latency and size

Claude's limits are 10 s for discovery and token endpoints, 30 s for a refresh, 240 s per tool
call and about 150,000 characters per tool result (`docs/01-research.md`, task 4). The user waits
mostly on the model, so the budgets keep the server negligible next to it.

- **R5.10** Server time per tool call, from request to response: **p95 under 300 ms**, none over
  2 s, measured from the request log (R5.18) over the real-use period of task 7. The OAuth
  endpoints: p95 under 1 s (spike 4a measured 104–410 ms for a document fetch, which the server
  no longer does).
- **R5.11** No tool result exceeds 25,000 characters. `search_products` returns at most 50
  matches; a `get_day` of the busiest real day stays well under the limit, which the agent
  evaluation (task 6) checks with real days.
- **R5.12** A deploy or a restart leaves the service unavailable for under 30 s (ADR 0004), and
  the client reconnects without a new login.

### 5.3 Backup and restore

- **R5.13** **Recovery point:** while Litestream is healthy, at most 1 minute of writes is lost if
  the volume is lost. In the fallback of ADR 0003 (a scheduled copy), at most 24 hours. The
  replica keeps 30 days of point-in-time history.
- **R5.14** **Recovery time:** a restore onto a new machine or a new host, with DNS repointed, takes
  under 2 hours by following a written runbook in the repository, and is rehearsed once before
  cutover (task 4, step 3).
- **R5.15** **Two restore tests.** CI restores a replica of a synthetic database written by the
  scenario tests, and fails on any mismatch (ADR 0003); CI never holds production credentials. A
  weekly job on the host restores the production replica into a temporary file, runs
  `PRAGMA integrity_check` and compares row counts with the live database, and reports only
  counts and pass or fail.
- **R5.16** Failure is noticed without the user looking: the weekly job and a daily replication
  check ping an external dead-man's switch, which emails the user when a ping is missing or
  reports failure. The switch receives only pass or fail, never data.

**Encryption of the replica** (decided 2026-11-20). Litestream removed client-side encryption in
0.5.0 and has no date for its return; its migration guide offers staying on 0.3.x, provider-side
encryption, or SQLCipher. The replica relies on R2's encryption at rest, as the volume relies on
Fly's: both providers can read the data, and ADR 0003 stands.

- **R5.17** The R2 token can read and write only the replica's bucket, and it exists only as a
  secret on the host: not in CI, not in the repository, not on the user's machines. When
  Litestream ships encryption in its LTX format (issue #458), turning it on is a planned change.

### 5.4 Logs without health data

- **R5.18** Each request writes one structured log line: time, route, status, duration, client ID,
  tool name, outcome or error code, and the counts that matter for latency. Never arguments or
  results, product or item names, quantities, nutrients, weights, notes, tokens, authorization
  codes or the email.
- **R5.19** An exception logs its type, the code location and the error code, never local values
  or request bodies.
- **R5.20** CI runs the scenarios with log capture and fails if any log line contains a value from
  the synthetic catalog or the scenarios: names, free-item labels, notes, the configured email.
- **R5.21** Logs go to the host's log stream only; increment 1 ships them nowhere else. The
  processors that hold health data are the host (the volume) and Cloudflare R2 (the replica);
  Google receives only the sign-in, the dead-man's switch only pass or fail.
  *(Amended 2026-12-11, after D12: the host's stream keeps only its last lines, so a real-use
  period could not be measured afterwards. The request log is also kept on the volume, one file
  a day for 35 days (`REQUEST_LOG_PATH`), which stays within the host as a processor; a tool's
  refusal adds a line with its tool and error code, never its message, which can quote the
  arguments; and `python -m health_planner request-stats` reports, per tool, the calls, p95 and
  maximum time and the refusals by code, the measures of R5.10 and of §7.4.)*

### 5.5 Cost

| Item | USD/month | Risk of rising |
|---|---|---|
| Fly.io machine (512 MB) and 1 GB volume | 3.84 | Fly raised RAM prices on 2026-10-01; the exit plan is Render (~7.25) |
| Domain (`xmglord.com`, yearly, spread) | ~0.90 | Renewal at registry cost |
| Cloudflare R2 | 0 | Free tier of 10 GB-month; 30 days of history of a database of a few MB |
| Weekly restore job | < 0.01 | Minutes of a small machine per week |
| Google sign-in, dead-man's switch | 0 | Free tiers |
| **Total** | **~4.75** | Goal under 10 |

- **R5.22** The monthly bill is checked against this table at each phase gate; crossing the goal of
  10 USD/month needs an explicit reason recorded in `docs/`, as `CLAUDE.md` requires.

### 5.6 Upper bound for the protein ceiling

R2.6 left the sane upper bound of the user's protein ceiling to this task (rule 4). Sources, read
2026-11-20:

| Source | What it says |
|---|---|
| Institute of Medicine, DRI, 2005 | No Tolerable Upper Intake Level for protein, for insufficient data. Acceptable range for adults: **10–35% of energy** |
| EFSA, 2012 | Adult reference intake 0.83 g/kg/day; the press release sets no upper level. The full opinion was not readable (publisher refused the fetch) |
| WHO/FAO/UNU, 2007 | A historical safe upper limit of about 1.5 g/kg/day, "somewhat arbitrarily" set at twice the safe allowance, as described by Millward (2012); the report itself was not read |
| Academy of Nutrition and Dietetics, Dietitians of Canada and ACSM, 2016 | 1.2–2.0 g/kg/day for athletes; in energy restriction, "as high as 2.0 g/kg/day or higher" may help keep fat-free mass. No upper limit stated |
| Bilsborough & Mann, 2006, review | Excessive protein is "> 35% of total energy intake". A suggested maximum, "based on bodily needs, weight control evidence, and avoiding protein toxicity", is about 25% of energy, **2 to 2.5 g/kg/day**; the theoretical maximum safe intake for 80 kg is 285–365 g/day |
| ISSN position stand (Jäger et al., 2017) | 1.4–2.0 g/kg/day suffices for most; 2.3–3.1 g/kg of lean mass may help retain it in a deficit |
| Antonio et al., 2016 | Fourteen trained men at ~3.3 g/kg/day for a year: no harmful effects on blood lipids, liver or kidney markers; small, single-lab |

The user's ceiling sat inside the per-kilogram bound, but above 35% of energy on the lowest-energy
day type.

The official bodies set no upper limit for protein: the only official number on the high side is
the 35% of energy of the acceptable range. The bound therefore combines that number with the
review's per-kilogram maximum (decided with the user on 2026-11-20, after reading the sources
above). These are population guidelines; they do not replace the user's physician (rule 4).

- **R5.23** A day type's protein ceiling is the smallest of the user's chosen ceiling, 2.5 g/kg of
  trend weight and 35% of that type's energy target (at 4 kcal/g), rounded down to the gram. A
  protein target above it is lowered to it. Both are reported in `adjustments`
  (`protein_max_bounded`, `protein_bounded`), apply to imported sets too, and are covered by the
  `targets` vectors. On a lower energy target the bound also lowers the protein target.

Sources: [Bilsborough & Mann, 2006](https://pubmed.ncbi.nlm.nih.gov/16779921/),
[Jäger et al., 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5477153),
[Antonio et al., 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5078648/),
[National Academies, AMDR letter report, 2024](https://www.nationalacademies.org/read/27957/chapter/5),
[EFSA press release, 2012](https://www.efsa.europa.eu/en/press/news/120209),
[WHO/FAO/UNU, 2007](https://iris.who.int/handle/10665/43411),
[AND/DC/ACSM position, 2016](https://pubmed.ncbi.nlm.nih.gov/26917108/),
[Litestream migration guide](https://litestream.io/docs/migration/).

### 5.7 Decisions of the review (2026-11-20)

1. **Protein ceiling:** 2.5 g/kg and 35% of energy, both (R5.23), chosen after reading the
   official and professional sources of §5.6.
2. **Replica encryption:** R2's encryption at rest, with a bucket-only token held only by the host
   (R5.17); client-side encryption returns when Litestream ships it.
3. **Session length:** a refresh token dies after 30 days without use (R5.5).

---

## 6. Agent evaluation

The tools are only as good as the model's use of them. This section defines how increment 1
measures that, and how the measurement decides whether tools merge or split (architecture §4).

### 6.1 What the evaluation set is

Measured on the diet chat (2026-09-13 to 2026-11-17): 767 messages from the user, 74 of them
with a photo. A keyword pass assigns an intent to 383 of them; 82 carry two intents or more, and
384 match none (acknowledgements, questions, conversation). The export keeps only photo file
names, not the images.

- **R6.1** The set is about **120 turns from 12 real days**: the five days of the scenarios in
  section 1 and seven more, chosen so every action of the section 1 frequency table has at least
  five turns. About a fifth are turns that should write nothing, because a model that writes on
  "ok, thanks" is as wrong as one that misses a meal. *(2026-11-21, decided by the user: 12 whole
  days, 168 turns, to spend the API credits on coverage; the counts per action are in the phase
  plan, slice 7.)*
- **R6.2** A turn is the user's real message, the database as it stood before it and the day's
  earlier turns. Earlier turns are replayed as **labelled**, not as the model ran them (teacher
  forcing): each turn is scored on its own, and one mistake does not cascade through the day.
  *(2026-11-21, slice 7a)* "The database as it stood" is the import cut at the labelled day: the
  catalog without the products first seen that day, the target sets in effect, and the days,
  legacy summaries and weigh-ins before it, so the day starts empty and open. Stock is seeded
  as the chat stated it, and any other product of the setup's plans opens with exactly what
  those plans need (amended after the pilot, which showed the model chasing purchases for
  products at zero); the day's plan and other setup are labelled writes applied before the
  first turn. *(2026-11-21, labelling 2026-10-31, decided by the user)* A product on hand that
  day that the sheets have lost since (the old agent deleted rows of products used up) is
  seeded from the label, with the values the chat gives, through the catalog's own checks.
- **R6.3** A photo turn replaces the photo with the original agent's description of it, marked as
  substituted, unless the user still has the photo. Tool choice and provenance are scored;
  the estimate itself is not, because no weight exists to score it against.
- **R6.4** The set, its labels and the seeded database are the user's data: they live in the
  private data repository, and the database is the import of the real catalog, cut at each
  labelled day as R6.2 says. The
  repository holds the runner, the label format and aggregate results only.

### 6.2 Labels

- **R6.5** Each turn's label lists the write calls the turn requires, with the arguments that must
  match: tool, product, quantity and unit as the user stated them, day, meal, provenance class,
  and the reason of a stock-out or a correction. An estimated quantity matches on provenance and
  the presence of a confidence, not on its value. Read calls (`get_day`, `search_products`,
  `get_inventory`) are allowed anywhere and never required, except where the turn is a question
  only a read can answer.
- **R6.6** Labels are drafted from the chat, where the original agent's actions and the user's
  corrections show what was meant, and reviewed by the user day by day, as the scenarios were
  (decided 2026-11-20). No label carries a number that is not in the user's message, the
  catalog, or a tool result the model can read in that turn, such as the plan's 46 g scoop
  (widened 2026-11-21 by the user, on the pilot's labels).
- **R6.6a** *(2026-11-21)* A turn may list **alternatives**: other sets of writes that are just as
  sound, such as logging an unplanned item directly or adding it to the plan and confirming it.
  The turn matches when the model's writes match its writes or any alternative (R6.7 applies per
  set); the next turns are seeded with the first reading. Each alternative is checked against
  the server like the main writes.
- **R6.6b** *(2026-11-21, labelling 2026-11-10)* A turn may list writes to replay **after** it
  that no model is asked for: the user's answer the chat lacks. The old agent added new products
  to the sheet without asking, so the user never confirmed them; without that confirmation
  (R1.8) every later turn that buys, plans or logs them would be refused. The proposal is scored
  in its turn; the confirmation, and what the user's yes would have led to, is not.
- **R6.6c** *(2026-11-21, labelling 2026-11-13, decided by the user)* A turn may be **offline**:
  the connector was down, as on 2026-11-13 from about 07:30 to 10:40. The model sees the same
  tools, and every call it makes fails as the outage did (`503`), so nothing is written. Such a
  turn labels no writes; what it reported is written in the first turn back online, with the
  times it happened (a weigh-in's `measured_at`, matched within five minutes), which is S3
  step 2's late logging. A weigh-in chosen to count is compared by its weight, since its id
  depends on the order the model writes in.

### 6.3 Metrics and pass thresholds

| # | Metric | Pass |
|---|---|---|
| R6.7 | **Tool choice**: turns whose required write tools match exactly, as a set | ≥ 95% overall, ≥ 90% in every action with five turns or more |
| R6.8 | **Arguments**: required arguments that match, over all required write calls | ≥ 95% |
| R6.9 | **Duplicate writes**: the same intake, purchase or measurement written twice with different idempotency keys | 0 |
| R6.10 | **Arithmetic in the reply**: a nutrient, energy or stock figure in the model's text that appears in no tool result of the turn and in no user message, within display rounding | 0 |
| R6.11 | **Writes on no-write turns** | ≤ 2% |

R6.9 matters because idempotency (I9) only protects a retried call: a model that logs a meal twice
with two keys double-counts it. R6.10 is rule 1 checked on the model's words: a figure the model
needed and computed means a tool result is missing it, which is a finding about the tool, not
about the prompt.

- **R6.12** An **acceptance run** is three passes over the set, because the model is not
  deterministic; the thresholds apply to the worst of the three, and the report gives all three.
  An **iteration pass**, after a change to a tool's description or schema, is one pass and
  decides nothing on its own.
- **R6.13** Acceptance runs use **Opus 5.5**, the model the user runs the diet chat on (Sonnet 5.5
  before); iteration passes may use Sonnet 5.5, which measures how clear the tools are at half the
  cost. The report names the model, its effort level and the runner's version.

### 6.4 How the result decides merges and splits

- **R6.14** A confusion between two tools, counted when a turn needing one calls the other, that
  happens in three turns or more, or in 10% of either tool's turns, first changes the tools'
  descriptions. If it persists in the next run, the two tools merge or one is renamed.
- **R6.15** A tool whose argument errors concentrate in one of its modes (for example
  `propose_plan` with and without `solve`) splits along that mode.
- **R6.16** A tool that the set never requires and the model never calls is kept until the
  real-use period of task 7 confirms it is unused.

### 6.5 Runner, real use and cost

- **R6.17** The runner drives the model against a local server seeded from the import dry run,
  with the server's published tool schemas and descriptions, as the connector exposes them, and a
  system prompt of its own. It has two backends behind one interface: the **Anthropic API**, and
  **Claude Code headless** (`claude -p` with `--system-prompt`, no built-in tools,
  `--strict-mcp-config` and `stream-json` output) on the user's own subscription, which
  Anthropic's terms allow for the unmodified Claude Code binary, unlike reusing the subscription
  token in other software. Neither reproduces claude.ai's own system prompt. Both replay the day's
  earlier turns the same way: the labelled writes are applied to the server, and the earlier
  messages are given as text, so results are comparable across backends. It records every call
  and the reply, scores them, and writes a report of aggregate figures and the failing turns; the
  report with turn text stays in the private repository.
- **R6.17a** *(2026-11-21, after the first full pass, decided by the user)* The earlier messages
  include the old agent's replies, which say things were saved that the seeded database does not
  hold, since only the labelled writes are replayed. The first pass spent about nine turns
  correcting them instead of acting. The runner's system prompt says those replies came from a
  previous assistant that kept its records elsewhere, that the tools hold what is recorded, and
  to act on the current message. In real use the history is the model's own, so the note
  removes an artifact of the set, not a fault of the model.
- **R6.18** During the real-use period of task 7, the request log (R5.18) gives the same signal
  without any health data: error codes per tool, `low_confidence` refusals, and corrections made
  within ten minutes of the write they correct, as a proxy for a wrong call.
- **R6.19** Estimated cost per pass, before measuring: 120 turns at about 40,000 input and 1,500
  output tokens each (tool loops included) is 4.8 M input and 0.18 M output tokens. With about 85%
  of the input read from the prompt cache, that is **about $7 on Opus 5.5 and $4 on Sonnet 5.5**,
  at list prices of 2026-11-20; thinking counts as output and may double it. While increment 1 is
  built, about four iteration passes a month and one acceptance run make **$16–50 a month** on the
  API, depending on the model mix; after acceptance, $0–7. This is a development cost, outside the
  operating goal of `CLAUDE.md`.
- **R6.20** **A pilot of ten turns opens the Phase 4 evaluation work**, on both backends. It
  measures tokens and dollars per turn on the API, and the share of the subscription's 5-hour and
  weekly limits per turn through Claude Code, scaled to the plan in use (Max is 5× Pro by
  Anthropic's pricing page). It also checks that a headless session loads no hooks, `CLAUDE.md`,
  memory or other MCP servers. The user chooses the plan and the backend from those figures; the
  Max plan's $100 of monthly API credits (official pricing page, 2026-11-20) would cover the API
  estimate above.

### 6.6 Decisions of the review (2026-11-20)

1. **Model:** acceptance on Opus 5.5, iterations allowed on Sonnet 5.5 (R6.13).
2. **Labels:** drafted from the chat, reviewed by the user day by day (R6.6).
3. **Runner:** both backends, chosen after the Phase 4 pilot (R6.17, R6.20), because the
   subscription plan may change before then and the decision rests on the pilot's figures per
   plan.

---

## 7. Definition of done for increment 1

Increment 1 is done when every item below holds, each checked the way it says. Rigor
(`CLAUDE.md`) arrives with this increment, not before it: Docker, CI, pre-commit and documentation
are part of the definition, exercised by the real code.

### 7.1 The product

- **D1** The seventeen tools of section 2 exist with their typed schemas (R2.1), and the scenarios
  S1–S5 of section 1 pass as end-to-end tests: an MCP client calls the server as the connector
  would, and every figure matches the `day_total` vectors.
- **D2** The Python implementation passes every suite of `test_vectors/` (R3.1; `plan_cut` and
  `body_progress`, added 2026-12-24, are computed on the phone only), and
  `generate.py --check` is green.
- **D3** The import of section 4 runs against the synthetic workbooks in CI (R4.6) with the
  committed report, and against the real exports with a clean report.

### 7.2 Running it

- **D4** The service runs on Fly.io behind its subdomain of `xmglord.com` (ADR 0004), chosen at
  this deploy and fixed from then on. Claude web, the mobile app and Claude Code are connected
  through CIMD (ADR 0005). The smoke test of ADR 0004 passes: connect, call a tool, wait more than
  an hour, call again without a new login.
- **D5** Litestream replicates to R2, the weekly production restore job reports green, the
  dead-man's switch has been seen to alert by stopping a ping once (R5.15, R5.16), and the restore
  runbook has been rehearsed onto a fresh machine within the two hours of R5.14.
- **D6** Configuration is environment variables only, and a host move is the documented
  "push the image, restore, repoint DNS" (rule 3).

### 7.3 The pipeline

- **D7** CI on GitHub Actions runs on every push: lint and type checks, unit tests, the vector
  suites and `generate.py --check`, the scenario tests, the authorization suite of R5.1–R5.9, the
  log test of R5.20, the import test, the CI restore test of R5.15, and the image build. A deploy
  goes out only for a commit whose CI run is green: CI holds no production credentials (R5.17), so
  `scripts/deploy.sh` deploys from a workstation and refuses unless the tree is clean, HEAD is
  `origin/main` and that commit's CI succeeded (decided 2026-11-20 over a deploy job holding a Fly
  token). The gate is a discipline, not a barrier: `scripts/fly.sh deploy` skips it, and only the
  restore runbook uses it.
- **D8** pre-commit runs the fast part of the same checks locally (formatting, lint, the vector
  check, a secret scan). The tools are those of ADR 0006, which runs everything in containers
  except pre-commit and its hooks.
- **D9** CI stays within the free allowance: the account is on GitHub Free, whose private
  repositories get 2,000 minutes a month (checked 2026-11-20); at a few minutes per push this is a
  fraction of it. Exceeding it is a cost decision under R5.21.

### 7.4 The switch and real use

- **D10** The cutover of section 4.3 is done: the diet sheets are read-only, and the diet chat's
  instructions are retired.
- **D11** The acceptance run of the agent evaluation passes every threshold of section 6.3
  (R6.12), before the cutover.
  *(Amended 2026-11-21, decided by the user: **measured, not passed**. The acceptance run of
  2026-11-21, rescored after the user approved eight alternatives, gives tool choice 93.5%,
  94.6% and 94.0% (worst 93.5%, threshold 95%), arguments 78.3-80.7% (82.6-86.0% without the
  two largest turns), no duplicate writes, writes on no-write turns 1, 2 and 0 of 58 (worst
  3.4%, threshold 2%), and 71-80 figures per pass to review for R6.10, of which a sample holds
  real arithmetic. The increment goes to the cutover with that gap recorded; the errors that
  repeat in every pass are watched in D12 (`docs/00-phase-plan.md`, slice 7), and a pattern
  that repeats in real use is fixed in the tool or the instructions. Iterating further was
  weighed against cost: a pass is about $13 of API credit, and the subscription's `claude -p`
  measures another client.)*
- **D12** A **real-use period of 14 consecutive days** passes, two full weeks of the user's
  pattern (shopping, eating out, a recount), judged from the system's own records:

| Check | Pass |
|---|---|
| Every day of the period has its meals logged in the backend and is closed with `update_day` | all days |
| No day is logged or corrected outside the system (sheets, a figure computed in the chat) | none |
| Server time per tool call (R5.10), from the request log | p95 under 300 ms, none over 2 s |
| Errors per tool, from the request log | each `invalid_argument` and `unit_not_convertible` reviewed; any repeated pattern fixed in the tool or its description |
| Corrections within ten minutes of the write they correct (R6.18) | reviewed; each one classified as a user change of mind or a wrong call |
| The weekly restore job and the dead-man's switch | green every week |
| The monthly bill | within the cost table of R5.21 |

  A failed check is fixed at its cause, and the period is extended by the days it affected; days
  already passed stay passed.
  *(Amended 2026-12-11, decided by the user: **passed**, with two checks accepted as unmeasured.
  The period ran from the cutover, 2026-11-26, through 2026-12-10, fifteen days, all logged and
  closed with `update_day`, read from the production database. The user confirmed that nothing
  was logged outside the system. The three corrections within ten minutes were classified with
  the user: one wrong call, a label value recorded as a photo estimate and corrected to a label
  portion, and two changes by the user, who doubted a stated weight and settled on a new one; a
  single wrong call is not a repeated pattern. Server time and errors per tool were not measured:
  the request log reaches only the platform's last hundred lines, so no record of the period
  exists, and the user accepted both, as with D11, on the strength of the database records and
  the chat history. The weekly restore and the dead-man's switch were judged from the daily job
  passing on the last day and no alert in the period; the bill was not reviewed. Keeping the
  request log is a requirement for the next real-use period.)*
  *(Amended again 2026-12-11, after an audit of the chat export against the database: every day
  of the period has a successful close and no diet data was written outside the backend, so the
  verdict stands. The audit found three cases the first review missed, all against rule 1: before
  labels were stored per 100 units, the agent converted label values with code run in the chat;
  it filled fat for catalog products from reference values it searched for; and it averaged
  searched values to correct an item eaten out. The first two ended in products the user
  confirmed, the third in an estimate marked as such. The next real-use period reviews the chat
  export, not only the database.)*

### 7.5 Documentation and what stays out

- **D13** The repository documents running it locally, deploying, the import, the cutover and the
  restore runbook; `docs/` matches what was built, and every change to a decision is an ADR or a
  dated amendment.
- **D14** Out of increment 1, by design: `propose_targets` and `accept_targets` (the imported
  targets stay in force, section 4), `get_trends` and any charts (R2.15; its weight part was
  added on 2026-12-03 as `get_weight_trend`, R2.20), training (increment 2),
  the Android client (increment 3) and the extraction of the infrastructure template (after
  increment 1, `CLAUDE.md`).

### 7.6 Decisions of the review (2026-11-20)

1. **Real-use period:** 14 consecutive days (D12), enough to see repeated errors without
   delaying increment 2; a full estimator window of 28 days belongs to `propose_targets`.
2. **A failed check:** fixed, and the period extended by the days affected, not restarted.

---

## 8. Increment 2: training over MCP

**Status:** approved by the user on 2026-12-25, in two parts: loads and progression (8.2, 8.3),
then the watch, its reading, the tools, the import and the definition of done (8.4–8.8). Its five
open points had been decided on 2026-12-24 (8.9). Strength only; runs are to be written, spike 6
having passed on 2026-12-24 (phase plan, task 4b). The rules below come from ADR 0007 as amended, ADR 0008 and
architecture §7. Section 3's rules for vectors and implementations (R3.1–R3.4) apply unchanged.

### 8.1 Scenarios

Invented sessions that keep the shape of real ones (architecture §7.1).

| # | What happens | Tools | Required result |
|---|---|---|---|
| T1 | "What do I train?", asked the night before, that morning or right before (all three happen), then "send it" | `get_training_day`, `propose_session`, `save_session` | Each exercise with its sets, its load by parts and what changed since its last session. Nothing is stored before the user accepts. The workout is on the watch for its day |
| T2 | The planned workout was run. The user wrote notes during the rests and sends them as one message at the end: RIR set by set, and deviations | `read_session`, `annotate_sets` | Every set stored with the plan's exact load, the differences listed, the RIR of the message stored set by set in one call, asked once and only for the working sets that lack it, and what the rules will do next |
| T2b | More was done than planned: another set, or repetitions over the target | `read_session` | The extra sets are stored as working sets of their exercise and count as progress (R8.11) |
| T3 | The session was run without the workout, with one set more and one exercise swapped | `read_session`, `confirm_mapping` | A proposed mapping with its missing and extra sets. Nothing is stored or renamed until the user confirms; the replaced sets are kept first (T7) |
| T4 | "No rings today, and my wrist hurts" | `propose_session` with changes | Exercises that need the implement or load the region are marked, not removed. The user picks; each substitution keeps its reason |
| T5 | A return after days off, lighter on purpose | `save_session` with an override, `read_session` | The session counts as a one-off: the next prescription starts from the last regular one |
| T6 | Garmin refuses the call | `save_session`, `log_session` | The plan is stored and shown, the error names the fix, nothing retries a login, and the sets can be logged by hand |

### 8.2 Loads

- **R8.1** A load names the parts worn or held; its kilograms are computed, in the implement's own
  unit (1 lb = 0.45359237 kg), and the watch gets them rounded half up to 0.5 kg. A part or an
  implement the exercise does not have is `invalid_argument`.
- **R8.2** The next load is the heaviest available one within the step `p` (2–10%, else
  `out_of_range`). When none fits, it is the first one up. No implement gets lighter on the way.
- **R8.3** A step above 10% of what is moved is **large**: of the load, plus the body weight on a
  bodyweight exercise. The body weight is the trend's (R2.20); without one the load alone counts,
  which is stricter, and a first load then has nothing to be compared with, so it is not large.
- **R8.4** A lighter load (a deload, or half a load carried to a harder variation) is the heaviest
  available at or under the share asked, with no implement heavier. With none, a deload keeps the
  same load, and a load carried to a harder variation is dropped.

### 8.3 Progression

- **R8.5** Without history, an exercise starts at `r_min` with the load the user names
  (`first_time`).
- **R8.6** A set under the top of the range is asked for one step more than it did, inside the
  range. A step is 1 repetition or 5 seconds. The weaker side of a unilateral round is its value.
  A set left undone, or done lighter than the session's load, falls short, and takes the lowest of
  the other targets.
- **R8.7** With every working set at `r_max` the load rises (`progress_load`) and the sets restart
  at `r_min`. Before a large step, every set must first reach `r_max` plus `jump_margin` steps (2),
  the "one to two repetitions over" of rule L1.
- **R8.8** On a ladder, load comes before the next variation. With no load left, two regular
  sessions in a row at `r_max` advance to the next variation at its `r_min`, carrying half the
  load, or none when the variation is flagged `big_jump`. With no load and no variation left the
  result is `hold`, flagged `exhausted`: the rules never invent a next step.
- **R8.9** The first session after a harder variation or a large step reverts when the mean of its
  sets is under `r_min` minus `revert_margin` steps (2): back to the values before, at `r_max`.
- **R8.10** On a ladder, two regular sessions in a row with a mean under `r_min` step back one
  variation.
- **R8.11** A stall is three regular sessions in which none beats the first, comparing variation,
  then load, then the repetitions of every set done. Sets beyond the planned ones count here: they
  are progress, and a weak one never holds back what the planned sets earned (user, 2026-12-24). It
  gives a deload: half the sets rounded up, the repetitions of the last session, 10% less load. It
  lasts seven days from its first session; then training resumes from the session before it, and
  the stall count starts afresh.
- **R8.12** While the user holds an exercise, the last prescription repeats. Held sessions count
  neither toward advancing nor toward a stall. One-off changes and deloads are never the starting
  point.
- **R8.13** Each segment of a drop set follows its own repetitions. The load and the number of
  sets are shared, so they change only when every segment asks for the same change; until then a
  segment that asked holds, flagged `waits_for_segments`.

- **R8.13a** Doing more sets than asked in two regular sessions in a row adds one set to what is
  asked, up to six per exercise (`max_sets`). Each session is judged on the sets it was asked for,
  and a new variation starts again from `working_sets`. Decided by the user on 2026-12-24; the
  numbers are convention.

### 8.4 The watch workout

- **R8.14** Exercises go in straight sets with an open rest after each; equal rounds in a row are
  one repeat. A side is its own set. The segments of a drop set have no rest between them. A timed
  hold follows a 5-second transition, and a skill attempt ends on the lap button.
- **R8.15** Each step uses the exact Garmin name, the weighted one when it carries load, or the
  generic category with the exercise's name in the note. The note then says the segment, the side,
  the load by parts, the tempo and the setup, in the user's language.

### 8.5 Reading the watch

- **R8.16** With equal counts, sets pair by order. A set takes the planned set's exact load when
  the watch shows that load rounded; otherwise it keeps the watch's, marked `watch_rounded`.
  Every difference in repetitions, seconds or load is listed. Timed sets lose the exercise's setup
  offset, never below zero.
- **R8.17** A session is stored without asking only when it ran its planned workout and the counts
  match. Otherwise the result is a proposal, with its missing and extra sets, and nothing is
  stored or renamed until the user confirms it. The proposal never pairs a set with an exercise whose name contradicts it.
- **R8.18** Only a name given by a person or by the planned workout counts as a name. The watch's
  guesses are never evidence of what was done, and neither is the resemblance of a set's count,
  time or load to another exercise: what is not known is asked.

### 8.6 Tool contracts

Conventions of §2.1 hold: a `Key` on every write, the closed error codes, the recomputed state in
every write's result. New types: `Load` (`{implement: [part]}`), `Prescription` (R8.5–R8.13's
output with its rule inputs, T2) and `TrainingDay` (planned sessions, sessions done, open holds
and restrictions, exercises flagged `exhausted`).

| Tool | Input | Result |
|---|---|---|
| `get_training_day` | `day?` | `TrainingDay` |
| `propose_session` | `day?`, `session_type?`, `unavailable: [implement]`, `changes: [{exercise, action: drop\|add\|replace\|hold\|override, value?, reason}]` | The session as the user will read it, each exercise with its outcome and its change since last time, and the marks of T4. Writes nothing |
| `save_session` | `day`, `proposal_id`, `send_to_watch`, `key` | `TrainingDay`. A failed upload is the warning `garmin_unavailable` with the fix; the plan is stored anyway |
| `read_session` | `day?` or `activity_id`, `key` | The matching of 8.5 and each exercise's next outcome |
| `confirm_mapping` | `activity_id`, `mapping: [{read, planned?, exercise?}]`, `discard: [read]`, `key` | As `read_session`, stored |
| `annotate_sets` | `session_id`, `sets: [{set_id, rir?, reps?, load?, note?}]`, `note?`, `key` | The working sets still without RIR |
| `log_session` | `day`, `kind`, `sets` or `summary`, `key` | `TrainingDay` |
| `get_progress` | `exercise`, `from_day?` | Sessions, outcomes, stalls and overrides |
| `edit_program` | `changes`, `key` | The changed rows. Not in the first version: the program changes rarely, so an operator command does it (2026-12-24) |

- **R8.19** The model never sends a prescription's numbers: `save_session` takes the identifier of
  a proposal the server computed, so what is stored is what the rules gave (T1).
- **R8.20** An override may lower or hold what the rule gave, or change the exercise. Raising a
  load past the rule's next step is `out_of_range` (T3).
- **R8.20a** A session can be planned well before it is done. When something its rules read changes
  in between (a session read back, a hold, a restriction), `get_training_day` marks it `outdated`
  and lists what would change. It is replaced, also on the watch, only when the user accepts.
- **R8.20b** `annotate_sets` takes the notes of a whole session in one call. Its sets are named by
  exercise and number, as the user writes them; one that fits no stored set is returned, not
  placed by guess.
- **R8.21** New codes: the error `mapping_required` (a write that needs `confirm_mapping` first)
  and the warnings `garmin_unavailable` and `region_restricted`.

**First slice (2026-12-25):** `get_training_day`, `propose_session`, `save_session`,
`log_session` and `annotate_sets`, without the watch. Where the slice settled a detail:

- **R8.21a** `propose_session` keeps its proposal for 30 days and nothing else. `save_session`
  computes it again and refuses with `plan_changed` when the result differs (R8.19).
- **R8.21b** `propose_session` takes `sore`, the regions that hurt that day, next to
  `unavailable`. A restriction that lasts several days waits until it is missed.
- **R8.21c** `log_session` takes the sets, or `as_prescribed` for an exercise done exactly as
  planned; `others_as_prescribed` says so of the rest. A planned exercise left out was not done. An
  exercise already logged that day is refused.
**Second slice (2026-12-25), the watch:** `save_session` with `send_to_watch`, `read_session` and
`confirm_mapping`.

- **R8.21e** Garmin is called outside any transaction. A plan is stored first and sent after; the
  same call with the same key sends only what is missing. A replaced session's workout is deleted.
- **R8.21f** What Garmin returns is kept as it came before anything is made of it. `read_session`
  stores only a session that ran its planned workout, with every set in its place and nothing in
  question; for the rest it lists each set with what has to be asked: `which_exercise`,
  `other_name`, `which_load` (no single combination weighs what the watch says) or `how_many`.
- **R8.21g** `confirm_mapping` stores the proposal with the user's answers on top, and refuses while
  a question is open. Both take the RIR the user already told, so the watch and the notes arrive
  together.
- **R8.21h** Writing the names back to Garmin for a session done without its workout waits: the
  backend is the record, and it is the one write there that replaces what the user logged.

- **R8.21d** The training tools are off (`TRAINING_TOOLS`) until the program is loaded and
  reviewed, so the diet's chat keeps its own tools only.

### 8.7 Import

- **R8.22** The import reads every strength activity since the first structured sets, once, keeps
  its snapshot, and maps sets through exact names and aliases. It is a dry run with a report
  first, as in §4, and everything it brings counts as history for the rules (2026-12-24); sets
  without a name are listed for the user, never guessed (R8.18).
- **R8.23** Imported loads are `watch_rounded`. Where a load equals exactly one available
  combination rounded, the report proposes it; the user confirms by exercise, not by set.

**Built 2026-12-25** (`training-history`): the names of the watch resolve by the program when only
one exercise has them, and otherwise by a private file of answers, taken from the user and their old
log, with the day from which a label means a variation. Sets of an exercise the program does not
have stay in the snapshot only. A return after an illness or a light day is a one-off; a maximum
test counts neither way. Without an answer for every set, nothing is written.

### 8.8 Evaluation and definition of done

- **R8.24** A small agent evaluation: about 40 turns over T1–T6 on the runner of §6, with its
  thresholds. A turn where the model writes a load or a repetition count that no tool gave fails.
- **R8.25** Done means: the strength suites pass in every implementation; a planned session goes
  to the watch and back end to end; the import's report is reviewed; the restore test covers the
  new tables; and four weeks of real use with every strength session read back and none logged
  twice.

### 8.9 Decisions of the review (2026-12-24)

The draft had left five points to the user, who accepted them all: when a large step is taken
(R8.7), what the 10% is measured against (R8.3), the mean as the measure of falling short (R8.9,
R8.10), a deload for the stalled exercise only (R8.11), and relabelling that always asks (R8.17).
They are in the amendments of that date to ADR 0007 and ADR 0008. From the review of the
scenarios: a session is planned at any time before it is done (R8.20a), RIR arrives set by set in
one message (R8.20b), and what is done beyond the plan counts (R8.11).

### 8.10 Findings for the architecture

- Applied to architecture §7.4 on 2026-12-24: `garmin_weighted_name`, `big_jump` and
  `exercise_slot` for exercises, `jump_margin` and `max_sets` in `progression_params`.
- A past session needs its kind (`regular`, `hold`, `override`, `deload`): the rules read it.
- `propose_session` has to keep its proposal for `save_session` (R8.19): a short-lived row, or a
  recomputation checked by hash.

### 8.11 Coverage of the strength vectors

| Suite | Covers |
|---|---|
| `training_loads` | Totals in both units, the watch's rounding, steps within, above and far above `p`, two implements, the top, lighter loads, refusals |
| `training_progression` | Every outcome and flag of 8.3, unilateral and undone sets, holds, one-offs, the deload week and after, drop sets, refusals |
| `training_session` | Every step shape of 8.4 |
| `training_matching` | Exact and changed loads, the offset, a name conflict, and proposals with missing and extra sets |

The Kotlin module (`android/domain`) implements the first two, next to the diet suites the phone
needs offline: units, the day's total, and the weight trend and averages.

Beyond the vectors, the reference and the Python implementation were compared on about 245,000
random histories and matchings (2026-12-24), with no difference; the comparison found the held
session with no valid set, now a case. The Kotlin one was compared on 3,000 more progressions.

---

### 8.10 Runs and the training week (2026-12-26)

The rules are R1–R8 of ADR 0007. The sketch of the week was approved by the user on 2026-12-26.

- **R8.26** The next easy run is the last one plus 5 min when every easy run of its week kept 90% of
  its main part under the cap, up to 60 min; otherwise it repeats. *Checked.*
- **R8.27** The next long run is 10% longer than the last, up to the target distance, and never more
  than 10% over the longest run of 30 days, rounded down. *Checked.*
- **R8.28** Intervals gain a repeat when every repeat reached its range and every recovery came back
  under its bound, up to 6. *Checked.*
- **R8.29** After more than 10 days without a kind of run, the last one is repeated before it grows;
  after 28 it starts again. A return after an illness is a one-off, as in strength. These are
  conventions, not evidence. *Checked.*
- **R8.30** The easy cap is the top of zone 2 of the watch's settings. Intervals are 90–95% of the
  maximum heart rate; when the setting is more than 5% over the highest ever recorded, they are
  measured against the recorded one, since nobody can hold a share of a maximum never reached.
  Decided by the user on 2026-12-26. *Checked.*
- **R8.31** A week stays under 1.30 times the week before, or the mean of the last four when that is
  larger, so that a week in bed does not hold back the next month. The phone says so and the user
  decides; it does not change the plan by itself. *Checked.*
- **R8.32** The week says which sessions go on which day and nothing else: loads, minutes and
  distances are computed on the day, from what was done until then. Moving a session changes the
  type of both days, and with it their targets; meals already planned are changed only if the user
  says so. *Checked.* A light session is the same exercises in two sets without load, and moves no
  progression. *Checked.*
- **R8.33** A run goes to the watch as a structured workout with its limits in bpm, and is read back
  by its steps: time under the cap from the series, not from the watch's zones. One not
  made from its workout is asked about. *Checked.*
- **R8.34** A sore region or rain marks the exercises it affects. The user decides what to leave out.
- **R8.35** The runs of the past are imported once, with their kind taken from what was prescribed,
  never from their pace. What was none of the three kinds counts only as distance.
  *Checked.*
- **R8.36** *(2026-12-26, from use)* What the user takes out of a day leaves Garmin too: its workout
  is deleted, and with it its place in the calendar. The phone does not wait for it, and one that
  could not be deleted is tried again with the next snapshot. *(2026-12-31, asked for by the user)*
  So does the workout of a run or session once it is stored; what was done stays here and in Garmin.
  A run started without its workout is the planned one when the user says it was of that kind.
  *Checked.*
- **R8.37** *(2026-12-31, from use)* A workout is put on its day and also pushed to the watch that
  synced last: the calendar alone did not always bring it. If the push fails it stays on its day.
  *Checked*, but for the watch itself.
- **R8.38** *(2027-01-01, from use)* Of yesterday, and no day before it, the user can say that a
  session was not done, and have it wait today beside what today has. It leaves Garmin as in R8.36,
  and what was done is never taken out. The type of yesterday becomes that of what was done; a type
  said by hand for today gives way to the one of its sessions when these change. *Checked.*

## 9. Increment 3: the Android client (draft)

**Status:** draft of 2026-12-24, not reviewed. Diet only; training joins when increment 2 has its
tools. The design is ADR 0009. Everything below marked *checked* has a test that runs in CI; the
rest needs a phone.

### 9.1 What it does

- **R9.1** Without a connection the app shows any day from two weeks back to a week ahead, the
  shopping list and the weight trend, and takes every write: weigh a meal ahead, confirm it, add food, correct or
  remove an entry, weigh in, set the day type, close the day, record a purchase. *Checked.*
- **R9.2** A model is never needed for any of it, and the app calls none. *(Since ADR 0010 and ADR
  0011 the server calls one where the user asks for it; without it everything else still works.)*

### 9.2 The contract

- **R9.3** The snapshot, the requests and the server's answers to them are committed
  (`android/contract`) and both sides are tested against them. A change that breaks one side fails
  its tests. *Checked.*
- **R9.4** The snapshot takes under 300 ms on the server (p95, from the request log) and is not
  sent again when nothing changed. *Second half checked.*
- **R9.5** Offline totals equal the server's within the vectors' tolerance, for every kind of
  write. *Checked.*
- **R9.6** A meal is confirmed only with the lines the phone showed. If the plan is another one,
  nothing is written and the user sees `plan_changed`. *Checked.*
- **R9.7** Grams are never assumed: a line planned in grams or millilitres is confirmed with a
  measured amount, or by stating that everything was weighed as planned (R2.10). *Checked.*
- **R9.8** *(Withdrawn 2026-12-24: the user found seven days of energy and protein of little use.
  R9.23 took its place.)*

### 9.3 Offline and sync

- **R9.9** A write survives closing the app and restarting the phone, is sent in order, and is
  applied once however many times it is sent. *Checked, except the restart.*
- **R9.10** A write carries when it happened, and lands on that moment's diet day (I11), up to 35
  days late. *Checked.*
- **R9.11** A refused write does not stop the rest, is not counted in the totals, and waits with
  its reason until the user drops it or tries again. *Checked.*
- **R9.12** When the sign-in ends the plan stays visible, and what is logged waits. *Checked.*

### 9.4 Security

- **R9.13** The API takes only tokens of the phone's client, issued for this server. *Checked.*
- **R9.14** The tokens are encrypted with a Keystore key, nothing is backed up and no traffic is in
  clear text. The cached plan and the outbox are in the app's private storage, which Android
  encrypts and other apps cannot read; the app adds no encryption of its own. Signing out erases
  the phone's copy and revokes the tokens.
- **R9.15** The server logs the call and its outcome, never its content (R5.18). *Checked.*

### 9.5 Done when

- **R9.16** Installed on the user's phone, signed in through the App Link, and used for 14 days
  with every write on the server and none twice. The number of times a day the user still opens
  the chat, and for what, is counted then: it decides whether a chat belongs in the app.

### 9.6 Decided and open

Decided by the user on 2026-12-24:

1. Editing the plan and recounts stay in the chat for now. *(2026-12-25: adding products moved to
   the app, R9.25. 2026-12-26: so did the rest, ADR 0011.)*
2. The app sends no notifications.
3. The first screen is a ring that fills with the day's meals, one colour each: solid once eaten,
   half when ready, faint while planned, the whole turn being the target. The number in the middle
   is the target minus what was eaten and nothing else. Under it, how much more fits once the plan
   is eaten, which is what the user looks for in the afternoon. It was a glass for its first day;
   the ring came with the theme.
4. A meal can be weighed and left ready, and eaten later with one tap. The tap does not ask for the
   amounts again: what is left ready is eaten whole, and anything extra is added apart.

5. One theme, "Calma": deep green and sand, thin large figures, the same whatever the phone's light
   or dark setting. Chosen among five drawn over every screen, for looking professional.
6. The menu is Today, Plan, a button that logs from any screen, Training and Progress. The shopping
   list is part of Plan and the account is behind the gear. Training says it is not ready until
   increment 2 gives it something to show.

- **R9.17** A meal weighed ahead is stored on its plan lines, next to the planned amounts. It logs
  nothing, moves no stock and adds nothing to the totals until it is confirmed; projections and the
  shopping list use the weighed amount. Weighing again replaces it. Both the app and the chat can
  confirm it without new weights. *Checked.*
  What is planned in pieces can also go on the scale: the line keeps its pieces and their grams, as
  an entry does (R2.18). *Checked.*
  A meal marked as eaten too soon goes back to waiting with its weight. *Checked.*
- **R9.18** A craving is tried before it is eaten: the app says whether it fits, by how much it
  goes over and how much of it fits. It is searched for, not picked from fixed buttons, and what
  was eaten before comes first. A meal planned without figures, such as eating out, is named beside
  the amount that fits, because that amount leaves it out. *Checked.*
- **R9.19** Amounts typed and not saved survive scrolling and changing tabs. *Checked.* They also
  survive Android closing the app in the background. *Needs a phone.*
- **R9.20** When the day would end over its target, by a craving or a meal larger than planned, the
  app proposes what the meals still to be weighed go down to, and changes nothing until the user
  accepts. The last meal gives first, usually dinner; within a meal, the food with the least protein
  per kcal. No food goes under half of what was first planned, and one that would save under 25 kcal
  stays as it is. A snack, or something bought once, gives before any other food and may leave the
  plan whole; and what would end over the protein ceiling goes down first, from the foods with the
  most protein per kcal *(2026-12-31, decided by the user)*. Without a craving it also asks from 10 g
  of protein over the ceiling. Grams and millilitres land on multiples of 5. What cannot be recovered is said.
  A weighed meal is never changed. The first plan is kept and can be put back. Without a craving, it
  asks from 50 kcal over. The rule is the suite `plan_cut`; its limits are defaults to be reviewed
  with use. *Checked.*
- **R9.21** Something can be taken off the shopping list on the phone. It stays hidden while the list
  asks for the same amount and comes back when that changes; the server's list does not change.
  *Checked.*
- **R9.22** The weight is seen over 30 days, 90, all of it, or between two chosen dates, with the
  change of its 7-day average in that stretch. The phone keeps up to a year. *Checked.*
- **R9.23** Progress shows, over the chosen dates and in this order: the chart, of weight, fat or
  the rest; where each stands and how much it changed; how much of the loss was fat; and the pace
  per week in blocks of four weeks. Everything starts from the 7-day means, and from the first day
  with a whole window behind it and four weigh-ins in it. The share of fat needs a loss of 1 kg.
  The screen says that the scale estimates fat. The rules are the suite `body_progress`. *Checked.*
- **R9.24** The weigh-in is logged from one button that opens every figure of the scale at once. Only
  the weight is required. *Checked.*
- **R9.25** *(2026-12-25)* Something new is added from a photo of its label, taken or chosen, or by
  typing it (ADR 0010). What was read fills the form; what was not is empty. Without a connection
  the photo waits, with its day and meal, and the app says so. *Checked; the camera needs a phone.*
- **R9.26** Saving the form is the confirmation of I6. Every figure read is on it. In one step the
  product joins the catalog, what was bought its stock, and what was eaten its day, or nothing
  does. Something eaten once is `one_off`, and counts as bought in the amount eaten, so it leaves no
  stock. *Checked.*
- **R9.27** The app does not save figures no food can hold per 100 g, and points out an energy over
  15% away from what the macros give. The rule is the suite `label_check`. *Checked.*
- **R9.28** Reading stops at a monthly cost, 5 USD by default, recorded call by call. Neither the
  photo nor what it said is stored on the server or logged. *Checked.*
- **R9.29** *(2026-12-25)* Food that is not in the catalog has the same ways in from every place that
  asks for food: its label, or an estimate. A label read for today says whether it fits.
- **R9.30** Once the day has a weigh-in, the menu offers to correct it, not to add another. A piece
  left unweighed shows the grams it will count, its usual ones.
- **R9.31** A label that looks like a catalog product offers that product first, to avoid duplicates:
  the same four figures per 100, or nearly and a word of the name. The user says whether it is the
  same one, since two flavours can print the same. *Checked.*
- **R9.32** *(2026-12-25)* In a strength session the phone never asks for repetitions: the watch
  counts them and the server reads them from Garmin. The phone shows one set at a time and asks only
  for its RIR, in one tap that moves on to the next set. Agreed on a sketch that day. A hold is not
  asked for it *(2026-12-29)*: its set ends when the time does, and nothing uses the answer. How an
  exercise is done, such as its pause, is shown as large as the load.
- **R9.33** *(2026-12-25, from using the app on the emulator)* Nothing typed or read is lost by
  accident: a label's photo stays, without being read again, until its product is saved or the photo
  is deleted; a craving survives another tab; going back closes what is open before leaving. An
  amount far from the plan, or a weight far from the last one, is pointed out and can still be saved.
  Taking a whole meal off the plan asks first. Eating again something estimated scales its figures.
  *Later:* putting back what was taken off, correcting an estimate, refusals in the user's words.
- **R9.34** *(2026-12-25)* The training tab holds yesterday, today and tomorrow, in the snapshot, so a
  stored session is read and followed without a connection. Computing a session, sending it and
  reading it back need one: they are calls, not writes of the outbox, and each can be repeated
  without storing anything twice. *Checked.*
- **R9.35** Before accepting a session the user can replace an exercise, leave it out, repeat the
  last time until released, or ask for less only that day. Each change is computed again by the
  server. *Checked.*
- **R9.36** The RIR and the place in the session stay on the phone until the server has stored them
  with the sets. When Garmin does not have the activity yet, nothing is lost and it is asked for
  again. *Checked.*
- **R9.37** Of what the watch recorded, the phone asks only about the sets in question (R8.21f), and
  does not save until each has an answer. *Checked.*

### 9.7 The daily flow in the app (ADR 0011)

In this order, agreed on 2026-12-26: the pantry, purchases and editing the plan; the week of meals;
the week of training, with runs (§8.10); and eating out, from a photo. All four are built:

- **R9.38** A planned meal, today's or a later one, is edited on the phone: other amounts, food taken
  off, food of the catalog added, all or nothing. A line keeps its id and its first amount, so what
  the phone wrote about it still finds it. A line already weighed can be taken off but not given
  another amount. A past day is logged, not planned. *Checked.*
- **R9.39** A line added without a connection has no id on the server, so its meal cannot be weighed
  or edited again until the change is sent, and the screen says why. *Checked.*
- **R9.40** The pantry shows what there is. A product is bought, counted, or taken out without being
  eaten, and what will be left shows before saving. What is below zero comes first. Without a
  connection the stock and the shopping list follow every write by the rules of the server, suite
  `stock`. *Checked.*
- **R9.41** What calls a model has one colour and one mark, used for nothing else, and nothing calls
  one until the user taps it. What a model read or proposed keeps the mark until the user accepts it.

- **R9.42** Code proposes the week, without a model, out of the meals accepted in the last 90 days:
  the same combination, or a main dish with the sides of another when that meal has no fixed base.
  Amounts move only between the least and the most planned of that food in that meal, and a portion
  that was nearly always the same does not move. A day is judged by its energy, its protein, what
  has to be bought, food repeated that day, and a dish repeated in the week as much as that meal
  used to vary. The snack is for training days. A meal eaten out leaves its usual share free. Each
  day starts from the pantry the last one leaves. The weights are defaults to be reviewed with use:
  on 2026-12-31 buying a package came to weigh more, after comparing them on a real pantry, because
  the plan asked for food that another at home could replace. *Checked.*
- **R9.43** The user sees the whole week, and other options for each meal that fit the rest of its
  day. Before accepting, only the food the week uses is confirmed against the pantry, and what the
  app does not know of can be added. Proposing writes nothing; accepting is one write, all or
  nothing, and replaces only what was pending on the days chosen. Days already planned are left
  alone unless the user asks. *Checked.*
- **R9.44** A free note becomes rules through a model: meals out, day types, food wanted or not. The
  server drops any product or day that does not exist. The user sees each rule and can take it off,
  sees what was not understood, and is told that a note not read does not count. *Checked.*
- **R9.45** When no option is liked, a model names foods of the catalog that go together. Code gives
  the amounts: the portion planned before, or a plate's worth for food never planned. *Checked.*

- **R9.46** *(2026-12-26, from use)* Today says what the day ends at, in energy and in protein, if the
  plan is eaten; so does editing a meal, before saving. *Checked.* A day ahead
  adds up its plan against its target, and names the meals it cannot count *(2026-12-29)*.
- **R9.47** *(from use)* When the day would end well under its target, by 7% of the energy or 10 g of
  protein, the app offers to complete it. Code proposes up to three ways with the meals nobody has
  weighed, changing the plan the least: other amounts, one more food, another meal, or no snack; for
  today, only with what is in the pantry. Nothing changes until the user accepts. *Checked.*
- **R9.48** *(from use)* The pantry does not go below zero in silence. What is eaten over the stock by
  up to 10% says the package held more than it printed: the stock is zero, on the same entry, so
  taking the entry back undoes both. Beyond that the phone asks what is left before saving, and the
  answer is a count. Closing the question saves the food all the same. The rule is in the suite
  `stock`. *Checked.*
- **R9.49** *(from use)* Trans fat is read and typed in milligrams or grams, since labels print it in
  milligrams beside fats in grams. The model says which is printed and code converts. *Checked.*
- **R9.50** *(from use)* A product can be taken out of the catalog and the pantry, after asking. Past
  days keep it, and one still planned is taken off the plan first. *Checked.*
- **R9.51** Dishes eaten out come from a table on the phone: 177 of them, each made of foods of USDA
  FNDDS 2021-2023 (public domain), with the grams of a small, a normal and a large one. No model
  gives a figure. FNDDS lacks tortas, birria and tacos as they are made in Mexico, so those are
  recipes of its foods; their portions, and others the table does not give, are ours and reviewed by
  the user in `src/health_planner/data/dishes.txt`. `scripts/build_dishes.py` works the rest out. A
  small taco comes on two tortillas, and a normal or a large one on a single one.
  *Checked: a dish's energy agrees with its macronutrients.*
- **R9.52** From a photo of the plate, a model names dishes of that table, how many, and small,
  normal or large. What it sees and cannot match is asked about, not left out. The user corrects the
  count and the size, or gives the grams, and says how much of it was theirs; nothing is saved
  before. Vision models fall short on large portions, so the size is always on screen. *Checked.*
- **R9.53** From a photo of the menu it copies names, prices and printed calories, and says what
  each dish is made of. The phone shows what each would leave of the meal's room, in the order of the
  menu until the user asks for another (R1.6). Printed calories win over the table's. A dish with a
  part that is not in the table is shown without an estimate. *Checked.*
- **R9.54** Searching a dish, and repeating something written down before with the figures it had,
  need neither a model nor a connection. A photo that could not be sent is kept to try again while
  the app is open. Photos are not stored on the server. *Checked.*
- **R9.55** Each dish is saved as its own estimate (R2.12). When something was planned for that meal,
  the phone asks whether it was eaten in place of it, and does not save without an answer
  *(2026-12-29; it used to take it off by default, which could lose the plan of another meal)*.
  *Checked.*

- **R9.56** *(2026-12-26)* The training tab shows one day at a time: the week on top, the chosen day
  in full below, with one main action for each of its sessions. Moving a session is choosing its new
  day in the same week. What was done earlier in the week can be read.
- **R9.57** Strength is compared with eight weeks before, by exercise: the last two sessions against
  the first two, in repetitions and load together (Epley), with four sessions at least. The body
  counts always as much as it weighs today, so that losing weight is neither a gain nor a loss.
  Sessions made light on purpose are left out, and a new variation starts its own comparison. Two
  per cent either way is the same. These are conventions to compare a person with themselves, not
  measures of strength. *Checked.*
- **R9.58** Easy runs are compared by their pace at one heart rate, the mean of those of the period,
  in the same way. The distance of each week, the longest run of 30 days, the time under the cap
  and the repeats of the intervals are shown as they were. *Checked.*
- **R9.59** Progress opens with what the weight, the strength and the pace say together. With too
  few sessions it says so and concludes nothing. No model takes part.

- **R9.60** *(2026-12-27, from use)* A day that passed shows what the watch recorded and never what
  the week had for it: each session with its sets and, as a whole, its time, energy and heart rate;
  each run; and the walks, set apart, since they count neither as runs nor as training. With nothing
  recorded it says so. One goes back week by week to the first day stored. Garmin is asked for a
  week only when it is looked at, and not again once the week has ended; without an answer, what is
  stored is shown and the screen says that something may be missing. *Checked.*

- **R9.61** *(2026-12-27, decided by the user)* The user says in the session what hurts or is
  missing, by touching it or in their own words, and a model names which exercises to change for
  others of the program, or to leave out, each with a reason. It gives no figures: those are the
  rules', once the user accepts each change, only for that day. It chooses among what the program has
  for the same movement (push, pull, legs or core, by the watch's category); a replacement that
  loads a sore region or needs the missing equipment becomes leaving the exercise out. For signs that should not be trained through it proposes nothing and says to stop and
  see a doctor. The note is not stored. *Checked.*
- **R9.62** *(decided by the user)* "What do I do today?" asks how the user feels and answers by
  rule, with its reasons. Well: what the week has; without it, what the week missed and then what
  has gone longest without being done, never what was done yesterday or comes tomorrow, no run
  before intervals or a long run, neither of those first with under three days trained of the last
  seven, and within the distance of the week; rest after five days in a
  row, and something light after ten without training. Tired: a light session or an easy run, never
  intervals. Ill: rest, and a softer tomorrow if the user wants. It comes in the snapshot, so it
  works without a connection, and nothing changes until the user takes it. The figures are
  conventions. *Checked.*
- **R9.63** The usual week is edited whole on the phone. It is what a day has until it is changed by
  hand, so days already changed stay. *Checked.*

- **R9.64** *(2026-12-27, asked for by the user)* A strength session stored without its plan is
  named by its exercises: the session of the program that 60% of them belong to, if half of that
  session was done. When there is none, or two alike, it stays without a name. *Checked.*
- **R9.65** *(2026-12-30, asked for by the user)* A load is shown with a line for each implement, and
  one worn in several parts is named whole when it carries them all. A run read from the watch, or
  the question of what it was, comes into view by itself. *Checked.*
- **R9.66** *(2026-12-31, mockup `what_i_ate` approved by the user)* All food is written down from one
  place, for today or the two days before: in the user's words, with up to six photos if they help.
  A model splits the words into foods of what was eaten before, the catalog and the table of R9.51,
  and the words win over the photos. It gives no weight or energy of its own; a weight is taken only
  when the user said it. What it cannot tell, which food or how many, is asked one question at a
  time. A serving of another day is never multiplied without asking, and a product without a known
  amount is not saved until the user gives one. Any line can be changed for another food, before or
  after saving, and what was taken off the plan can go back. This replaces the photo of the plate of
  R9.52; its endpoint stays while an older app may call it. *Checked. On 2026-12-31 Haiku 5.5
  split 13 invented notes twice, about 0.0008 USD each; it once made up a volume, so code now drops
  any weight that the note does not have.*
- **R9.67** *(same)* A planned meal, today or ahead, can be marked as eaten out from the day or from
  the plan. It shows the energy that fits with the rest as it is and the protein still missing, and
  can get more room by reducing the other meals under the rule of R9.20, showing what changes first;
  room that they cannot give is not promised. What will be ordered, or a menu, can be tried against
  it without writing anything down. *Checked.*
- **R9.68** *(2026-12-31, mockup `diet_rules` approved by the user)* The user keeps a short list of
  rules of the diet plan: a food that needs another, two that never go in one meal, foods that are
  the same to them, a food always bought, used only while there is some, or never planned, how many
  days a week at least or at most, and meals always eaten out. A rule is written in their words; a
  model turns it into one of those, showing the products it acts on, and it counts only once the
  user keeps it. Code keeps the rules: no week, option or completed day breaks one, and of two foods
  that are the same, the one at home is planned, with the same energy. How often looks at any seven
  days in a row, with what was eaten and what is planned. Rules can be switched off or removed. How
  a product is used is also chosen in the pantry, and the last word on a product is the one that
  counts. *Checked. On 2026-12-31 Haiku 5.5 read 22 invented rules, about 0.0002 USD each: it turned
  one around and took "Saturdays out" for every meal; the prompt was corrected and both came right.*
- **R9.69** *(same)* A planned meal can be changed for one asked for in the user's words, which a
  model finds in the catalog and nothing else; for foods the user puts together; or for what was
  eaten before and fits. Code gives the amounts, for the room the meal has in its day. What is not
  at home is said. What the user asks for or builds may break their own rule: the app says which
  one, and they decide. What is not in the catalog is named, never replaced. *Checked.*
- **R9.70** *(same)* A meal that will not do can be told why: two of its foods do not go together, or
  one is no longer bought, and that becomes a rule; or it is only for today, and nothing is kept.
  *Checked.*

- **R9.71** *(2027-01-01, from use)* The type of a day and its training no longer part in silence.
  When the day gets a type that what still waits in training does not go with, the app asks: move it
  to one of the next seven days, take it out, or leave it. It never moves it by itself, since a rest
  does not say whether the session is to be made up. A session of yesterday not yet done offers "not
  done" and "do it today", and is no longer offered to be sent to the watch. *Checked.*

Measured on 2026-12-27 with Claude Haiku 5.5, for R9.61: 0.0002 to 0.001 USD a question. Free to
choose from the whole program it put presses in the place of pull-ups; with the alternatives listed
for each exercise it did not.

Measured on 2026-12-26 with Claude Haiku 5.5: about 0.0005 USD for a note or an idea. A plate
costs about 0.001 USD and a menu 0.0014, over eight freely licensed photos: tacos were counted right
in both of theirs, pozole in both, and chilaquiles in one of two, the other being a close-up. The
menus gave most of their dishes, with some mistakes between headings and dishes.

Open: the whole is reviewed after the first days of use. The app is also tried on an
emulator against a test server (`scripts/emulator.sh`); the camera and the watch, on the real ones.
