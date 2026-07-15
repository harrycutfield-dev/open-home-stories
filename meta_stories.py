#!/usr/bin/env python3
"""
meta_stories.py — post open-home Stories to Instagram + Facebook via Meta's Graph API. FREE.

Replaces publer_stories.py: Publer gates its API behind a paid Business plan, but Meta's own
Content Publishing API does the same job for $0. No middleman, no subscription.

WHAT IT DOES
  Posts the whole ordered queue NOW, one by one, staggered. The DAY is chosen by whatever runs it
  (the skill's scheduled task / a GitHub Actions cron), because the Graph API publishes immediately
  and has no scheduled_at. Harrison posts Thu + Fri + Sat: a Story lives 24h, so the same set is
  re-posted each day for continuous coverage into the weekend's open homes.

ORDERING RULE (hard): reel-derived properties post FIRST, photo-showcase properties LAST.
IG/FB show the tray in POSTING order, so this only works by posting one by one with a gap.

NO DRAFTS. Unlike Publer, the Graph API has no draft state — publishing is LIVE and immediate.
So the safety gate is explicit: this refuses to post unless config.mode == "auto" or --publish.
Default is a dry run.

INSTAGRAM (3 steps): the video must sit at a PUBLIC URL — Meta fetches it, there is no upload.
  1 POST /{ig_user_id}/media?media_type=STORIES&video_url=...  -> creation_id
  2 GET  /{creation_id}?fields=status_code  -> poll until FINISHED
  3 POST /{ig_user_id}/media_publish?creation_id=...
FACEBOOK PAGE (3 steps): takes a direct file upload, no hosting needed.
  1 POST /{page_id}/video_stories?upload_phase=start -> video_id + upload_url
  2 POST upload_url  (raw bytes, Authorization: OAuth <token>)
  3 POST /{page_id}/video_stories?upload_phase=finish&video_id=...

SETUP (one-time, free — Harrison does the OAuth, Claude cannot authenticate):
  - Meta app in Development mode (no App Review needed: you own the accounts you publish to)
  - IG must be a Professional (Business) account linked to your Facebook Page
  - System User token (never expires; a plain long-lived token dies after 60 days) with:
    instagram_basic, instagram_content_publish, pages_show_list, pages_manage_posts
  - config.meta.public_base_url -> where the built MP4s are publicly readable (e.g. GitHub raw)

LINK STICKER: still a manual tap in the IG app. Meta blocks link stickers for EVERY API — this is
not a limitation of this script, and Publer could not do it either.

Usage:
  meta_stories.py --config config.json --manifest run/manifest.json            # dry run
  meta_stories.py --config ... --manifest ... --publish                        # LIVE
  meta_stories.py --config ... --manifest ... --publish --only "504 Beach"     # one property (test)
"""
import argparse, json, os, sys, time
from pathlib import Path

GRAPH = "https://graph.facebook.com"


def _requests():
    try:
        import requests
        return requests
    except ImportError:
        sys.exit("Missing dependency for live calls: pip install requests")


def load_json(p):
    return json.loads(Path(p).read_text())


def filled(v):
    return bool(v) and not str(v).startswith("<")


def apply_env(cfg):
    """Env vars override config.meta.* so CI (GitHub Actions) can inject secrets and the repo never
    contains a token. Locally, the config file is used as-is."""
    meta = cfg.setdefault("meta", {})
    for env_key, cfg_key in (("META_ACCESS_TOKEN", "access_token"),
                             ("META_IG_USER_ID", "ig_user_id"),
                             ("META_PAGE_ID", "page_id"),
                             ("META_PUBLIC_BASE_URL", "public_base_url"),
                             ("META_GRAPH_VERSION", "graph_version")):
        if os.environ.get(env_key):
            meta[cfg_key] = os.environ[env_key]
    if os.environ.get("OHS_MODE"):
        cfg["mode"] = os.environ["OHS_MODE"]
    return cfg


def order_queue(props):
    """ORDERING RULE: reel-derived first, photo-showcase last; manifest order (= open-home time)
    within each group. Same queue every posting day."""
    return sorted(enumerate(props),
                  key=lambda t: (0 if t[1].get("source") == "reel" else 1, t[0]))


def media_url_for(cfg, p):
    """IG needs a public URL. Prefer an explicit manifest media_url, else public_base_url + file."""
    if p.get("media_url"):
        return p["media_url"]
    base = (cfg.get("meta") or {}).get("public_base_url", "")
    if not filled(base):
        return None
    return base.rstrip("/") + "/" + os.path.basename(p["media_path"])


# ---------------- Instagram ----------------

