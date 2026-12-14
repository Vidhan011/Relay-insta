"""State-based commands shared by the console, assistant and command handler."""

COMMANDS = {
    "Draft": ("generate-plan", "edit", "cancel", "archive"),
    "Planning": (),
    "Awaiting Approval": ("edit", "generate-plan", "cancel"),
    "Approved": ("start", "schedule", "cancel"),
    "Scheduled": ("start", "pause", "cancel"),
    "Running": ("pause", "cancel"),
    "Paused": ("resume", "cancel"),
    "Cancelled": ("archive",),
    "Completed": ("archive",),
    "Failed": ("archive",),
}

GUIDANCE = {
    "Draft": "Generate a plan to check accounts, media, budget and timing.",
    "Planning": "The worker is preparing the plan.",
    "Approved": "Review the schedule, then start or schedule the approved publications.",
    "Scheduled": "Publications are scheduled. Check Schedule for due times.",
    "Running": "Track verified publications and retries in Execution.",
    "Paused": "Resume when you are ready to continue publishing.",
    "Cancelled": "The campaign was cancelled. Check Execution for any outstanding attempts.",
    "Completed": "Review verified publications and results in Performance.",
    "Failed": "Review exceptions in Execution before retrying any publication.",
}


def lifecycle(cp, run, approvals):
    state = cp["state"]
    if cp["archived"]:
        return {"actions": [], "guidance": "This campaign is archived."}
    actions = list(COMMANDS[state])
    guidance = GUIDANCE.get(state)
    approval = next((a["status"] for a in approvals if run and a["run_id"] == run["id"]), None)
    ready = (run and run["status"] == "Completed" and run["output"].get("count")
             and not run["output"].get("blockers"))
    if state == "Awaiting Approval":
        if ready and approval == "Pending":
            actions.insert(0, "approve")
            guidance = "Review the proposed assignments and costs before approving this version."
        elif ready and approval is None:
            actions.insert(0, "request-approval")
            guidance = "The plan passed its checks. Review Distribution and request approval."
        else:
            guidance = "Review the blockers in Strategy, correct the inputs and regenerate the plan."
    if state in ("Approved", "Scheduled", "Paused") and (not ready or approval != "Approved"):
        actions = [a for a in actions if a not in ("start", "schedule", "resume")]
        guidance = "This plan has no valid approval. Check the approval history."
    return {"actions": actions, "guidance": guidance}
