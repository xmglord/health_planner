# Requirements — increment 1: diet over MCP

**Status:** in progress (Phase 3). Section 1 is task 1 of `docs/00-phase-plan.md`; the other
sections arrive with tasks 2–7.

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

Every number below comes from `docs/scenarios/reference_totals.py`, which applies the rules of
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
| 1 | Morning weight and body fat | `log_body_measurement` | Stored; returns the updated trend weight |
| 2 | "Drop the bread from breakfast; how many eggs and grams of boneless then?" | `propose_plan` with the bread removed, the eggs fixed at 4 and the boneless marked to solve for energy | The planned breakfast is 755.2 kcal and 52.9 g protein. **The tool returns the quantity**: boneless 179.1 g, rounded to **180 g**, so the meal is 757.2 kcal and 57.2 g protein. Solving both eggs and boneless for energy *and* protein gives 2 eggs and 260 g instead (769.6 kcal), which is why the user's constraints matter. The model neither guesses quantities nor iterates |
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
| 1 | Breakfast weights, "milk confirmed" | `confirm_planned` | Milk is logged at its planned 250 ml |
| 2 | "Swap the bread for this filled donut, look up how much it is; it weighs 99 g" | `propose_product` (source `third_party_db`), then `confirm_product` once the user accepts, then `save_plan` | The donut is unusable until it is confirmed (I6). The plan replaces the bread |
| 3 | "Log 4.5 g of gum, and 2 melon cubes", then "2 more cubes" | `log_intake` | The gum is weighed, with protein and fat unknown. Each melon item is a product with an estimated quantity (20 g, `estimated_description`), not a free item |
| 4 | "A teaspoon of lemon pie" | `log_intake` with a free item | Free item with 35 kcal and the other nutrients `NULL` (I4) |
| 5 | "I can't buy that cut again, take it out of the pantry" | `record_stock_out(ribeye, all, other_use)` | Stock goes to zero; the product stays in the catalog, marked `one_off` |
| 6 | "Give me the shopping list for the next 3 days" | `get_shopping_list` | Egg: 720 g needed, 300 g on hand, short 420 g, so **1 package**. Cheese: short 30 g, so **1 package**. Bread and buns: nothing to buy |
| 7 | Typing a new product from its label at the store, then what was bought | `propose_product`, `confirm_product`, `record_purchase` | One purchase movement per product |
| 8 | Recount at night: "8 new buns and 5 left from before" | `recount(bun, 13 piece)` | Stock was 4 + 8 = 12 pieces, so an **adjustment of +1 piece (+62 g)**. Within the warning threshold, so no warning |
| 9 | Dinner, "the yogurt left can't be weighed" | `confirm_planned`, `get_inventory` | Remaining yogurt comes from movements; nobody needs to weigh it |
| 10 | Close as strength | `update_day(strength, close)` | Day total **2,178.1 kcal and 157.1 g protein**. Protein coverage **99.1%**: the gum and the pie lack it. 2,129 kcal measured, 49 estimated. Remaining: **272 kcal and 12.9 g protein** |

### S3 — Eating out

Modelled on 2026-11-13. It covers two weigh-ins, snacks estimated from a photo, choosing from a
menu photo against what is left, a large beer, and logging late after an outage.

| # | The user says | Tools | Required result |
|---|---|---|---|
| 1 | Weighs in, then again after the bathroom: "the second one is better" | `log_body_measurement` twice | Both are stored. The second result says the day already has a weigh-in and which one counts, so the model asks the user; the user picks the second, and only it counts for the trend (D18) |
| 2 | The server is unreachable; breakfast is logged two hours later | `confirm_planned` with an explicit `day` | `logged_at` is the late time and `day` is the breakfast's day (I11). Nothing is duplicated when the client retries (I9). Had the late logging been forgotten, the breakfast would still show as planned and unconfirmed when the day closes |
| 3 | A photo of two snacks: "a 3 × 1 cm piece of one, and 4–5 pieces of the other" | `log_intake` | Two items of a catalog product with estimated quantities (5 g and 20 g, `estimated_photo`) |
| 4 | "I'm eating out; which of these suits me?" with a menu photo | `propose_plan` with each option as an estimated free item with its menu price | Before the restaurant, 1,568 kcal and 101.8 g protein remain. Philly: 668 kcal and 56.8 g left after it. Crispy chicken: 818 kcal and 66.8 g. Each option also returns its price and the difference from the cheapest. **The tool computes the comparison**; the model estimates each dish, reads the prices, and weighs nutrition against price with the user |
| 5 | "I ordered the crispy chicken and a 1 L dark beer", then a photo of a stuffed chile | `log_intake` | Sandwich and chile as `estimated_photo` free items; beer as 1,000 ml of a generic product |
| 6 | "Dinner confirmed, close it" | `confirm_planned`, `update_day(strength, close)` | Day total **2,641.6 kcal and 151.2 g protein**, **192 kcal over** the target. 1,467 kcal measured, **1,175 estimated** |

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
| 4 | At 03:30 on the 15th: photos of half a pizza and a sangria, two 355 ml beers, "2 L of paloma" | `log_intake` with `day` = the 14th | Every entry belongs to the 14th (I11). Before the correction the day is **3,014.7 kcal**, 1,920 of it estimated |
| 5 | "The 2 L was mostly ice, the soda was a small bottle" | `correct_entry` | The paloma entry is superseded, not edited (I8). The day becomes **2,634.7 kcal**, **635 over** the rest target, and the old row stays for audit |
| 6 | Next day: rotisserie chicken bought prepared, 223 g eaten, "185 g left" later eaten; half a bag of popcorn | `record_purchase` (408 g, `prepared`), `log_intake` | The chicken is a prepared product weighed boneless, its basis state; skin on or off is a different product, and the model picks the one the user names. Weighed with the bone, the quantity converts through the product's edible yield, as thawing does for shrimp. Half a bag is 0.5 `package`, which code converts with the package size (80 g, so 40 g), marked estimated |
| 7 | Next morning: "I forgot to confirm last night's dinner" | `confirm_planned` with `day` = the 14th | Past the cutoff, so the model names the day. The closed day accepts it, says it had been closed, and returns its new totals; the dinner had been listed as unconfirmed when the day closed (R1.12) |

### Requirements from the scenarios

**Arithmetic stays in code (rule 1)**

- **R1.1** Every tool that writes returns the day's totals, remaining against target, coverage per
  nutrient, and measured against estimated energy, recomputed after the write (I2). Verified by
  S1–S5 against `reference_totals.py`.
- **R1.2** `propose_plan` accepts catalog items and estimated free items, and returns totals and
  the gap to the target for each candidate, so the model compares options without arithmetic.
  Given items marked to solve, optional bounds or fixed quantities for the others, and a goal
  (energy only, or energy and protein; by default the meal's planned values), it computes their
  quantities, rounded to practical steps (whole pieces, 5 g), and reports how far the rounded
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
- **R1.14** A day's type comes from the plan for its date. `update_day` changes it at any time,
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
5. **Medical context stays out** (rule 4). The real days include clinical remarks.
   No scenario carries them, and no tool stores them.
