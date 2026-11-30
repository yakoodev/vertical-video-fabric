# Auto-posting to YouTube and TikTok: how others do it, and what fits us (30.11.2026)

## Key points

1. **YouTube's official API is now simpler than cookies.**
   - Since 02.11.2026, uploads from unverified API projects are **no longer forced to private** ([revision history](https://developers.google.com/youtube/v3/revision_history)).
   - An upload costs 1 unit from a separate quota bucket, up to 100 calls a day ([videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert)).
   - Move the OAuth app to "In production" (no Google verification needed for personal use, ≤100 users). The refresh token then stops expiring after 7 days.
   - Brand channels: one token per channel, picked in the consent window.
2. **Why YouTube cookies die (hypothesis).**
   - Since 25.05.2026, Chrome 146+ on Windows binds Google sign-in to a TPM key by default: DBSC ([Workspace Updates](https://workspaceupdates.googleblog.com/2026/05/prevent-account-takeovers-with-DBSC-now-generally-available-in-the-Chrome-browser-for-Windows.html?m=1), [Chrome docs](https://developer.chrome.com/docs/web-platform/device-bound-session-credentials)).
   - Short-lived cookies can't be refreshed without that key. That fits "died ~30 minutes after import".
   - Also suspected: one session used from two places at once (the owner in Georgia + us via an Armenian datacenter IP).
3. **Official TikTok auto-posting is effectively closed to us.**
   - Unaudited apps post private-only.
   - The audit rules name "a utility tool to upload content to accounts you or your team manage" as unacceptable ([guidelines](https://developers.tiktok.com/doc/content-sharing-guidelines)).
   - What's realistic: **Upload to inbox** (`video.upload`). The service drops a draft into the app and the owner taps "Publish" on the phone.
   - Limits on that path: ≤5 drafts a day, a draft lives 24 h. Whether app review is needed for `video.upload` must be checked in the developer console.
4. **No evidence that TikTok cuts reach for web/API uploads.**
   - All we found is forum anecdotes and proxy sellers' marketing.
   - Our own data (docs/research/owl-web-upload.md): a fresh-cookie upload got 424 views. The zeros started once the session aged and the analytics collector began hitting the account from a datacenter IP.
5. **If we stay on the browser:**
   - Sign in fresh inside the service's own browser (persistent Chromium profile, through the account's proxy) instead of exporting the owner's Chrome session.
   - One sticky IP per account.
   - The real UA of the browser actually doing the work.
   - TikTok: write rotated cookies/msToken back.
   - Fewer stray logins (cut down the Studio collector).

## Tools

| Tool | Notes |
|---|---|
| [porjo/youtubeuploader](https://github.com/porjo/youtubeuploader) (Go, 897★) | Official API with a token file |
| [dreammis/social-auto-upload](https://github.com/dreammis/social-auto-upload) (17.1k★) | Browser + storage_state. Chose the browser because of the old private-only rule; anti-pattern: signs in from one IP, uploads through another |
| [LuanRT/YouTube.js](https://github.com/LuanRT/YouTube.js) | Our current path, works on cookies |
| [makiisthenes/TiktokAutoUploader](https://github.com/makiisthenes/TiktokAutoUploader) | Our current TikTok uploader. Web API + signatures in a browser page, sessionid, a proxy per account |
| [wkaisertexas/tiktok-uploader](https://github.com/wkaisertexas/tiktok-uploader) | Playwright + sessionid; "not fool proof" |
| [gitroomhq/postiz-app](https://github.com/gitroomhq/postiz-app) (42.7k★) | Official APIs only; TikTok stays private until audited |

## Token details

- **Google:**
  - In "Testing" mode the refresh token lives 7 days.
  - In production it dies after 6 months unused, on revoke, or past 100 tokens per client+account (the oldest goes quietly).
  - Tokens issued in Testing must be reissued after the switch.
  - Anecdote: a verified app's tokens were revoked every 2–4 days ([thread](https://discuss.google.dev/t/refresh-tokens-revoked-every-2-4-days-in-verified-production-app-youtube-data-api-business-profile-api-invalid-grant-no-error-subtype/380588)). So: a "token dead" alert plus a reconnect button.
- **TikTok:**
  - The access token lives 2 h, the refresh token 180 days.
  - Each refresh issues a new refresh token and the old one dies. Store it atomically.
  - 6 requests/min per token; a daily per-author post limit.

## Recommendations in order

1. **YouTube → official Data API** (1–2 days).
   - OAuth "In production" without verification; the owner consents once per channel.
   - Upload via videos.insert (privacyStatus, containsSyntheticMedia).
   - Analytics via the YouTube Analytics API.
   - youtubei.js stays as the fallback.
   - Do one test upload first: the rule is fresh.
2. **TikTok → "Upload to inbox"** as an option (2–4 days + app review on the owner's side).
3. **Session fix while we stay on cookies** (1–2 days):
   - sign in inside the service's browser through the account's proxy (remote screen / noVNC);
   - a sticky IP per account;
   - the real UA;
   - TikTok cookie write-back;
   - fewer stray logins.
4. **Full TikTok auto-posting from an Android phone** (a lot of work; plan in docs/research/phone-posting.md).
5. **An honest A/B test of TikTok reach**: phone vs inbox+phone vs web with a fresh session. Compare For You share after 12–24 h.

**Confidence.** Confirmed by documentation: YouTube quota and the 02.11 change, token rules, TikTok audit rules, DBSC. Not confirmed: that DBSC is our cause, that inbox upload works without review, anything about proxies/warming/suppression.
