# Android client

Increment 3. Today it holds only `domain`: the rules the phone has to apply offline (units, the
day's total, the weight trend, training loads and progression), in Kotlin with no Android and no
runtime dependency. They are a second implementation of the specification in `../test_vectors`
(ADR 0002), written from the requirements and checked against the same cases as the backend.

    docker compose run --rm android              # from the repository root: build and test

- `gradle/libs.versions.toml` pins exact versions, each at least seven days old when pinned
  (ADR 0006). `gradle/verification-metadata.xml` holds the checksum of every artifact, and Gradle
  refuses one that is missing or differs. After changing a version, regenerate it and review the
  diff (without the refresh, artifacts read from the cache can be left out and CI fails):

      docker compose run --rm android ./gradlew --no-daemon --refresh-dependencies --write-verification-metadata sha256 test

- The tests list the suites left to the server. A new suite fails them until it is implemented or
  added to that list.
