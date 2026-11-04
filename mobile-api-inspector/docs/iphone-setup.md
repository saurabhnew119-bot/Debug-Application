# iOS traffic setup

Use this only with applications and traffic you are authorized to inspect.

1. Connect the iPhone/iPad and Windows PC to the same Wi-Fi. Avoid guest networks that isolate clients.
2. Start the local app, create/select a capture session, select a private PC IPv4 address, and start the proxy in the dashboard. The listener is bound to that selected private interface (not wildcard or public IP).
3. On iPhone, open **Settings → Wi-Fi → (i) beside the connected network → Configure Proxy → Manual**. Enter that PC address, port `8080`, and leave authentication off.
4. While the iPhone still uses the proxy, open `http://mitm.it` in Safari, tap the Apple/iOS option and allow the profile download. Then open **Settings → General → VPN & Device Management** (older iOS: *Profiles*), select *mitmproxy* and tap **Install**.
5. Enable full trust explicitly under **Settings → General → About → Certificate Trust Settings**.
6. Verify routing with `http://neverssl.com` and HTTPS trust with `https://example.com` in Safari. The dashboard's **iPhone Setup** wizard confirms both from real captured requests: HTTPS trust is marked *technically verified* only once an HTTPS request from the session was actually decrypted, otherwise it is shown as *user-confirmed* or *not verified*.
7. Generate traffic from the authorized app. Confirm actual request rows arrive under that session in **Live Traffic**. Rows labelled **TLS refused** mean the device/app rejected the proxy certificate for that host — usually certificate pinning when other HTTPS hosts decrypt fine.

Certificate trust is not a pinning bypass. If the app rejects the proxy CA, uses certificate pinning/custom trust, or uses a protocol/path not supported by an explicit HTTP proxy, the application may fail or its decrypted content may not be available. Do not attempt to disable those protections. Ask the application owner for an approved QA build or supported diagnostics.

After testing, stop capture, turn the iPhone's Configure Proxy setting off, and remove the test profile when it is no longer required.
