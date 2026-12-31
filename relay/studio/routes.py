"""HTTP API for Content Studio and engagement.

relay.app calls register() with its Flask app and request helpers (works under python -m relay.app too).
"""
from .. import activity
from flask import jsonify, request

from ..db import db, one, rows, stamp
from ..workflow import Rejected
from . import claude, content, engagement



def register(app, API, body, short, campaign_input):
    @app.get(API + "/studio/status")
    def studio_status():
        with db() as c:
            tasks = rows(c, """SELECT studio_tasks.id,kind,status,error,studio_tasks.updated,voice_profiles.handle FROM studio_tasks
                               JOIN voice_profiles ON voice_profiles.id=profile_id ORDER BY studio_tasks.created DESC LIMIT 20""")
            heartbeat = one(c, "SELECT value FROM settings WHERE key='heartbeat'")
        return {"claude": claude.available(), "model": claude.MODEL, "formats": list(content.SUPPORTED_FORMATS),
                "tasks": tasks, "worker_seen": heartbeat["value"] if heartbeat else None}


    @app.get(API + "/studio/profiles")
    def studio_profiles():
        with db() as c:
            return jsonify(content.profile_list(c))


    @app.post(API + "/studio/voice")
    def save_voice():
        data = body()
        aid = short(data, "account_id", 100, required=True)
        with db(True) as c:
            account = one(c, """SELECT * FROM accounts WHERE id=? AND environment='live'
                                AND status='Ready'""", (aid,))
            if not account:
                raise Rejected("Verify this account first.")
            voice = one(c, "SELECT * FROM voice_profiles WHERE account_id=? OR handle=? COLLATE NOCASE ORDER BY account_id=? DESC LIMIT 1",
                        (aid, account["handle"], aid))
            if voice and voice["account_id"] not in (None, aid):
                raise Rejected("This voice is linked to another account. Check Content Studio.")
            fields = [short(data, k, n, required=True) for k,n in (("niche",200),("audience",600),("voice",1500))]
            if voice:
                c.execute("UPDATE voice_profiles SET niche=?, audience=?, voice=?, account_id=?, updated=? WHERE id=?",
                          (*fields, aid, stamp(), voice["id"]))
            else:
                from ..db import uid
                c.execute("""INSERT INTO voice_profiles(id,handle,account_id,display_name,bio,niche,voice,audience,
                             content_types,hashtag_groups,keywords,ai_label,disclosure,created,updated)
                             VALUES (?,?,?,?,'',?,?,?,'["photo"]','{}','[]',1,'',?,?)""",
                          (uid("voice"),account["handle"],aid,account["name"],fields[0],fields[2],fields[1],stamp(),stamp()))
        return {"ok": True}

    @app.post(API + "/studio/profiles/import")
    def studio_import():
        data = body()
        with db(True) as c:
            return {"imported": content.import_profiles(c, data.get("yaml"))}


    @app.patch(API + "/studio/profiles/<pid>")
    def studio_profile_update(pid):
        with db(True) as c:
            content.update_profile(c, pid, body())
            return next(p for p in content.profile_list(c) if p["id"] == pid)


    @app.post(API + "/studio/profiles/<pid>/next")
    def studio_next(pid):
        data = body()
        with db(True) as c:
            return content.queue(c, "next", pid, note=data.get("note", "")), 202


    @app.get(API + "/studio/drafts")
    def studio_drafts():
        status = request.args.get("status")
        if status not in (None, "Draft", "Creative", "Rejected"):
            raise Rejected("Invalid draft status.", 400)
        with db() as c:
            return jsonify(content.draft_list(c, status))


    @app.route(API + "/studio/drafts/<did>", methods=["GET", "PATCH"])
    def studio_draft(did):
        if request.method == "PATCH":
            with db(True) as c:
                return content.update_draft(c, did, body())
        with db() as c:
            item = content.get_draft(c, did)
            arc = one(c, "SELECT theme,description,key_messages,beats,posts_completed FROM narratives WHERE id=?", (item["narrative_id"],))
            item["arc"] = content._decode_arc(arc)
            item["task"] = one(c, """SELECT status,error FROM studio_tasks WHERE draft_id=? ORDER BY created DESC LIMIT 1""", (did,))
            return item


    @app.post(API + "/studio/drafts/<did>/redraft")
    def studio_redraft(did):
        data = body()
        with db(True) as c:
            draft = content.get_draft(c, did)
            if draft["status"] != "Draft":
                raise Rejected("Only drafts without a creative can be redrafted.")
            return content.queue(c, "redraft", draft["profile_id"], did, data.get("note", "")), 202


    @app.post(API + "/studio/drafts/<did>/reject")
    def studio_reject(did):
        body()
        with db(True) as c:
            return content.reject_draft(c, did)


    @app.post(API + "/studio/drafts/<did>/creative")
    def studio_creative(did):
        file = request.files.get("file")
        if not file:
            raise Rejected("Attach the image for this post.", 400)
        from .. import media
        data = file.read(media.SIZE + 1)
        with db(True) as c:
            return content.create_creative(c, did, data, request.form), 201


    @app.post(API + "/studio/drafts/<did>/campaign")
    def studio_campaign(did):
        data = body()
        with db(True) as c:
            cp = content.create_campaign(c, did, data, campaign_input)
            return {"campaign_id": cp["id"], "environment": cp["environment"]}, 201


    # ------------------------------------------------------------ engagement

    def _env():
        value = request.args.get("environment", "simulation")
        if value not in ("simulation", "live"):
            raise Rejected("Invalid environment.", 400)
        return value

    @app.get(API + "/engagement/accounts")
    def engagement_accounts():
        env = _env()
        with db() as c:
            accounts = rows(c, """SELECT accounts.id, accounts.handle, accounts.status, posts_synced_at, posts_sync_count, posts_sync_error FROM accounts
                                  WHERE environment=? AND status='Ready' AND (environment='simulation' OR id IN (SELECT account_id FROM connections))
                                  ORDER BY handle LIMIT 300""", (env,))
            for a in accounts:
                a["comment_issue"] = engagement.comment_issue(c, one(c, "SELECT * FROM accounts WHERE id=?", (a["id"],)))
        return jsonify(accounts)

    @app.get(API + "/engagement/posts")
    def engagement_posts():
        with db() as c:
            return jsonify(engagement.post_list(c, request.args.get("account_id"), _env()))

    @app.post(API + "/engagement/accounts/<aid>/sync")
    def engagement_sync(aid):
        body()
        return engagement.sync_posts(aid)

    @app.patch(API + "/engagement/posts/<pid>")
    def engagement_post_update(pid):
        with db(True) as c:
            return engagement.update_post(c, pid, body())

    @app.post(API + "/engagement/posts/<pid>/check")
    def engagement_check(pid):
        body()
        with db() as c:
            post = engagement._post(c, pid)
        with activity.interactive("comments", f"Checking comments for @{post['handle']}"):
            return {"new_comments": engagement.poll_post(pid)}

    @app.post(API + "/engagement/posts/<pid>/simulate")
    def engagement_simulate(pid):
        data = body()
        with db(True) as c:
            return {"id": engagement.simulate_comment(c, pid, data)}, 201

    @app.post(API + "/engagement/posts/<pid>/comment")
    def engagement_comment(pid):
        data = body()
        with db(True) as c:
            return engagement.write_comment(c, pid, data), 201

    @app.post(API + "/engagement/comment-by-link")
    def engagement_comment_link():
        data = body()
        aid = short(data, "account_id", 100, required=True)
        with activity.interactive("link", "Checking the Instagram post link"):
            return engagement.comment_by_link(aid, data.get("url"), data), 201

    @app.get(API + "/engagement/items")
    def engagement_items():
        status = request.args.get("status")
        groups = {"review": ["Drafting", "Pending", "Failed"], "queued": ["Approved", "Sending"], "sent": ["Sent"], "skipped": ["Skipped"]}
        if status and status not in groups:
            raise Rejected("Invalid status.", 400)
        with db() as c:
            return jsonify(engagement.item_list(c, _env(), groups.get(status), request.args.get("account_id")))

    @app.post(API + "/engagement/items/<iid>/<action>")
    def engagement_item_action(iid, action):
        data = body()
        with db(True) as c:
            return engagement.act(c, iid, action, data)
