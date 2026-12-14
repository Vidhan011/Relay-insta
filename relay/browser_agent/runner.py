"""Playwright runner for the supervised single-account browser agent.

Human completes login/2FA once in the persistent profile. Every action after
that re-verifies the visible handle; if Instagram shows a challenge or an
unexpected page, the run aborts and audits 'reauth_required' — the agent never
attempts to satisfy security checks.
"""
import os
import sys

from .policy import check_can_act, PolicyViolation
from .audit import append_audit

INSTAGRAM_HOME = "https://www.instagram.com/"
LOGIN_TIMEOUT_MS = 10 * 60_000  # human gets 10 minutes to log in
ACTION_TIMEOUT_MS = 30_000


def _require_live() -> bool:
    if os.environ.get("RELAY_BROWSER_AGENT_LIVE") != "1":
        return False
    return True


def _visible_handle(page) -> str:
    page.goto(INSTAGRAM_HOME, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT_MS)
    # Logged-in pages expose the profile link in the nav; fall back to aria-label.
    for selector in ("a[href^='/'][role='link'][href$='/']", "nav a[href^='/']"):
        loc = page.locator(selector).first
        try:
            href = loc.get_attribute("href", timeout=3000) or ""
        except Exception:
            href = ""
        handle = href.strip("/").split("/")[0]
        if handle and handle not in ("explore", "reels", "direct", "accounts", "p", "reel"):
            return handle
    return ""


def comment_on_own_post(post_url: str, text: str, *, confirm: str) -> dict:
    """Comment on a post you own. confirm must equal 'POST <handle>'."""
    live = _require_live()
    state = check_can_act("comment")
    handle = state["handle"].lstrip("@")
    if confirm != f"POST {handle}":
        raise PolicyViolation(f"Live actions require --confirm 'POST {handle}'.")
    if len(text.strip()) == 0 or len(text) > 1000:
        raise PolicyViolation("Comment must be 1-1000 characters.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise PolicyViolation("playwright is not installed. Run: .venv/bin/pip install playwright && .venv/bin/playwright install chromium")

    profile = state["profile_dir"]
    os.makedirs(profile, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(profile, headless=False, viewport={"width": 1280, "height": 900})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(INSTAGRAM_HOME, wait_until="domcontentloaded")
        seen = _visible_handle(page)
        if seen.lower() != handle.lower():
            append_audit(handle, "comment", f"handle mismatch: saw {seen!r}", result="reauth_required", dry_run=not live, url=post_url)
            ctx.close()
            raise PolicyViolation(f"Expected @{handle} but browser shows @{seen or 'unknown'}. Log in manually, then retry.")
        page.goto(post_url, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT_MS)
        # Challenge/unexpected UI check: if a security dialog is present, abort.
        if page.locator("input[name='email'], input[name='phone'], form[id*='challenge']").count():
            append_audit(handle, "comment", "challenge detected", result="reauth_required", dry_run=not live, url=post_url)
            ctx.close()
            raise PolicyViolation("Instagram presented a challenge. Stopping; resolve it in the app, then retry.")
        box = page.locator("textarea[aria-label], textarea[placeholder*='comment' i]").first
        box.wait_for(timeout=ACTION_TIMEOUT_MS)
        if not live:
            append_audit(handle, "comment", f"dry-run: would type {text!r}", result="ok", dry_run=True, url=post_url)
            ctx.close()
            return {"dry_run": True, "handle": handle, "url": post_url}
        box.fill(text)
        page.keyboard.press("Enter")
        page.wait_for_timeout(3000)
        append_audit(handle, "comment", text, result="ok", dry_run=False, url=post_url)
        ctx.close()
        return {"dry_run": False, "handle": handle, "url": post_url}


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Supervised single-account Instagram browser agent")
    p.add_argument("--action", required=True, choices=["comment"])
    p.add_argument("--url", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--confirm", required=True, help="Type: POST <handle>")
    args = p.parse_args(argv)
    try:
        result = comment_on_own_post(args.url, args.text, confirm=args.confirm)
    except PolicyViolation as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
