# Import review report

## Summary

| Action | Rows |
|---|---|
| imported | 0 |
| transformed | 21 |
| dropped | 2 |
| needs_decision | 0 |

| Defect | Rows |
|---|---|
| D11 | 4 |
| D12 | 5 |
| D13 | 3 |
| D14 | 1 |
| D15 | 5 |
| D16 | 1 |
| D18 | 1 |
| D19 | 2 |
| D4 | 2 |
| D5 | 2 |
| D7 | 6 |
| D9 | 6 |

## What would be written

- 9 products, 8 confirmed and 1 proposed (I6)
- 6 days with a legacy summary each (D9)
- 2 target sets
- 5 body measurements
- 3 opening balances (R4.7)
- Clean: yes
- Recount: ready

## Products (Despensa, Productos)

| Row | Subject | Action | Defects | Changes | Decisions |
|---|---|---|---|---|---|
| Productos!2 | Leche prueba | transformed |  | category: Base → staple<br>basis: 100 ml → 100.0 ml<br>source: Etiqueta → label<br>package_quantity: 1000 ml → 1000 |  |
| Productos!3 | Huevo prueba | transformed | D13, D19 | category: Base → staple<br>unit: pza → piece<br>basis: 1 pza → 1.0 piece<br>source: Estimado (pesado) → estimated (pesado)<br>package_quantity: ~16 pza por kg → ∅<br>piece_weight_g: ∅ → 61 |  |
| Productos!4 | Camarón prueba Marca B | transformed | D12, D11 | name: Camarón prueba Marca B → Camarón prueba<br>category: Base → staple<br>basis: 100 g → 100.0 g<br>source: Etiqueta → label<br>package_quantity: 454 g → 454<br>basis_state/yield: ~50% → thawed / 0.5 |  |
| Productos!5 | Tilapia prueba | transformed | D11 | category: Base → staple<br>basis: 100 g → 100.0 g<br>source: Etiqueta → label<br>package_quantity: 500 g → 500<br>basis_state/yield: 0.8 → thawed / 0.8 |  |
| Productos!6 | Gelatina prueba | transformed | D12, D11 | category: Base → staple<br>basis: 100 g → 100.0 g<br>source: Etiqueta → label<br>package_quantity: 20 g → 20<br>basis_state/yield: 1 → prepared / 6.25 |  |
| Productos!7 | Gelatina leche prueba | transformed | D12, D11 | category: Base → staple<br>basis: 100 g → 100.0 g<br>source: Etiqueta → estimated (label prepared with skim milk, less the milk)<br>package_quantity: 20 g → 20<br>kcal: 40 → 66.8<br>protein_g: 4 → 6.974<br>basis without the liquid: 100 g prepared → 20 g as sold |  |
| Productos!8 | Pan prueba | transformed | D15, D12, D13, D14 | brand: Marca D de Mateo → Marca D de San Mateo<br>category: Base → staple<br>basis: 100 g → 100.0 g<br>source: Etiqueta (por rebanada) → label (por rebanada)<br>package_quantity: ~610 g → 610 |  |
| Productos!9 | (blank row) | dropped | D16 |  |  |
| Productos!10 | Limón prueba | transformed | D13, D19 | brand: ∅ → Marca E<br>category: Base → staple<br>unit: pza → piece<br>basis: 1 pza → 1.0 piece<br>source: Genérico (jugo) → generic (jugo)<br>piece_weight_g: ∅ → 60 |  |
| Productos!11 | Pastel prueba | transformed | D12 | category: Ocasional → occasional<br>basis: 100 g → 100.0 g<br>source: Estimado → estimated |  |

## Target sets (Registro, Dieta)

| Row | Subject | Action | Defects | Changes | Decisions |
|---|---|---|---|---|---|
| Dieta (Meta columns) from 2026-08-13 | target set | transformed | D5 | cardio: 2500 kcal, 170 g → 2500 kcal, 170 g, max 200, fat min 56 g<br>rest: 2200 kcal, 170 g → 2200 kcal, 170 g, max 192, fat min 49 g<br>strength: 2600 kcal, 170 g → 2600 kcal, 170 g, max 200, fat min 58 g |  |
| Dieta (Meta columns) from 2026-08-16 | target set | transformed | D5 | cardio: 2400 kcal, 170 g → 2400 kcal, 170 g, max 200, fat min 53 g<br>rest: 2200 kcal, 170 g → 2200 kcal, 170 g, max 192, fat min 49 g<br>strength: 2500 kcal, 170 g → 2500 kcal, 170 g, max 200, fat min 56 g<br>strength_cardio: 2600 kcal, 175 g → 2600 kcal, 175 g, max 200, fat min 58 g |  |

## Days (Registro, Dieta)

| Row | Subject | Action | Defects | Changes | Decisions |
|---|---|---|---|---|---|
| Dieta!2 | 2026-08-13 | transformed | D7, D9 | actual_type: Cardio → cardio |  |
| Dieta!3 | 2026-08-14 | transformed | D7, D9 | actual_type: Fuerza → strength |  |
| Dieta!4 | 2026-08-15 | transformed | D7, D9, D4 | actual_type: Descanso → rest<br>flags: ∅ → atypical |  |
| Dieta!5 | 2026-08-16 | transformed | D7, D9 | actual_type: Fuerza → strength |  |
| Dieta!6 | 2026-08-17 | transformed | D7, D9 | actual_type: Cardio → cardio |  |
| Dieta!7 | 2026-08-18 | transformed | D7, D9 | actual_type: Fuerza+Cardio → strength_cardio |  |

## Body measurements (Registro, Composición Corporal)

| Row | Subject | Action | Defects | Changes | Decisions |
|---|---|---|---|---|---|
| Composición Corporal!2 | 2026-08-13 | transformed | D15 | condition: Ayunas post-baño → morning, after the bathroom |  |
| Composición Corporal!3 | 2026-08-14 | transformed | D15 | condition: Ayunas post-baño, con resfriado → morning, after the bathroom |  |
| Composición Corporal!4 | 2026-08-15 | dropped | D4 |  |  |
| Composición Corporal!5 | 2026-08-16 | transformed | D15, D18 | condition: Ayunas post-baño (otra superficie) → morning, after the bathroom, another floor<br>measurements: 1 → 2 |  |
| Composición Corporal!6 | 2026-08-17 | transformed | D15 | condition: Ayunas post-baño → morning, after the bathroom |  |

## Recount (Despensa, Inventario; R4.7)

The sheet column is a reminder, never a value (D10). Opening balances are in the product's unit, as sold.

| Product | Unit | Sheet | Count | Opening balance | Status |
|---|---|---|---|---|---|
| Leche prueba | ml | 2000 ml (2 cartones) | 1 package | 1000 | counted |
| Huevo prueba | piece | 12 pza (12 piezas) | 10 piece | 10 | counted |
| Camarón prueba Marca B | g | 0 g (Se acabó) |  | 0 | blank: zero |
| Tilapia prueba | g |  | 400 g | 400 | counted |
| Gelatina prueba | g |  |  | 0 | blank: zero |
| Gelatina leche prueba | g |  |  | 0 | blank: zero |
| Pan prueba | g | 300 g (Medio paquete); 610 g (Paquete cerrado) | 0 g | 0 | counted |
| Limón prueba | piece |  |  | 0 | blank: zero |
| Pastel prueba | g | 0 g |  | 0 | blank: zero |

Inventario rows that name no imported product (not imported, D10): Arroz prueba
