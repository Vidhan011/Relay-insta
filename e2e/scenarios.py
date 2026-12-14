"""User-level scenarios for the RELAY console.

Every scenario gets a fresh browser context against the agent's own RELAY server and
uses only the simulation environment. Scenarios may change server state, so each one
picks data it does not share with another (different campaigns / accounts) and they
run in the order listed in SCENARIOS.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from playwright.sync_api import Page, expect

from .platforms import Platform

ROUTES = [
    ("overview", "Operations overview"), ("campaigns", "Campaigns"), ("studio", "Content Studio"),
    ("engagement", "Engagement"), ("network", "Distribution Network"), ("creative", "Creative Studio"),
    ("audiences", "Audience Intelligence"), ("execution", "Execution Monitor"), ("analytics", "Analytics"),
    ("orchestrator", "Orchestrator"), ("agents", "Agent Activity"), ("memory", "Knowledge & Memory"),
    ("brands", "Brands"), ("approvals", "Approvals"), ("integrations", "Integrations"), ("settings", "Settings"),
]
WORKER_TIMEOUT = 45_000  # simulated publishing runs in the worker; poll intervals are a few seconds


@dataclass
class Ctx:
    page: Page
    base_url: str
    platform: Platform
    page_errors: list[str] = field(default_factory=list)

    def go(self, route: str) -> None:
        self.page.goto(f"{self.base_url}/#/{route}")
        expect(self.page.locator("main h1").first).to_be_visible()

    def heading(self):
        return self.page.locator("main h1").first

    def nav(self, route: str) -> None:
        """Navigate the way a user would, opening the drawer first on narrow screens."""
        menu = self.page.get_by_role("button", name="Open navigation")
        if menu.is_visible():
            menu.click()
        link = self.page.locator(f'nav[aria-label="Workspace navigation"] a[href="#/{route}"]')
        if not link.is_visible():
            self.page.locator(".nav-more summary").click()
        link.click()

    def api(self, method: str, path: str, body: dict | None = None) -> dict:
        """Call the RELAY API from the page's origin, as the console does (test setup only)."""
        return self.page.evaluate("""async ([method, path, body]) => {
            const r = await fetch('/api/v1' + path, {method, headers: {'Content-Type': 'application/json',
                'X-Relay-Action': '1'}, body: method === 'GET' ? undefined : JSON.stringify(body || {})});
            return {status: r.status, body: await r.json().catch(() => null)};
        }""", [method, path, body])

    def toast(self, text: str | re.Pattern):
        return expect(self.page.locator(".toast").filter(has_text=text)).to_be_visible()


Scenario = Callable[[Ctx], None]
SCENARIOS: list[tuple[str, Scenario]] = []


def scenario(fn: Scenario) -> Scenario:
    SCENARIOS.append((fn.__name__, fn))
    return fn


@scenario
def every_page_renders(ctx: Ctx) -> None:
    """Each workspace page loads through the nav with its heading and no uncaught JS errors."""
    ctx.go("overview")
    for route, title in ROUTES:
        ctx.nav(route)
        expect(ctx.page).to_have_url(re.compile(rf"#/{route}$"))
        expect(ctx.heading()).to_have_text(re.compile(rf"^{re.escape(title)}$", re.I))
        expect(ctx.page.locator(".load-error, [data-error]")).to_have_count(0)
    assert not ctx.page_errors, f"Uncaught page errors: {ctx.page_errors}"


@scenario
def simulation_badge_and_environment(ctx: Ctx) -> None:
    """The console opens in simulation and says so; the live environment is never the default."""
    ctx.go("overview")
    expect(ctx.page.get_by_text("Simulation mode", exact=False).first).to_be_visible()
    if not ctx.platform.mobile:  # the selector lives in the off-canvas drawer on phones
        expect(ctx.page.get_by_role("combobox", name="Workspace environment")).to_have_value("simulation")


@scenario
def quick_search_opens_campaign(ctx: Ctx) -> None:
    ctx.go("overview")
    if ctx.platform.mobile:
        ctx.page.get_by_role("button", name="Find anything").click()
    else:
        ctx.page.keyboard.press("Control+k")
    palette = ctx.page.get_by_role("dialog", name="Command palette")
    expect(palette).to_be_visible()
    palette.locator("input").fill("Carrera India")
    palette.get_by_text("Carrera India Launch").first.click()
    expect(ctx.page).to_have_url(re.compile(r"#/campaigns/RLY-\d+"))
    expect(ctx.heading()).to_have_text("Carrera India Launch")


@scenario
def theme_toggle_persists(ctx: Ctx) -> None:
    ctx.go("settings")
    html = ctx.page.locator("html")
    before = html.get_attribute("data-theme") or "dark"
    target = "light" if before == "dark" else "dark"
    menu = ctx.page.get_by_role("button", name="Open navigation")
    if menu.is_visible():
        menu.click()
    ctx.page.get_by_role("button", name=f"Switch to {target} theme").click()
    expect(html).to_have_attribute("data-theme", target)
    ctx.page.reload()
    expect(html).to_have_attribute("data-theme", target)


