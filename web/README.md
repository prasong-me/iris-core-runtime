# IRIS Runtime Web Console

Static operator UI for the IRIS Core Runtime API.

## GitHub Pages

The repository workflow at `.github/workflows/pages.yml` publishes this directory to GitHub Pages after the Python compile and test gates pass.

Expected site URL: https://prasong-me.github.io/iris-core-runtime/

## Use

1. Open the site. The tool catalog renders from `tools.json` before any connection is made, so the page is never empty.
2. Enter the deployed runtime API HTTPS origin to resolve the MCP endpoint.
3. Run the health check, then read scope state or submit a dispatch.
4. Enter the operator Bearer token in the password field only for operator calls. MCP clients authorize through OAuth and never receive it.
5. Read `guide.html` for the mobile setup path: which AI apps can hold a remote MCP connector, how to add one, and how each tool is meant to be called.

## Usage guide

`guide.html` is the operator-facing manual for connecting from a phone. It covers the endpoint values, the platform matrix (Claude, Perplexity, Gemini, ChatGPT), the OAuth consent steps, the tool list, the security model, and known limitations. Keep it in sync with the deployed behaviour when the auth flow changes.

## Tool catalog

`tools.json` is generated from `iris_core_runtime/tools.py`:

```
python -m iris_core_runtime.tools > web/tools.json
```

`tests/test_tools.py` fails if the published copy drifts from the server registry, so regenerate it whenever a tool changes.

The UI does not store the API token in local storage, cookies, or source files. The token remains in the current browser page memory and is sent only as an Authorization header to the configured HTTPS API origin.

## CORS

The API permits the GitHub Pages origin by default. Set `IRIS_CORS_ORIGINS` to a comma-separated list of exact origins if the site uses a custom domain. Do not use a wildcard origin.


## iOS entry paths (independent; no new backend)

