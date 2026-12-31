import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application) // brings Kotlin with it since AGP 9
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.ksp)
    alias(libs.plugins.roborazzi)
}

// -PserverHost=... points a build at another server; the sign-in's App Link uses the same host.
val serverHost = providers.gradleProperty("serverHost").getOrElse("health.xmglord.com")

android {
    namespace = "com.xmglord.healthplanner"
    compileSdk {
        version = release(37) { minorApiLevel = 1 }
    }
    buildToolsVersion = "37.0.0" // the one in the image

    defaultConfig {
        applicationId = "com.xmglord.healthplanner"
        minSdk = 34
        targetSdk = 37
        versionCode = 19
        versionName = "0.12.0"
        buildConfigField("String", "SERVER", "\"https://$serverHost\"")
        manifestPlaceholders["serverHost"] = serverHost
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    signingConfigs {
        // The key never lives in the repository. Without these variables only debug builds exist.
        val store = providers.environmentVariable("HP_KEYSTORE").orNull
        if (store != null) {
            create("owner") {
                storeFile = file(store)
                storePassword = providers.environmentVariable("HP_KEYSTORE_PASSWORD").get()
                keyAlias = "health_planner"
                keyPassword = providers.environmentVariable("HP_KEYSTORE_PASSWORD").get()
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.findByName("owner")
        }
        // The app against the test server, for the emulator (scripts/emulator.sh). It exists only when
        // asked for, so no other build carries its session or its plain connection.
        if (providers.gradleProperty("trial").isPresent) {
            create("trial") {
                initWith(getByName("debug"))
                matchingFallbacks += "debug"
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions.unitTests.isIncludeAndroidResources = true

    lint {
        warningsAsErrors = true
        // New versions are adopted on purpose, seven days after they come out (ADR 0006).
        disable += listOf("GradleDependency", "NewerVersionAvailable", "AndroidGradlePluginVersion", "OldTargetApi")
    }
}

kotlin {
    compilerOptions {
        jvmTarget = JvmTarget.JVM_17
        allWarningsAsErrors = true
    }
}

ksp {
    arg("room.schemaLocation", "$projectDir/schemas")
}

dependencies {
    implementation(project(":domain"))
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.material3)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.runtime.compose)
    implementation(libs.lifecycle.viewmodel.compose)
    implementation(libs.serialization.json)
    implementation(libs.coroutines.android)
    implementation(libs.ktor.client.core)
    implementation(libs.ktor.client.android)
    implementation(libs.room.runtime)
    implementation(libs.room.ktx)
    ksp(libs.room.compiler)
    implementation(libs.work.runtime)
    implementation(libs.browser)

    testImplementation(platform(libs.compose.bom))
    testImplementation(libs.junit4)
    testImplementation(libs.robolectric)
    testImplementation(libs.androidx.test.core)
    testImplementation(libs.coroutines.test)
    testImplementation(libs.ktor.client.mock)
    testImplementation(libs.work.testing)
    testImplementation(libs.compose.test)
    debugImplementation(libs.compose.test.manifest)
    testImplementation(libs.roborazzi)
}

val contract = rootDir.resolve("contract")

tasks.withType<Test>().configureEach {
    inputs.files(fileTree(contract)).withPathSensitivity(PathSensitivity.RELATIVE)
    systemProperty("contract", contract.path)
    systemProperty("robolectric.graphicsMode", "NATIVE")
    systemProperty("robolectric.pixelCopyRenderMode", "hardware")
    providers.environmentVariable("UPDATE_CONTRACT").orNull?.let { systemProperty("updateContract", it) }
    maxHeapSize = "1536m"
    // Robolectric keeps its Android images in ~/.m2: with this they are downloaded once and cached.
    providers.environmentVariable("HOME").orNull?.let { systemProperty("user.home", it) }
}
