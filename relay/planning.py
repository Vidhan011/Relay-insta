"""Deterministic campaign decisions. Callers supply records, permissions and time."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


CAPTION_LIMIT=2200

def publication_caption(asset):
    lines=[asset["caption"]]
    if asset["disclosure_mode"]=="required":
        lines.append(asset["disclosure"])
    return "\n\n".join(line for line in lines if line)

def editorial(cp):
    return cp["options"].get("publication_type")=="unpaid_editorial"

def campaign_issues(cp):
    options=cp["options"]
    issues=[]
    if (cp["environment"]=="live" or editorial(cp)) and not options.get("rights_confirmed"):
        issues.append("Confirm usage rights for the attached media under Edit campaign → Budget & schedule.")
    if editorial(cp):
        if not options.get("editorial_confirmed"):
            issues.append("Confirm this is unpaid, unsponsored editorial content on accounts you own under Edit campaign → Budget & schedule.")
        if options.get("partnership_required") or options.get("partnership_confirmed") or options.get("required_disclosure","").strip():
            issues.append("Clear the sponsored disclosure and paid partnership requirements, or change the publication type to Sponsored / commercial.")
        if options.get("creator_fee") not in (None,0):
            issues.append("Set creator compensation to zero, or change the publication type to Sponsored / commercial.")
    elif cp["environment"]=="live" and options.get("partnership_required") and not options.get("partnership_confirmed"):
        issues.append("Confirm the required creator-side paid partnership setup under Edit campaign → Budget & schedule.")
    return issues

def asset_issues(asset, cp, scheduled):
    issues=[]
    if asset["status"]!="Approved":
        issues.append("Review and approve this creative.")
    if not asset["media_type"].startswith(("image/","video/")):
        issues.append("Attach a publishable image or video. This file is a reference document.")
    length=len(publication_caption(asset).replace("\r\n","\n"))
    if length>CAPTION_LIMIT:
        issues.append(f"Shorten the caption: with the disclosure it is {length:,} characters and Instagram allows 2,200.")
    if editorial(cp):
        if asset["rights_basis"]!="owned":
            issues.append("Set Usage rights to Owned media · perpetual in Edit rights & disclosure. This editorial publication type requires owned media.")
        if asset["disclosure_mode"]!="not_applicable" or asset["disclosure"].strip():
            issues.append("Set Sponsorship disclosure to Not applicable · unpaid editorial in Edit rights & disclosure.")
    else:
        if asset["disclosure_mode"]!="required" or not asset["disclosure"].strip():
            issues.append("Enter a sponsorship disclosure in Edit rights & disclosure for this sponsored / commercial campaign.")
        else:
            required=cp["options"].get("required_disclosure","").strip()
            if required and required.casefold() not in asset["disclosure"].casefold():
                issues.append(f"Include the campaign’s required disclosure ({required}) in Edit rights & disclosure.")
        if cp["environment"]=="live" and asset["rights_basis"]=="unspecified":
            issues.append("Choose Owned media · perpetual or Licensed media with an expiry in Edit rights & disclosure.")
    if any(claim.strip() and claim.strip().casefold() in asset["caption"].casefold()
           for claim in cp["options"].get("prohibited","").splitlines()):
        issues.append("Remove the prohibited claim from the creative caption.")
    if asset["rights_until"]:
        local_day=datetime.fromisoformat(scheduled).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()
        if asset["rights_until"]<local_day:
            issues.append(f"Usage rights expire on {asset['rights_until']} IST. Renew the rights or select a creative valid on {local_day} IST.")
    if cp["environment"]=="live":
        if asset["media_type"] not in ("image/jpeg","video/mp4"):
            issues.append("Use Auto-fit for a still image or upload a JPEG or MP4 for live Instagram publishing.")
        if asset["media_type"]=="image/jpeg" and asset["width"] and asset["height"] and not 0.8<=asset["width"]/asset["height"]<=1.91:
            issues.append("Use Auto-fit in the creative preview to fix the aspect ratio. Approve and select the fitted version.")
    return issues

def asset_issue(asset,cp,scheduled):
    return next(iter(campaign_issues(cp) + asset_issues(asset,cp,scheduled)),"")


def rank_accounts(accounts, audience, permissions):
    markets = audience.get("markets", [])
    languages = audience.get("languages", [])

    def priority(account):
        return (account["market"] not in markets, account["language"] not in languages,
                -account["reach"], account["id"])

    eligible, excluded, ranking = [], [], []
    for account in sorted(accounts, key=priority):
        reason = permissions[account["id"]]
        if reason:
            excluded.append({"account": account["name"], "reason": reason})
            continue
        eligible.append(account)
        ranking.append({"handle": account["handle"], "market_match": account["market"] in markets,
                        "language_match": account["language"] in languages, "reach": account["reach"]})
    return eligible, excluded, ranking


def build_plan(cp, accounts, assets, permissions, now, posts=()):
    steps, blockers = [], []

    def record(name, summary, problems=(), **evidence):
        output = {"summary": summary, **evidence}
        if problems:
            output["blockers"] = problems
            blockers.extend(problems)
        steps.append((name, "Blocked" if problems else "Completed", output))

    options = cp["options"]
    start = max(now, cp["starts"] or "")
    origin = datetime.fromisoformat(start)
    policy = campaign_issues(cp)
    record("Campaign Strategy", cp["objective"], policy, brief=cp["brief"],
           publication_type=options.get("publication_type", "sponsored"))
    eligible, excluded, ranking = rank_accounts(accounts, cp["audience"], permissions)
    record("Audience Intelligence", "Ranked by market fit, language fit, then reach.",
           audience=cp["audience"], ranking=ranking)
    record("Creator Matching", f"{len(eligible)} eligible · {len(excluded)} excluded",
           [] if eligible else ["Select at least one authorised account."], exclusions=excluded)

    # Rights expire by IST calendar day. Review once per day even for large networks.
    reviews = {}

    def available(at):
        day = datetime.fromisoformat(at).astimezone(ZoneInfo("Asia/Kolkata")).date()
        if day not in reviews:
            reviews[day] = [(asset, asset_issues(asset, cp, at)) for asset in assets]
        return reviews[day]

    initial = available(start)
    creative_errors = [] if assets else ["Attach an approved creative to the campaign."]
    slots, outside = [], []
    by_account = {a["id"]: a for a in eligible}
    pinned = {post["account_id"] for post in posts}
    for post in posts:
        account = by_account.get(post["account_id"])
        if not account:
            creative_errors.append(f"Reconnect @{post['handle']} or change the post account.")
            continue
        at = post["due"]
        if not at or at < start or (cp["ends"] and at > cp["ends"]):
            outside.append(account["handle"])
            continue
        asset = next((a for a in assets if a["id"] == post["asset_id"]), None)
        if not asset:
            creative_errors.append(f"Attach media to the post for @{post['handle']}.")
            continue
        problems = asset_issues(asset, cp, at)
        creative_errors.extend(f"{asset['name']}: {error}" for error in problems)
        if not problems:
            slots.append((account, at, [asset], post["id"]))
    for index, account in enumerate(a for a in eligible if a["id"] not in pinned):
        at = (origin + timedelta(seconds=index * 2)).isoformat()
        if cp["ends"] and at > cp["ends"]:
            outside.append(account["handle"])
            continue
        choices = [asset for asset, errors in available(at) if not errors and not asset.get("story_only")]
        if choices:
            slots.append((account, at, choices, None))
        elif not any(not a.get("story_only") for a in assets):
            creative_errors.append("Attach a creative for automatic distribution or remove extra accounts in campaign settings.")
        elif not creative_errors:
            creative_errors = [f"{asset['name']}: {error}" for asset, errors in available(at)
                               for error in errors]
    if not eligible and all(errors for _, errors in initial):
        creative_errors.extend(f"{a['name']}: {e}" for a, errors in initial for e in errors)
    record("Creative Intelligence", f"{sum(not e for _, e in initial)} of {len(assets)} ready at start",
           creative_errors, assets=[{"name": a["name"], "review": e or ["Ready"]} for a, e in initial])
    record("Publication window", f"{len(slots)} slots with usable media",
           ["Set a future time inside the campaign window for each post." if posts else "Extend the campaign window to fit the available schedule."] if outside else [],
           starts=start, ends=cp["ends"], outside_window=outside)

    fixed = options.get("production", 0) + options.get("reserve", 0)
    remaining = cp["budget"] - fixed
    override = 0 if editorial(cp) else options.get("creator_fee")
    errors, skipped, proposals, decisions = [], [], [], []
    if cp["environment"] == "simulation" and cp["currency"] != "INR" and override is None:
        errors.append("Enter an explicit creator fee in the campaign currency. Network rates are denominated in INR.")
    if fixed > cp["budget"]:
        errors.append("Production costs and reserve exceed the campaign budget.")
    if not errors and not policy:
        for account, at, choices, post_id in slots:
            fee = account["fee"] if override is None else override
            if fee > remaining:
                skipped.append(account["name"])
                continue
            remaining -= fee
            asset = choices[len(proposals) % len(choices)]
            fmt = "Image" if asset["media_type"].startswith("image/") else "Video"
            proposals.append((account["id"], asset["id"], fee, fmt, at, post_id))
            decisions.append({"handle": account["handle"], "asset": asset["name"], "fee": fee,
                              "scheduled": at, "market": account["market"]})
    if skipped:
        errors.append("The campaign budget cannot cover all selected eligible accounts.")
    committed = cp["budget"] - remaining
    record("Budget & Resources", f"{len(skipped)} accounts outside budget", errors,
           fixed=fixed, committed=committed, remaining=remaining, outside_budget=skipped,
           currency=cp["currency"], budget=cp["budget"])
    count = len(proposals)
    record("Distribution", f"{count} proposed publications",
           ["No publication could be assigned."] if not count and not blockers else [],
           assignments=decisions)
    issues = list(dict.fromkeys(blockers))
    advice = "Resolve the blockers and regenerate the plan." if issues else "Review assignments before requesting approval."
    record("Compliance & Approval", advice, issues)
    return {"count": count, "committed": committed, "remaining": remaining, "blockers": issues,
            "advice": advice, "markets": sorted({d["market"] for d in decisions})}, steps, proposals