@scenario
def approve_and_run_simulated_campaign(ctx: Ctx) -> None:
    """Pending approval -> approve -> start simulation -> worker verifies simulated publications."""
    ctx.go("approvals")
    pending = ctx.page.locator("main").get_by_role("link", name="The Summer Edit")
    expect(pending).to_be_visible()
    # The worker takes one job per tick, so pause the other seeded campaigns: their queued jobs
    # would otherwise run first and this check would measure the backlog, not the flow.
    for cp in ctx.api("GET", "/campaigns?environment=simulation")["body"]:
        if cp["id"] != "RLY-243" and cp["state"] in ("Running", "Scheduled"):
            assert ctx.api("POST", f"/campaigns/{cp['id']}/pause")["status"] == 200, cp["id"]
    pending.click()
    expect(ctx.heading()).to_have_text("The Summer Edit")
    ctx.page.get_by_role("button", name="Approve campaign").click()
    start = ctx.page.get_by_role("button", name="Start simulation")
    expect(start).to_be_visible()
    start.click()
    expect(ctx.page.get_by_role("button", name="Pause campaign")).to_be_visible()
    # Seeded jobs are staggered days ahead; Advance schedule makes them due now.
    ctx.nav("execution")
    ctx.page.get_by_role("button", name="Advance schedule").click()
    ctx.page.goto(f"{ctx.base_url}/#/campaigns/RLY-243")
    expect(ctx.page.get_by_text(re.compile(r"[1-9]\d* of \d+ jobs verified"))).to_be_visible(timeout=WORKER_TIMEOUT)


@scenario
def engagement_comment_is_sent(ctx: Ctx) -> None:
    """Load a simulation account's verified posts, queue a hand-written comment, worker sends it."""
    ctx.go("engagement")
    ctx.page.get_by_role("button", name="Load recent posts").click()
    ctx.toast(re.compile(r"[1-9]\d* posts? loaded"))
    post = ctx.page.locator("article.engage-post").first
    post.get_by_role("button", name="Write a comment").click()
    dialog = ctx.page.get_by_role("dialog")
    text = f"e2e {ctx.platform.id}"
    dialog.locator("textarea").fill(text)
    queue = dialog.get_by_role("button", name="Queue comment")
    expect(queue).to_be_disabled()  # the public-post confirmation is required
    dialog.get_by_role("checkbox").check()
    queue.click()
    ctx.toast("Comment queued")
    ctx.page.locator(".tabs button", has_text="Sent").click()
    expect(ctx.page.locator("article.engage-item", has_text=text)).to_be_visible(timeout=WORKER_TIMEOUT)


@scenario
def engagement_simulated_comment_needs_review(ctx: Ctx) -> None:
    """A fictional comment lands in Needs review; with Claude off it never sends on its own."""
    ctx.go("engagement")
    ctx.page.get_by_role("button", name="Load recent posts").click()
    ctx.page.locator("article.engage-post").first.get_by_role("button", name="Simulate a comment").click()
    dialog = ctx.page.get_by_role("dialog", name="Simulate a comment")
    dialog.locator("input").fill("e2e.fan")
    dialog.locator("textarea").fill("Where can I buy this?")
    dialog.get_by_role("button", name="Add comment").click()
    item = ctx.page.locator("article.engage-item", has_text="Where can I buy this?")
    expect(item).to_be_visible()
    expect(item).not_to_contain_text("Sent")


@scenario
def api_rejects_unverified_writes(ctx: Ctx) -> None:
    """Writes without the X-Relay-Action header are refused (CSRF guard), from the browser's origin."""
    ctx.go("overview")
    status = ctx.page.evaluate("""async () => (await fetch('/api/v1/brands', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: 'x'})})).status""")
    assert status == 403, f"expected 403, got {status}"


@scenario
def library_and_canvas(ctx: Ctx) -> None:
    """Find a campaign in either view, jump to a post, and recover from an empty search."""
    p = ctx.page
    ctx.go("campaigns")
    expect(p.locator(".library")).not_to_contain_text("undefined")
    p.get_by_role("button", name="Star Carrera India Launch").click()
    p.get_by_role("button", name="List view").click()
    p.get_by_role("button", name=re.compile(r"^Starred")).click()
    expect(p.locator(".library-list article")).to_have_count(1)
    p.reload()
    expect(p.get_by_role("button", name="Unstar Carrera India Launch")).to_be_visible()
    p.locator(".library").get_by_role("link", name="Carrera India Launch").click()
    expect(p.locator(".flow-post").first).to_be_visible()
    assert p.evaluate("document.body.scrollWidth <= window.innerWidth")
    search = p.get_by_role("searchbox", name="Find a post")
    search.fill("nonexistent.handle")
    p.get_by_role("button", name="Clear filters").click()
    p.get_by_label("Filter posts").select_option("Published")
    search.focus()
    target = p.locator(".finder-results button").nth(6)
    handle = target.locator("strong").inner_text()
    target.click()
    expect(p.locator(".focused-branch")).to_contain_text(handle)
    p.get_by_role("button", name="Full screen", exact=True).click()
    p.get_by_role("button", name="Exit full screen").click()
    p.get_by_role("button", name="Timeline", exact=True).click()
    expect(p.locator(".story-row").first).to_be_visible()
    assert not ctx.page_errors, ctx.page_errors


