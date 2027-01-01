import pytest

from hosted_agent.db import Schedule, now

from .fakes import call
from .test_schedules import MORNING


async def titles(agent, **params) -> list[str]:
    found = await agent.call("GET", "/api/history", params=params)
    return [e["name"] if e["kind"] == "file" else e["title"] for e in found["entries"]]


async def test_has_everything_in_one_list(agent, model):
    await agent.upload("photo.jpg", b"\xff\xd8\x00")
    chat = await agent.new_chat()
    model.replies = ["Hello.", "It is 20% warmer in Österreich."]
    await agent.ask(chat, "Say hello")
    quick = await agent.new_chat(quick=True)
    await agent.ask(quick, "How warm is it?")
    model.replies = [[call("schedule_task", **MORNING)], "Scheduled.", "No mail."]
    await agent.ask(chat, "Check my mail at six")
    [schedule] = await agent.call("GET", "/api/schedules")
    started = await agent.call("POST", f"/api/schedules/{schedule['id']}/run", 202)
    result = started["conversation_id"]
    if run := agent.app.state.runs.active.get(result):
        await agent.events(run.id)
    await agent.new_chat(quick=True)  # Never sent, so it isn't in the list.

    found = await agent.call("GET", "/api/history")
    assert [e["kind"] for e in found["entries"]] == ["scheduled", "chat", "quick", "file"]
    assert [e.get("path") for e in found["entries"]] == [
        f"/scheduled/{result}",
        f"/chat/{chat}",
        f"/history/{quick}",
        None,
    ]
    assert found["more"] is False
    for kind in ("scheduled", "chat", "quick", "file"):
        [entry] = (await agent.call("GET", "/api/history", params={"kind": kind}))["entries"]
        assert entry["kind"] == kind

    # A part of it, and what someone looks for, also if it has a sign that means something to the database.
    part = await agent.call("GET", "/api/history", params={"limit": 2})
    assert (part["entries"], part["more"]) == (found["entries"][:2], True)
    assert await titles(agent, search="PHOTO") == ["photo.jpg"]
    assert await titles(agent, search="20%") == ["How warm is it?"]
    assert await titles(agent, search="2%w") == []
    assert await titles(agent, search="österREICH") == ["How warm is it?"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(agent.app.state.settings, "schedule_catch_up_minutes", -1)
        async with agent.app.state.db.session.begin() as session:
            (await session.get(Schedule, schedule["id"])).next_run_at = now()
        await agent.app.state.schedules._take(schedule["id"])
    entries = (await agent.call("GET", "/api/history", params={"kind": "scheduled"}))["entries"]
    assert [(e["note"][:6], e["empty"]) for e in entries] == [("Missed", True), ("No mai", False)]


async def test_counts_the_files_that_go_with_a_chat(agent, model):
    chat = await agent.new_chat()
    model.replies = [[call("create_document", filename="plan", format="md", content="- [ ] a")], "Done."]
    await agent.ask(chat, "Make a plan")
    entries = (await agent.call("GET", "/api/history"))["entries"]
    assert {e["kind"]: e.get("files") for e in entries} == {"chat": 1, "file": None}
    await agent.call("DELETE", f"/api/conversations/{chat}", 204)
    assert await titles(agent) == []


async def test_has_only_what_is_ones_own(make_agent, model, tmp_path):
    async with make_agent(dev_login_email="ann@example.com") as ann:
        await ann.upload("secret.txt", b"Mine")
    async with make_agent() as rico:
        assert await titles(rico) == []
