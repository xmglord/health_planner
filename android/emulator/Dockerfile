# A phone to try the app on (scripts/emulator.sh), on top of the image that builds it. Needs /dev/kvm.
# Installing the system image accepts Google's SDK licence, as in ../Dockerfile.
FROM health-planner-android
RUN apt-get update && apt-get install -y --no-install-recommends python3 libasound2t64 libdbus-1-3 libgl1 \
        libnss3 libpulse0 libx11-xcb1 libxcomposite1 libxcursor1 libxdamage1 libxi6 libxkbfile1 libxtst6 \
    && rm -rf /var/lib/apt/lists/*
ENV ANDROID_USER_HOME=/phone ANDROID_AVD_HOME=/phone/avd HOME=/phone \
    PATH="/opt/android-sdk/platform-tools:/opt/android-sdk/emulator:${PATH}"
ARG SYSTEM_IMAGE="system-images;android-37.0;google_apis;x86_64"
RUN mkdir -p "$ANDROID_AVD_HOME"; \
    "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --install platform-tools emulator "$SYSTEM_IMAGE" >/dev/null \
    && echo no | "$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd -n phone -k "$SYSTEM_IMAGE" -d pixel_7
WORKDIR /phone
CMD ["emulator", "-avd", "phone", "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot", "-no-metrics", \
     "-gpu", "swiftshader_indirect", "-memory", "2048", "-cores", "2", "-camera-back", "emulated"]