@scenario
def writer_to_verified_delivery(ctx: Ctx) -> None:
    """Use the UI for both writers, both reviews, scheduling and simulation delivery."""
    p = ctx.page
    ctx.go("campaigns")
    asset = ctx.api("GET", "/assets/asset-01")["body"]
    result = ctx.api("POST", "/campaigns", {
        "name": "Writer test", "environment": "simulation", "objective": "Product launch",
        "brief": "Introduce the new watch.", "budget": 15000000, "brand_id": asset["brand_id"],
        "options": {"required_disclosure": "#ad"},
    })
    assert result["status"] == 201, result
    cid = result["body"]["id"]
    ctx.go("campaigns/" + cid)

    def click(name):
        p.get_by_role("button", name=name, exact=True).first.click()

    click("Run writers")
    dialog = p.get_by_role("dialog")
    dialog.get_by_label("Publishing account").select_option("sim-002")
    dialog.get_by_role("combobox", name="Media", exact=True).select_option("asset-01")
    dialog.get_by_text("Pass the caption", exact=False).click()
    expect(dialog.locator(".post-preview")).to_contain_text("Writer test")
    dialog.get_by_label("Comment template").fill("Follow-up on {campaign}")
    expect(dialog.locator(".post-preview")).to_contain_text("Follow-up on Writer test")
    if ctx.platform.mobile:
        click("Preview")
        expect(dialog.locator(".post-preview")).to_be_in_viewport(ratio=0.9)
    click("Run both writers")
    if ctx.platform.mobile:
        click("Fit to screen")
    click("Review media")
    click("Approve creative")
    expect(p.locator(".drawer .badge").first).to_have_text("Approved")
    click("Close inspector")
    if ctx.platform.mobile:
        click("Fit to screen")
    p.locator(".flow-comment .flow-body").click()
    dialog.get_by_label("Approve this comment", exact=False).check()
    click("Schedule comment")
    expect(dialog).to_have_count(0)
    click("Generate plan")
    click("Request approval")
    click("Approve campaign")
    click("Schedule posts")
    if ctx.platform.mobile:
        click("Fit to screen")
    click("Run now")
    expect(p.locator(".flow-post .badge")).to_have_text("Verified", timeout=WORKER_TIMEOUT)
    expect(p.locator(".flow-comment .badge")).to_have_text("Sent", timeout=WORKER_TIMEOUT)
    cp = ctx.api("GET", "/campaigns/" + cid)["body"]
    assert len(cp["jobs"]) == len(cp["story"]["comments"]) == 1
    assert cp["story"]["comments"][0]["message"] == "Follow-up on Writer test"
    assert not ctx.page_errors, ctx.page_errors


@scenario
def new_workspace_and_followup(ctx: Ctx) -> None:
    """Create an editorial workspace, save a writer before adding media, and find the resulting draft."""
    p = ctx.page
    ctx.go("campaigns")

    def click(name):
        p.get_by_role("button", name=name, exact=True).click()

    click("New campaign")
    dialog = p.get_by_role("dialog")
    dialog.get_by_label("Campaign name").fill("Seasonal release")
    dialog.get_by_label("Brand name").fill("Seasonal studio")
    dialog.get_by_label("Brief").fill("Announce our first collection.")
    dialog.get_by_role("checkbox").check()
    click("Create workspace")
    expect(ctx.heading()).to_have_text("Seasonal release")
    click("Agents")
    comment = p.locator(".writer-card").filter(has_text="Comment writer")
    comment.get_by_label("Comment template").fill("A little more about {post}")
    comment.get_by_role("button", name="Save instructions").click()
    expect(comment.get_by_text("Saved", exact=True)).to_be_visible()
    p.reload()
    expect(comment.get_by_label("Comment template")).to_have_value("A little more about {post}")
    click("Storyboard")
    click("Add post")
    dialog.get_by_label("Publishing account").select_option("sim-002")
    dialog.get_by_label("Caption").fill("The new collection")
    click("Save draft")
    expect(p.locator(".flow-post")).to_contain_text("The new collection")
    click("Agents")
    click("Draft comment")
    expect(dialog.locator(".preview-comment")).to_contain_text("A little more about The new collection")
    click("Run writer")
    expect(p.locator(".focused-branch .flow-comment")).to_be_visible()
    click("Timeline")
    p.get_by_role("searchbox", name="Search timeline…").fill("a little more")
    expect(p.locator(".story-row")).to_have_count(1)
    expect(p.locator(".story-row .badge")).to_have_text("Draft")
    click("Show comment in storyboard")
    focused = p.locator(".focused-branch .flow-comment")
    expect(focused).to_contain_text("A little more")
    expect(focused).to_be_in_viewport(ratio=0.9)
    assert not ctx.page_errors, ctx.page_errors
