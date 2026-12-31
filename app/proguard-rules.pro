# Keep JS bridge methods invoked from WebView JavaScript
-keepattributes JavascriptInterface,AnnotationDefault
-keep class com.feurtube.app.web.FeurTubeJsBridge {
    @android.webkit.JavascriptInterface <methods>;
}
-keepclassmembers class com.feurtube.app.web.FeurTubeJsBridge {
    @android.webkit.JavascriptInterface <methods>;
}

# Keep foreground service class
-keep class com.feurtube.app.service.BackgroundPlaybackService { *; }