def ig_publish(cfg, video_url, gv, token, ig_id, timeout=300):
    requests = _requests()
    r = requests.post(f"{GRAPH}/{gv}/{ig_id}/media",
                      data={"media_type": "STORIES", "video_url": video_url,
                            "access_token": token}, timeout=60)
    r.raise_for_status()
    creation_id = r.json()["id"]

    deadline = time.time() + timeout
    while time.time() < deadline:
        s = requests.get(f"{GRAPH}/{gv}/{creation_id}",
                         params={"fields": "status_code,status", "access_token": token},
                         timeout=30).json()
        code = s.get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"IG container error: {s.get('status')}")
        time.sleep(5)
    else:
        raise RuntimeError("IG container timed out before FINISHED")

    r = requests.post(f"{GRAPH}/{gv}/{ig_id}/media_publish",
                      data={"creation_id": creation_id, "access_token": token}, timeout=60)
    r.raise_for_status()
    return r.json().get("id")


# ---------------- Facebook Page ----------------

def fb_publish(cfg, path, gv, token, page_id):
    requests = _requests()
    r = requests.post(f"{GRAPH}/{gv}/{page_id}/video_stories",
                      data={"upload_phase": "start", "access_token": token}, timeout=60)
    r.raise_for_status()
    j = r.json()
    video_id, upload_url = j["video_id"], j["upload_url"]

    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        up = requests.post(upload_url, data=fh,
                           headers={"Authorization": f"OAuth {token}",
                                    "offset": "0", "file_size": str(size)}, timeout=600)
    up.raise_for_status()

    r = requests.post(f"{GRAPH}/{gv}/{page_id}/video_stories",
                      data={"upload_phase": "finish", "video_id": video_id,
                            "access_token": token}, timeout=120)
    r.raise_for_status()
    return r.json().get("post_id")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--publish", action="store_true", help="LIVE post (no drafts exist on Graph API)")
    ap.add_argument("--stagger", type=float, default=None, help="minutes between Stories")
    ap.add_argument("--only", help="substring match: post just one property (for a cheap test)")
    args = ap.parse_args()

    cfg = apply_env(load_json(args.config))
    meta = cfg.get("meta") or {}
    gv = meta.get("graph_version", "v21.0")
    token = meta.get("access_token")
    platforms = cfg.get("platforms") or ["instagram"]
    stagger = args.stagger if args.stagger is not None else cfg.get("stagger_minutes", 3)

    props = load_json(args.manifest)
    if args.only:
        props = [p for p in props if args.only.lower() in p["address"].lower()]
        if not props:
            sys.exit(f"--only {args.only!r} matched nothing")

    live = args.publish or cfg.get("mode") == "auto"
    if live and not filled(token):
        sys.exit("meta.access_token not set — cannot publish. Complete the Meta app setup first.")

    queue = order_queue(props)
    print(f"MODE={'LIVE PUBLISH' if live else 'dry-run'}  PLATFORMS={platforms}  STAGGER={stagger}min")
    print("POSTING ORDER (reels first, photo showcases last):")
    for _, p in queue:
        print(f"  {p.get('source','?'):<6}  {p['address']}")
    print()

    results = []
    for n, (_, p) in enumerate(queue):
        addr = p["address"]
        for plat in platforms:
            try:
                if plat == "instagram":
                    url = media_url_for(cfg, p)
                    if not url:
                        raise RuntimeError("no public media_url (set meta.public_base_url) — "
                                           "IG fetches the video by URL, it cannot be uploaded")
                    if live:
                        pid = ig_publish(cfg, url, gv, token, meta.get("ig_user_id"))
                    else:
                        pid = f"<dry-run {url}>"
                elif plat == "facebook":
                    if live:
                        pid = fb_publish(cfg, p["media_path"], gv, token, meta.get("page_id"))
                    else:
                        pid = f"<dry-run upload {os.path.basename(p['media_path'])}>"
                else:
                    raise RuntimeError(f"unknown platform {plat}")
                print(f"  OK   {addr} [{plat}] -> {pid}")
                results.append((addr, plat, "ok"))
            except Exception as e:
                print(f"  FAIL {addr} [{plat}] -> {type(e).__name__}: {str(e)[:160]}")
                results.append((addr, plat, "fail"))
        if live and n < len(queue) - 1 and stagger:
            time.sleep(stagger * 60)  # keeps the tray order: reels first, photos last

    ok = sum(1 for _, _, s in results if s == "ok")
    print(f"\nSUMMARY  {ok}/{len(results)} " + ("posted" if live else "would post (dry run)"))
    if cfg.get("link_mode") == "sticker":
        print("\nSEE MORE HERE — add the Link sticker to each Story in the IG app "
              "(Meta blocks link stickers via every API):")
        for _, p in queue:
            if p.get("link"):
                print(f"  {p['address']}\n      {p['link']}")
    if any(s == "fail" for _, _, s in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
