"""Per-account spacing for Instagram actions and pending publication slots."""
from datetime import datetime,timedelta

from .db import one,stamp

DEFAULT_POST=720
DEFAULT_REPLY=3
GROUP_POST_SPACING=15


def profile(c,aid):
    return one(c,"SELECT * FROM account_preferences WHERE account_id=?",(aid,)) or {
        "account_id":aid,"persona":"","interests":"","audience":"","social_group":"",
        "post_minutes":DEFAULT_POST,"reply_minutes":DEFAULT_REPLY,
    }


def add_minutes(value,minutes):
    return (datetime.fromisoformat(value)+timedelta(minutes=minutes)).isoformat()


def next_action(c,aid,kind):
    minutes=profile(c,aid)[kind+"_minutes"]
    last=one(c,"SELECT acted_at FROM account_cooldowns WHERE account_id=? AND kind=?",(aid,kind))
    if not last and kind=="post":
        # Existing confirmed posts also count after migration.
        last=one(c,"""SELECT MAX(jobs.updated) acted_at FROM jobs JOIN assignments ON assignments.id=jobs.assignment_id
                    WHERE assignments.account_id=? AND jobs.state IN ('Verified','Unknown outcome') AND jobs.publish_started=1""",(aid,))
    return add_minutes(last["acted_at"],minutes) if last and last["acted_at"] else None


def next_post_slot(c,aid,earliest):
    first=max(earliest,stamp(),next_action(c,aid,"post") or "")
    pending=one(c,"""SELECT MAX(jobs.due) due FROM jobs JOIN assignments ON assignments.id=jobs.assignment_id
                 WHERE assignments.account_id=? AND jobs.state IN ('Scheduled','Queued','Processing','Retry scheduled')""",(aid,))
    if pending and pending["due"]:
        first=max(first,add_minutes(pending["due"],profile(c,aid)["post_minutes"]))
    group=profile(c,aid)["social_group"]
    if group.strip():
        sibling=one(c,"""SELECT MAX(due) due FROM (
            SELECT jobs.due due FROM jobs JOIN assignments ON assignments.id=jobs.assignment_id
            JOIN account_preferences p ON p.account_id=assignments.account_id
            WHERE p.account_id<>? AND p.social_group=? COLLATE NOCASE
            AND jobs.state IN ('Scheduled','Queued','Processing','Retry scheduled')
            UNION ALL SELECT h.acted_at due FROM account_cooldowns h JOIN account_preferences p ON p.account_id=h.account_id
            WHERE h.kind='post' AND p.account_id<>? AND p.social_group=? COLLATE NOCASE
            )""",(aid,group,aid,group))
        if sibling and sibling["due"]:
            first=max(first,add_minutes(sibling["due"],GROUP_POST_SPACING))
    return first


def reserve(c,aid,kind):
    c.execute("""INSERT INTO account_cooldowns VALUES (?,?,?) ON CONFLICT(account_id,kind)
                 DO UPDATE SET acted_at=excluded.acted_at""",(aid,kind,stamp()))
