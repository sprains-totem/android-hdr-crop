// Run the app's platform-independent tests on a host without the Android SDK.
// The Android plugin still owns the full source set and the real debug build.
plugins {
    alias(libs.plugins.kotlin.jvm)
}

kotlin {
    jvmToolchain(17)
    sourceSets.main {
        kotlin.srcDir("../app/src/main/kotlin")
        kotlin.include("**/AuditStore.kt", "**/McpConfigExporter.kt",
                       "**/ShizukuBridge.kt", "**/TunnelProvider.kt")
    }
    sourceSets.test {
        kotlin.srcDir("../app/src/test/kotlin")
    }
}

dependencies {
    implementation(project(":core"))
    testImplementation(libs.testng)
}

tasks.test {
    useTestNG()
}
