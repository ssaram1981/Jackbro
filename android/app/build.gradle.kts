plugins {
    id("com.android.application")
}

// 앱이 열 주소: android/app-url.txt 한 줄만 고치면 됩니다.
val appUrl = rootProject.file("app-url.txt").readText().trim()
val buildNo = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

android {
    namespace = "com.jackbro.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.jackbro.app"
        minSdk = 26
        targetSdk = 35
        versionCode = buildNo
        versionName = "1.$buildNo"
        buildConfigField("String", "APP_URL", "\"$appUrl\"")
    }

    buildFeatures { buildConfig = true }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
