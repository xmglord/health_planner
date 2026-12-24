# Builds and tests the Android client's modules; nothing is installed on the host (ADR 0006).
# Temurin JDK 21 (Eclipse Adoptium), pinned by digest; published 2026-12-11.
FROM eclipse-temurin:21-jdk@sha256:a23dfdaf46f0fed2a5332565fe504fc02cfe0149ca68f6a58722ab96020cf68d
ENV GRADLE_USER_HOME=/gradle
# Any user can write the Gradle home: compose runs as the host user.
RUN mkdir -m 1777 /gradle
WORKDIR /app/android
CMD ["./gradlew", "--no-daemon", "test"]
