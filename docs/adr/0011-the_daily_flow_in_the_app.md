# ADR 0011 — The daily flow lives in the app

**Status:** direction, order and split accepted by the user on 2026-12-26. Amends ADR 0001, where
the user's Claude client was the way in, and the scope of ADR 0009.

## Context

The app logs, weighs and trains, but planning the week, editing a plan and counting the pantry still
needed the chat. The user wants every day to happen in the app, and claude.ai only for analysis.
A model called by the system is paid per use, apart from any Claude plan (ADR 0010), and the goal is
under 10 USD a month in total. Most planned meals repeat combinations accepted before, breakfast
above all, so most of a week needs no model.

## Decision

1. **Everyday work gets a screen**, not a chat inside the app. The chat's tools stay and work on the
   same data.
2. **Code does the heavy part of planning**: it chooses among meals accepted before, builds others
   from the pantry, solves the amounts and writes the shopping list. It works without a model.
3. **A model only interprets or suggests**, when the user taps for it: a free note becomes rules, and
   a new combination is proposed when no option is liked. It names products of the catalog and never
   gives an amount (rule 1). The user checks both.
4. **Claude Haiku 5.5**, with the least context that does the job, under the monthly limit the server
   already keeps. A larger model needs a measured reason.
5. **What calls a model is marked** with one colour and one icon, used for nothing else.

## Alternatives

- **A chat inside the app**: open-ended, but it sends the whole context on every turn, it is the
  dearest option, and it asks the user to write what a tap can say.
- **A model that plans the whole week**: more variety, at more cost, and every amount would still have
  to be computed again by code.
- **Staying in the chat**: no cost per use, and it is what the user asked to leave.

## Consequences

- The cost has to be measured once the week of meals is built; it is expected to be cents a month.
- Plans are as varied as what was accepted before, plus what the pantry allows. If that is too
  little, the suggestion of a model is the way out, not the default.
- Changing exercises, reviews and targets stay in analysis with Claude.
