# Android traffic setup

Use this only with devices, applications, and traffic you are authorized to inspect. Android settings and certificate menus vary by vendor and OS release.

1. Connect the Android device and Windows PC to the same Wi-Fi. Avoid guest networks that isolate clients.
2. Start the local app, create/select an **Android** capture session, choose a private PC IPv4 address, and start the proxy.
3. Open the connected Wi-Fi network details, edit the network, and set its proxy to **Manual**. Enter the PC address shown in the dashboard and port `8080`. Save and reconnect if required by the device.
4. To test the proxy, open a test HTTP URL in the device browser and verify a real flow appears in the selected session.
5. For HTTPS, while connected to the proxy open `http://mitm.it` in the browser and follow the Android certificate download/install flow. Alternatively, use the device's **Security / Privacy → More security settings → Encryption & credentials → Install a certificate → CA certificate** workflow; exact names differ. Review Android's warnings and install only this local test CA when authorized.
6. Generate traffic from the authorized application and inspect the dashboard. Remove the test CA and disable the Wi-Fi proxy after testing.

Installing a user CA does **not** guarantee an app will trust it. Android apps may not trust user-installed CAs depending on Android version, target SDK, Network Security Configuration, or custom trust logic. The proxy does not change app configuration, install certificates silently, bypass pinning, or weaken TLS checks. If the app rejects the certificate, ask its owner for an approved QA build or supported diagnostics.

Some Android applications use VPNs, QUIC, alternate network paths, or other protocols that may not traverse an explicitly configured HTTP proxy. Those connections may be missing or have limited metadata; do not infer successful capture when no flow is visible.

## When the app shows "TLS refused" / "TLS passthrough": getting full URLs and bodies

Only the hostname (SNI) is visible for a connection the app refuses to let the proxy open; the path, query string, headers and bodies are inside the encrypted stream, so no setting in this tool can show them. The app has to trust the proxy certificate. Three ways, from least to most effort:

1. **QA/debug build that trusts user CAs** (preferred, ask the app owner). One XML file plus one manifest attribute:

   ```xml
   <!-- res/xml/network_security_config.xml -->
   <network-security-config>
     <base-config>
       <trust-anchors>
         <certificates src="system" />
         <certificates src="user" />
       </trust-anchors>
     </base-config>
   </network-security-config>
   ```
   ```xml
   <!-- AndroidManifest.xml, inside <application> -->
   android:networkSecurityConfig="@xml/network_security_config"
   ```
   If the app also pins certificates (TrustKit, OkHttp `CertificatePinner`, Expo/React Native pinning libraries), pinning must be disabled in that build as well.

2. **Rooted emulator with the proxy CA in the system store** (no app change). Apps trust system CAs regardless of their configuration, unless they pin. Steps:
   - In Android Studio > Device Manager create a device whose system image is **Google APIs** or AOSP, **not Google Play** (Play images refuse `adb root`).
   - Start the emulator, start the proxy from the dashboard, then run:
     ```powershell
     scripts\install-ca-emulator.ps1 -ProxyHost <PC LAN IP> -ProxyPort 8080
     ```
     The script copies the proxy CA into a temporary system trust store (Android 14+ APEX layout included) and sets the emulator's HTTP proxy. It changes nothing permanently: reboot the emulator and the original store is back, so re-run it after each boot.
   - Install the app APK on the emulator (`adb install app.apk`), restart the app, and its calls appear decrypted with full URLs, headers and bodies.
   - Finish with `scripts\install-ca-emulator.ps1 -RemoveProxy`.

3. **Rooted physical device**: the same script works when `adb root` succeeds (Magisk and similar). The tool never roots or modifies a device itself.

If passthrough rows were recorded before the CA became trusted, **restart the proxy** from the dashboard: passthrough decisions are remembered only for one proxy run.
