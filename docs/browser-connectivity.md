# Railway browser connectivity · 23 December 2026

Relay production deployment `ac09086e-088a-4254-86b0-8bac24e4327c`, Southeast Asia, 13:12 UTC / 18:42 IST. Chromium 159.0.8154.6 ran as the isolated desktop user with temporary profiles. No account credentials or saved sessions were used. No settings changed.

## Evidence

| Destination | Earlier HTTP client | Chromium navigation | Observations |
|---|---:|---|---|
| Google | 200 | 200 | Graphical viewer rules, QUIC, 34 successful resource responses |
| Instagram login | 429 | 429 | Graphical viewer rules, QUIC, no Retry-After, no subresources, no blocked requests |
| Example.com | 200 | 200 | Baseline, TLS 1.3 |
| Wikipedia | 403 | 200 | Page title Wikipedia, four resource responses |
| Vacheron Constantin | 403 | 302 → 200 | Watch homepage rendered, 84 resource responses |
| TAG Heuer | 403 | 302 → 403 | Access Denied for /sg/en/ at 13:12:38 UTC. Reference #18.539e3617.1798031558.5c8a6ad1 |

The last four checks used Relay's headless Chromium launcher outside the embedded viewer. The viewer excludes those four domains. The action agent is independently restricted to Instagram and stops for authentication. Test controls is an offline preview. Network access and product permissions are different checks.

These samples show working name resolution, outbound connections and encrypted HTTP. They cannot isolate the reason a site applies a policy. The earlier HTTP and browser checks differ in client and time. No account-specific diagnosis or IP-wide ban can be inferred.

## Recommended handling

1. Stop automatic retries for the Instagram login page. Keep 429 distinct from a disconnected browser. Honor [Retry-After](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Retry-After) when present. If absent, a shared cooldown with a manual follow-up check is preferable to retries for each account. Do not promise a reset time.
2. For supported business accounts, use Connect with Meta. If the refusal persists, ask the provider to review the timestamps and endpoint.
3. Treat TAG Heuer's [403](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status/403) as an explicit refusal. Supply the reference above to site support or use approved media sources. Do not loop on the same URL.
4. Label diagnostic results by client, HTTP status, final host, request stage and timestamp. Avoid storing cookies, full headers or credentials.

The one-off diagnostic is in `scripts/browser_connectivity.py`. It mirrors the viewer rules in the tested revision. It is not installed as a recurring check. Recheck those rules against relay/desktop.py before reusing it. Do not rerun it while rate limited.
