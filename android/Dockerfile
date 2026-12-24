# Builds and tests the Android client; nothing is installed on the host (ADR 0006).
# Temurin JDK 21 (Eclipse Adoptium), pinned by digest; published 2026-12-11.
FROM eclipse-temurin:21-jdk@sha256:a23dfdaf46f0fed2a5332565fe504fc02cfe0149ca68f6a58722ab96020cf68d

# --- Android SDK: Google's command-line tools, then the platform and build tools the app compiles
# with. Installing them accepts Google's SDK licence (https://developer.android.com/studio/terms).
ENV ANDROID_HOME=/opt/android-sdk
ARG CMDLINE_TOOLS=17093898
ARG CMDLINE_TOOLS_SHA1=004febf4fc1c08a429c3a8bb9811ce5b48c69652
RUN set -e; cd /tmp; \
    curl -sSLo tools.zip "https://dl.google.com/android/repository/commandlinetools-linux-${CMDLINE_TOOLS}_latest.zip"; \
    echo "${CMDLINE_TOOLS_SHA1}  tools.zip" | sha1sum -c -; \
    jar xf tools.zip; mkdir -p "$ANDROID_HOME/cmdline-tools"; mv cmdline-tools "$ANDROID_HOME/cmdline-tools/latest"; \
    chmod +x "$ANDROID_HOME"/cmdline-tools/latest/bin/*; rm tools.zip; \
    yes | "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --licenses >/dev/null; \
    "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --install "platforms;android-37.1" "build-tools;37.0.0" >/dev/null

ENV GRADLE_USER_HOME=/gradle ANDROID_USER_HOME=/gradle/android HOME=/gradle/home
# Any user can write the Gradle home: compose runs as the host user. The debug key lives there too.
RUN mkdir -m 1777 /gradle /gradle/home /gradle/android
WORKDIR /app/android
CMD ["./gradlew", "--no-daemon", "check"]
