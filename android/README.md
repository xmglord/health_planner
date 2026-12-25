# Android client

The app for what happens every day: see the plan, weigh in, confirm a meal, add food, close the
day, look at the week. It works without a connection and calls no model (ADR 0009, requirements §9).

| Path | Content |
|---|---|
| `domain/` | The rules the phone applies offline, in pure Kotlin: a second implementation of `../test_vectors` (ADR 0002) |
| `app/` | The app. `api`: the server's contract and calls. `auth`: the sign-in. `data`: the cached snapshot, the outbox and what is shown before the server answers. `ui`: the screens |
| `contract/` | What the server sends and the app writes, committed and tested from both sides |

## Build and test

Everything runs in a container; the host needs only Docker.

    docker compose run --rm android       # from the repository root: tests and lint
    sh scripts/phone_e2e.sh               # the app's code against the real server

The screen tests leave their pictures in `app/build/screens`:

    docker compose run --rm android ./gradlew --no-daemon :app:recordRoborazziDebug

To use it as a person does, on an emulated phone against a test server with invented data (needs
`/dev/kvm`; the first time it builds a 12 GB image):

    sh scripts/emulator.sh start
    docker exec hp-emulator phone see     # and tap, type, swipe, shot, offline

**After changing the contract**, on either side, in this order, and review the diff:

    docker compose run --rm -e UPDATE_CONTRACT=1 dev pytest -p no:cacheprovider tests/test_phone_api.py -k committed
    docker compose run --rm -e UPDATE_CONTRACT=1 android ./gradlew --no-daemon :app:testDebugUnitTest --tests '*ContractTest*requests*'
    docker compose run --rm -e UPDATE_CONTRACT=1 dev pytest -p no:cacheprovider tests/test_phone_api.py -k own_requests

**After changing a version** in `gradle/libs.versions.toml` (at least seven days old, ADR 0006),
regenerate the checksums and review the diff. Without the refresh, artifacts read from the cache
can be left out and CI fails:

    docker compose run --rm android ./gradlew --no-daemon --refresh-dependencies --write-verification-metadata sha256 check :app:recordRoborazziDebug :app:assembleRelease

The tests of `domain` list the suites left to the server. A new suite fails them until it is
implemented or added to that list.

## Sign and install

The key is the owner's and never enters the repository. Losing it means uninstalling and
installing with a new one; the data is on the server.

1. Create it once, with a password from the password manager, and keep a copy outside this machine:

       mkdir -p "$HOME/keys"
       docker compose run --rm -v "$HOME/keys:/keys" android keytool -genkeypair \
         -keystore /keys/health_planner.keystore -alias health_planner \
         -keyalg EC -groupname secp256r1 -validity 10000 -dname "CN=Health Planner"

2. Raise `versionCode` and `versionName` in `app/build.gradle.kts`: the name is what the account
   screen shows, and the only way to tell on the phone which build it runs. Then build. The
   password is typed, not written in the command:

       read -rs HP_KEYSTORE_PASSWORD && export HP_KEYSTORE_PASSWORD
       docker compose run --rm -v "$HOME/keys:/keys:ro" -e HP_KEYSTORE=/keys/health_planner.keystore \
         -e HP_KEYSTORE_PASSWORD android ./gradlew --no-daemon :app:assembleRelease

3. Tell the server which certificate to trust; until then it has no phone client. The value is the
   `SHA256:` line of `keytool -list -v` on the keystore:

       sh scripts/fly.sh secrets set ANDROID_CERT_SHA256=AA:BB:...

4. Copy `app/build/outputs/apk/release/app-release.apk` to the phone and open it.
