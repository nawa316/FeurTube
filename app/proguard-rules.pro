# Keep JS bridge methods invoked from WebView JavaScript
-keepclassmembers class com.feurtube.app.web.FeurTubeJsBridge {
    @android.webkit.JavascriptInterface <methods>;
}
