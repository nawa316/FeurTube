# FeurTube Privacy Notes

- **No credential collection**: Sign-in happens directly with Google inside Android WebView; FeurTube never reads, logs, proxies, or transmits your password or session cookies.
- **No third-party analytics**: FeurTube contains zero tracking SDKs, telemetry, or crash reporters.
- **On-device storage only**: All preferences, Permanent Lock state, and Unlock Timer allowance data live locally in `feurtube_prefs`.
- **Network requests**: Aside from `m.youtube.com` and Google sign-in pages, the only optional outbound call is the GitHub Releases API check when **Automatic update check** is enabled.