The existing [mobile command entry](https://prasong-me.github.io/iris-core-runtime/command.html#actions) opens the existing Actions console section. Use its navigation copy/share control to pass **only this fixed public URL** (never a session query, credential, scope, receipt, or command). A receiver still signs into the existing target as required; opening the URL doesn't dispatch work. Independent paths may operate concurrently and pass only authorized result metadata.

| Platform | Correct order and result |
|---|---|
| Safari / Home Screen web app | Open the HTTPS page → Safari Share → Add to Home Screen → Open as Web App → open Actions UI. This uses the existing manifest and static-only service worker, not a development-signed native app. |
| Shortcuts / ordinary Siri | On the device create an eligible named Shortcut using URL `https://prasong-me.github.io/iris-core-runtime/command.html#actions` → Open URLs → save → invoke by name with Siri → Safari shows existing Actions UI → choose and authorize any workflow separately. Nothing is installed or run by this source change. |
| Run JavaScript on Webpage | In Shortcuts enable Allow Running Scripts → create a Shortcut accepting the active Safari webpage in the Share Sheet → open the desired Safari page (also supported Safari view/authentication sessions per Apple) → Share Sheet → explicitly run the approved script → return its intended result using `completion(...)` → pass authorized metadata/file into its own owner route if configured. Plain Siri or opening a URL is not an active webpage input. Do not extract passwords, tokens, session data or raw private output. |
| Native App Intents / Siri | Existing eligible signed native app required → configure App Intent/App Shortcut and input contract in app target → install and enable via legitimate distribution → invoke installed intent/shortcut with valid input → return its scoped result. Research IntentFile snippets are not installed native features. |
| WKWebView / Safari Web Extension | Native host app embeds WKWebView; evaluate JS only in its actual frame/content world. For Safari extension, install containing app/extension → enable per-site permission → run in that website's context. The ordinary Pages app cannot supply a native entitlement or use an unrelated app session. |
| Developer Mode / Web Inspector | Only when development-signed testing is required: configure Xcode and valid signing → pair supported device → user enables Developer Mode on device → install/run → configure capability. Web Inspector: enable on device, pair/connect with Mac, inspect actual Safari/Home Screen/inspectable WKWebView context. Debug tools are not a runtime or a way to export credentials. |

Official sources: [Apple open as web app](https://support.apple.com/guide/iphone/open-as-web-app-iphea86e5236/27/ios/27), [Open URLs action](https://support.apple.com/en-asia/guide/shortcuts/apdaf74d75a5/ios), [Siri and Shortcuts](https://support.apple.com/guide/shortcuts/run-shortcuts-with-siri-apd07c25bb38/ios), [Run JavaScript on Webpage](https://support.apple.com/guide/shortcuts/intro-to-the-run-javascript-on-webpage-action-apd218e2187d/10.0/ios/27), [App Intents](https://developer.apple.com/documentation/appintents/getting-started-with-the-app-intents-framework), [WKWebView](https://developer.apple.com/documentation/webkit/wkwebview), [Safari extension permissions](https://developer.apple.com/documentation/safariservices/managing-safari-web-extension-permissions), [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device), [Web Inspector](https://developer.apple.com/documentation/safari-developer-tools/inspecting-ios), [Web Share standard](https://www.w3.org/TR/web-share/), [WebKit user activation](https://webkit.org/blog/13862/the-user-activation-api/). This release exposes the actual HTTPS navigation and feature-detected Web Share; physical iOS, Shortcut/Siri invocation, extensions and signed native app execution remain untested here. Existing local receipt import still checks format only; user-initiated Actions resume is needed for actual owner readback.

Native context checked separately: [LoopController App](https://github.com/prasong-me/LoopController/blob/078c499f830093f24b68fc1479816aedc49a14ad/LoopController/App/LoopControllerApp.swift) is a SwiftUI `ContentView` host, with a [network-extension manager](https://github.com/prasong-me/LoopController/blob/078c499f830093f24b68fc1479816aedc49a14ad/LoopController/Controller/VPNManager.swift) and [packet tunnel provider](https://github.com/prasong-me/LoopController/blob/078c499f830093f24b68fc1479816aedc49a14ad/LoopControllerPacketTunnel/PacketTunnelProvider.swift). At that commit the nine tracked Swift files contain no App Intents/App Shortcuts/WKWebView/SafariServices references. Its README describes an incomplete network foundation and Xcode/signing/Network Extension requirements; it is not the IRIS web/mobile console or an operational IRIS Shortcut. No network project or entitlement was modified.


### Source authority drawers (distinct, not interchangeable)

- Apple Support user guides describe visible device controls and actual action preconditions: [Safari webpage input and completion](https://support.apple.com/guide/shortcuts/intro-to-the-run-javascript-on-webpage-action-apd218e2187d/10.0/ios/27).
- Developer API documentation defines the app-specific interfaces: [SwiftUI App](https://developer.apple.com/documentation/swiftui/app), [WKWebView JavaScript/frame/content world](https://developer.apple.com/documentation/webkit/wkwebview/evaluatejavascript%28_%3Ain%3Acontentworld%3A%29), [App Intents](https://developer.apple.com/documentation/appintents/getting-started-with-the-app-intents-framework).
- WebKit source and release notes give engine implementation and shipped behavior: [WebKit engineering/source](https://docs.webkit.org/), [Home Screen behavior and Safari 26](https://webkit.org/blog/17333/), [Web Share APIs](https://webkit.org/blog/8718/new-webkit-features-in-safari-12-1/). WebKit Linux builds are not the physical iOS Safari environment.
- Swift language and open source are not Apple's native app entitlement or simulator: [Swift language reference](https://www.swift.org/documentation/tspl/), [Swift source repositories](https://www.swift.org/documentation/source-code/).
- Apple Platform Security governs access: [Keychain data protection](https://support.apple.com/en-sg/guide/security/secb0694df1a/web) explains per-process access groups; do not copy credential material or treat Safari, native app, AI and cloud identities as interchangeable.
- Apple app signing and device distribution: [development provisioning](https://developer.apple.com/help/account/provisioning-profiles/create-a-development-provisioning-profile/), [registered development devices](https://developer.apple.com/documentation/xcode/distributing-apps-to-your-development-devices), [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device).
- WWDC developer education demonstrates platform interaction, not deployment: [App Intents WWDC25](https://developer.apple.com/videos/play/wwdc2025/244/), [Shortcuts/Spotlight WWDC25](https://developer.apple.com/videos/play/wwdc2025/260/), [Developer Mode WWDC22](https://developer.apple.com/videos/play/wwdc2022/110344/).
