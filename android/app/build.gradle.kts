plugins {
    id("com.android.application")
}

android {
    namespace = "dev.localsend.easytier.app"
    compileSdk = 35
    buildToolsVersion = "35.0.0"
    ndkVersion = "27.2.12479018"

    defaultConfig {
        applicationId = "dev.localsend.easytier.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        ndk { abiFilters += "arm64-v8a" }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    val store = System.getenv("RELEASE_KEYSTORE_PATH")?.takeIf { it.isNotBlank() }?.let { file(it) }
    val storePass = System.getenv("RELEASE_KEYSTORE_PASSWORD")
    val alias = System.getenv("RELEASE_KEY_ALIAS")
    val keyPass = System.getenv("RELEASE_KEY_PASSWORD")
    val releaseSigning = if (store?.isFile == true && !storePass.isNullOrBlank() &&
        !alias.isNullOrBlank() && !keyPass.isNullOrBlank()
    ) {
        signingConfigs.create("release") {
            storeFile = store
            storePassword = storePass
            keyAlias = alias
            keyPassword = keyPass
        }
    } else null

    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
            signingConfig = releaseSigning
        }
    }

    // Cargo already strips the release library. Preserve its bytes for APK verification.
    packaging { jniLibs.keepDebugSymbols += "**/liblocalsend_easytier_core.so" }
}

val core = file("src/main/jniLibs/arm64-v8a/liblocalsend_easytier_core.so")
tasks.named("preBuild") {
    doFirst {
        check(core.isFile && core.length() > 0) { "Build and stage the arm64 Rust library first" }
    }
}
