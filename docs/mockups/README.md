# Screens and mock-ups

One place for what the app looks like and what is being designed. Open `index.html` in a browser;
the same files are published as one private artifact for the user to try on the phone. The pages are
in Spanish, like the app. **Every name and figure in them is invented.**

- `screens/` — the app as it is, taken by its own tests from the synthetic catalog.
- `*.html` — tappable mock-ups. `index.html` lists each one with its state: to approve, approved,
  or already in the app. `app.css` is what the newer ones share.

## Keeping it true

A screen that changes is updated here in the same commit:

1. Agree on the mock-up before building, and move it between the groups of `index.html`.
2. After building, take the screens again and copy them:

       docker compose run --rm -T android ./gradlew --no-daemon :app:testDebugUnitTest -Proborazzi.test.record=true
       python3 scripts/update_screens.py

3. Publish the folder again. Delete a mock-up that another one replaced; git keeps it.
