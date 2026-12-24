import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
}

// Pure Kotlin: no Android and no runtime dependency, so the shared vectors run on the JVM.
kotlin {
    explicitApi()
    compilerOptions {
        jvmTarget = JvmTarget.JVM_17
        allWarningsAsErrors = true
    }
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

dependencies {
    testImplementation(libs.serialization.json)
    testImplementation(libs.junit.jupiter)
    testRuntimeOnly(libs.junit.launcher)
}

val vectors = rootDir.resolve("../test_vectors")

tasks.test {
    useJUnitPlatform()
    inputs.files(fileTree(vectors) { include("*.json") }).withPathSensitivity(PathSensitivity.RELATIVE)
    systemProperty("vectors", vectors.path)
    testLogging { events("failed", "skipped") }
    afterSuite(
        KotlinClosure2<TestDescriptor, TestResult, Unit>({ suite, result ->
            if (suite.parent == null) {
                println("${result.testCount} tests, ${result.failedTestCount} failed, ${result.skippedTestCount} skipped")
            }
        }),
    )
}
