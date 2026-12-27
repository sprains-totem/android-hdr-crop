plugins {
    kotlin("jvm") version "2.0.21"
}

kotlin {
    jvmToolchain(17)
}

// In a multi-project build, repositories are supplied by the root settings.
if (project == rootProject) {
    repositories {
        mavenCentral()
    }
}

dependencies {
    testImplementation("org.testng:testng:7.10.2")
}

tasks.test {
    useTestNG()
}
