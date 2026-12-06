plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.lumix.servicetools"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.lumix.servicetools"
        minSdk = 21
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    packaging { resources.excludes += setOf("META-INF/{AL2.0,LGPL2.1}") }
}
dependencies { implementation("androidx.core:core-ktx:1.13.1") }
