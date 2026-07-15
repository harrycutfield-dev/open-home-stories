# open-home-stories

Automated weekend open-home Stories for **@harrisoncutfield_realestate** + the Facebook Page.
Posts **Thu / Fri / Sat at 18:00 NZ** via the **Meta Graph API** — free, no Publer, no subscription.

- **Build** (Thursday 6am, on the Mac): the `open-home-stories` skill reads the weekend's `OFI -`
  calendar events, pulls each listing's reel/photos, renders a branded 1080x1920 ~14s MP4 per
  property, writes `stories/manifest.json`, and pushes both here.
- **Post** (cloud): `.github/workflows/post-stories.yml` runs Thu/Fri/Sat 18:00 NZ and posts each
  Story one by one — **reels first, photo showcases last** (IG/FB render the tray in posting order).

A Story lives 24h, so the same set goes out three days running. **Saturday 18:00 expires Sunday
18:00**, which is what covers Sunday's open homes — that's why there's no Sunday post.

## Why this repo is public
Instagram's API **fetches the video by URL and cannot accept an upload**, so the MP4s in `stories/`
must be publicly readable. They're listing marketing, so that's fine — but be aware the files are
public. No secrets live here.

## One-time setup

**1. Meta app + token** (free)
- Create an app at developers.facebook.com. **Leave it in Development mode** — App Review is only
  required to publish to accounts you *don't* own. You own these.
- Instagram must be a **Professional (Business)** account linked to your Facebook Page.
- Generate a **System User token** in Business Settings (never expires — a plain long-lived user
  token dies after 60 days). Scopes:
  `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_manage_posts`

**2. Repo secrets** — Settings → Secrets and variables → Actions:
| Secret | Value |
|---|---|
| `META_ACCESS_TOKEN` | the System User token |
| `META_IG_USER_ID` | Instagram Business account id |
| `META_PAGE_ID` | Facebook Page id |

Find the ids:
```
curl "https://graph.facebook.com/v21.0/me/accounts?fields=id,name,instagram_business_account&access_token=$TOKEN"
```

**3. Test before trusting it** — Actions → *Post open-home stories* → **Run workflow**:
- leave `publish` unticked → dry run, prints the queue and posts nothing
- tick `publish` + set `only` to e.g. `504 Beach` → posts exactly one real Story

## The one manual step
The **"SEE MORE HERE" link sticker cannot be automated** — Meta blocks link stickers on Stories for
every API (Publer included). After posting, the run log prints each property's Trade Me URL; add the
sticker in the Instagram app. This is the only irreducible tap.

## Layout
```
config.json                        poster config (no secrets)
meta_stories.py                    IG + FB Story publisher
stories/                           MP4s + manifest.json (pushed by the Thursday build)
.github/workflows/post-stories.yml Thu/Fri/Sat 18:00 NZ cron
```

## Gotchas
- **Cron is UTC and has no DST.** Auckland is UTC+12/+13, so the workflow fires at both 05:00Z and
  06:00Z and a gate step drops the wrong one. Don't "simplify" it to one cron — it'll drift an hour
  each daylight-saving switch.
- Story video: **≤15s**, 9:16 (`build_story.py` caps at 14.6s). IG allows ~25 posts/24h; we use ≤10.
- **No price on social, ever** — enforced in `build_story.py assert_no_price()`.
