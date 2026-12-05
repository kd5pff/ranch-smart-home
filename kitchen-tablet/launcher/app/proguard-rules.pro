# R8 / ProGuard rules for Ranch Launcher release builds.
# JSON is parsed with org.json and string keys in RanchRepository; keep
# app data models and parsers so minify cannot rename or strip them.

-keepattributes *Annotation*, Signature, InnerClasses, EnclosingMethod, Exceptions

# Android framework JSON
-keep class org.json.** { *; }
-dontwarn org.json.**

# App entry points (also kept via the manifest)
-keep class com.ranch.launcher.RanchApp { *; }
-keep class com.ranch.launcher.MainActivity { *; }
-keep class com.ranch.launcher.LauncherViewModel { *; }
-keep class com.ranch.launcher.LauncherUiState { *; }
-keep class com.ranch.launcher.BuildConfig { *; }

# Data models and HTTP/JSON parsers (no reflection, but keep members safe)
-keep class com.ranch.launcher.data.** { *; }
-keepclassmembers class com.ranch.launcher.data.** { *; }

# Compose
-dontwarn androidx.compose.**
-keep class androidx.compose.runtime.** { *; }

# Coroutines
-keepnames class kotlinx.coroutines.internal.MainDispatcherFactory {}
-keepnames class kotlinx.coroutines.CoroutineExceptionHandler {}
-keepclassmembers class kotlinx.coroutines.** {
    volatile <fields>;
}

# kotlinx-coroutines-android registers Dispatchers.Main via ServiceLoader.
# Stripping META-INF/services or renaming these classes crashes the app on start.
-keep class kotlinx.coroutines.android.AndroidDispatcherFactory { *; }
-keep class kotlinx.coroutines.android.AndroidExceptionPreHandler { *; }
-keep class kotlinx.coroutines.internal.MainDispatcherFactory { *; }
-keep class kotlinx.coroutines.CoroutineExceptionHandler { *; }
-keepnames class kotlinx.coroutines.android.** { *; }
-keepclassmembers class kotlinx.coroutines.android.** { *; }

# EncryptedSharedPreferences / Tink. Do not strip service loaders.
-keep class androidx.security.crypto.** { *; }
-keep class com.google.crypto.tink.** { *; }
-keep class com.google.crypto.tink.** { *; }
-dontwarn com.google.crypto.tink.**
-keepclassmembers class * extends com.google.crypto.tink.shaded.protobuf.GeneratedMessageLite {
    <fields>;
}
-keep class com.google.crypto.tink.shaded.protobuf.** { *; }

# ServiceLoader registrations live in META-INF/services and must be kept
# in the APK (Dispatchers.Main, Tink). Do not add -assumenosideeffects
# that would drop them, and do not exclude META-INF/services in packaging.
-keepnames class kotlinx.coroutines.internal.MainDispatcherFactory
-keepnames class kotlinx.coroutines.CoroutineExceptionHandler
