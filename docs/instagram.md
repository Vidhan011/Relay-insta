# Instagram pilot setup

## Unified Login

Use `META_LOGIN_METHOD=unified` and set `META_CONFIG_ID` to your Instagram Login Compatible configuration. The redirect must match the saved HTTPS Redirect URL exactly. Enter the Meta app credentials from **App settings → Basic** in the local server `.env`. A pilot can restrict authorisation to an expected handle using `META_EXPECTED_IG_USERNAME`.

Unified Login uses Facebook Login for Business and a Business Integration System User token. RELAY exchanges the code server-side, checks the token and permissions, and connects Instagram accounts returned by the assigned-accounts endpoint. The configuration must grant `instagram_basic` to connect and `instagram_content_publish` for the publishing capability. Optional insights use `instagram_manage_insights`. Keep `META_LIVE_ENABLED=0` for a connection-only test.

Sign in to the RELAY workspace using its public HTTPS URL before starting **Integrations → Connect Instagram account** so the secure session follows the redirect. Use **Test connection** after selecting the account in Meta. [Meta Unified Login setup](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started) · [Permissions](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/permissions).

## Direct Instagram Login

RELAY uses the official Instagram API with Instagram Login for Business or Creator accounts. Read Meta's [Instagram Platform guide](https://developers.facebook.com/docs/instagram-platform/), [content publishing guide](https://developers.facebook.com/docs/instagram-platform/content-publishing/) and [access levels](https://developers.facebook.com/docs/development/release/tech-providers/) before enabling the pilot.

## Configure a test deployment

1. Create or select a Meta app with the Instagram product. Configure Business Login for Instagram and add a consenting professional account that has the required app role or tester access. Complete App Review and other Meta requirements before expanding access beyond the eligible test accounts.
2. Place the API behind your HTTPS reverse proxy. Register its exact callback URI, such as `https://relay.example.com/api/v1/integrations/instagram/callback`. Use a stable `RELAY_SESSION_KEY` of at least 32 characters, a strong `RELAY_ACCESS_PASSWORD` and `RELAY_SECURE_COOKIE=1`. Configure your reverse proxy to exclude query strings from logs for OAuth and signed media routes.
3. Copy `.env.example` to `.env`. Set `META_APP_ID`, `META_APP_SECRET`, `META_REDIRECT_URI`, and `META_GRAPH_VERSION` to the values and current version configured for your app. Generate a distinct media-signing and credential encryption key with:
   ```sh
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Store the generated value as `META_TOKEN_KEY`. Keep it with your deployment secrets.
4. Set `META_PUBLIC_MEDIA_BASE` to the reachable HTTPS base that serves RELAY's dedicated `/meta-media/` route. The adapter creates short-lived signed URLs for approved JPEG files. Other files require workspace authentication. Serve the OAuth callback and public media route on HTTPS.
5. Keep insights off unless you have the approved `instagram_business_manage_insights` scope. Set `META_REQUEST_INSIGHTS=1` to request it. The default permission set is `instagram_business_basic` and `instagram_business_content_publish`.
6. Restart both services. Open **Integrations**, confirm configuration status, select **Connect Instagram account**, and complete Meta's authorisation page. Use **Test connection** to verify access. Tokens are encrypted in the database and excluded from API responses.

## Confirm a single live publication

1. On the integration screen, confirm the Meta configuration, token expiration and signed media hosting. Set `META_LIVE_ENABLED=1` in the server and worker environments for the live test and restart both.
2. Select **Live environment** in the sidebar. Create a test campaign and select one authorised account. Upload a compatible JPEG, include the required sponsorship disclosure, record usage-rights confirmation and approve the creative.
3. Where the creator-side paid partnership label is mandatory, complete that setup with the creator before confirming it in the campaign. RELAY inserts the supplied caption disclosure. The prototype records the operator's attestation for creator-side labelling.
4. Generate and approve the campaign plan. Review the scheduled publication and type `PUBLISH LIVE` to start or schedule it.
5. In the publication job, verify the returned external media identifier and attempt history. Confirm the post in the official Instagram account. Depending on permissions and data availability, published media insights may arrive later.
6. For **Unknown outcome**, check Meta for the container or post before taking any new action. The worker quarantines ambiguous publish outcomes. Disable live publishing or activate the emergency stop after the test.

Automated tests use provider mocks. A credentialed OAuth exchange, real Instagram publish and live insights read remain unverified. This pilot supports a single JPEG feed image. Reel and carousel publication, automatic rolling token renewal, creator-label verification and provider-side revocation are outside the delivered pilot. Disconnecting in RELAY removes the local credential. Manage remote access from the connected Instagram or Meta account.

## Stable JPEG hosting and failure diagnostics

`META_PUBLIC_MEDIA_BASE` serves signed JPEGs independently of `META_REDIRECT_URI`. The same media route can run behind a dedicated origin with `python -m relay.media_gateway` on loopback port 8769. Public access is limited to signed JPEG requests. Use a named tunnel or a stable host for this origin.

For private S3 or R2 hosting, install the optional dependencies with `python -m pip install -r requirements-media.txt` in the worker environment. Set `META_MEDIA_S3_BUCKET` and provide an IAM role or standard AWS credential-chain variables with `PutObject` and `GetObject` access limited to the application's bucket prefix. Set `META_MEDIA_S3_REGION` to the AWS bucket region, or use `auto` with the HTTPS S3 endpoint in `META_MEDIA_S3_ENDPOINT` for R2. An object lifecycle rule can remove old `relay/instagram/` objects. The worker stores private JPEGs by digest and signs a fresh GET at execution. The S3 settings take precedence over the HTTPS gateway. [Cloudflare R2 presigned GET reference](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)

The worker checks the public JPEG without cookies, compares its bytes to the approved asset, and refuses redirects before calling Meta. The job inspector includes sanitized Meta details, the media path with the signature omitted, and requests recorded by RELAY's own signed route. A live retry requires typing `PUBLISH LIVE` and is only offered for failed jobs with no recorded container or earlier publish request. Investigate ambiguous publish outcomes in Meta.

### Development tunnel recovery

With `cloudflared` installed, an operator can run `python -m relay.quick_media_tunnel --url-file /absolute/path/to/media-origin` and set `META_MEDIA_TUNNEL_URL_FILE` to that file in RELAY's environment. It starts a media-only gateway, checks public HTTPS before making a new origin available, and replaces a failed Quick Tunnel. The worker reads the current origin for each attempt. This supervisor does not queue or retry publications and does not change the OAuth callback. Keep the supervisor running during development. For a production media origin, use the private bucket settings above or a named Cloudflare Tunnel.
