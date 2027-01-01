import asyncio
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from hosted_agent import schedules
from hosted_agent.db import Schedule, now
from hosted_agent.schedules import Timing, first_line

from .conftest import free_port, serve
from .fakes import call, mcp_server

BERLIN = ZoneInfo("Europe/Berlin")
MORNING = {"title": "Morning mail", "prompt": "Sum up my mail", "times": ["06:00"]}


def local(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=BERLIN)


@pytest.mark.parametrize(
    "timing, after, expected",
    [
        ({}, local(2027, 1, 1, 5, 59), local(2027, 1, 1, 6)),
        ({}, local(2027, 1, 1, 6), local(2027, 1, 2, 6)),
        ({"times": ["18:00", "06:00"]}, local(2027, 1, 1, 7), local(2027, 1, 1, 18)),
        # January 1 is a Friday.
        ({"days": ["mon", "fri"]}, local(2027, 1, 1, 7), local(2027, 1, 4, 6)),
        ({"days": ["fri"]}, local(2027, 1, 1, 7), local(2027, 1, 8, 6)),
        ({"day_of_month": 31}, local(2027, 1, 31, 7), local(2027, 2, 28, 6)),
        ({"day_of_month": 1}, local(2027, 1, 1, 7), local(2027, 2, 1, 6)),
        ({"date": date(2028, 5, 1)}, local(2027, 1, 1), local(2028, 5, 1, 6)),
        ({"date": date(2027, 1, 1)}, local(2027, 1, 1, 7), None),
        # Six stays six when the clocks change, and a time that is skipped that night comes an hour later.
        ({}, local(2027, 3, 27, 7), datetime(2027, 3, 28, 4, tzinfo=UTC)),
        ({"times": ["02:30"]}, local(2027, 3, 27, 7), datetime(2027, 3, 28, 1, 30, tzinfo=UTC)),
        # The hour that comes twice counts once.
        ({"times": ["02:30"]}, datetime(2027, 10, 31, 0, 30, tzinfo=UTC), local(2027, 11, 1, 2, 30)),
    ],
)
def test_next_run(timing, after, expected):
    assert Timing(**{"times": ["06:00"], **timing}).next(BERLIN, after) == expected


def test_first_line():
    assert first_line("\n## **Three** mails matter\n1. The bank") == "Three mails matter"
    assert first_line("```markdown\n- [ ] Call Ann\n```") == "Call Ann"


async def tasks(agent) -> list[dict]:
    return await agent.call("GET", "/api/schedules")


async def schedule(agent, model, **changes) -> dict:
    """Ask for a task in a quick prompt."""
    model.replies += [[call("schedule_task", **{**MORNING, **changes})], "It runs every morning."]
    chat = await agent.new_chat(quick=True)
    body = {"text": "Sum up my mail every morning at 6", "time_zone": "America/Los_Angeles"}
    path = f"/api/conversations/{chat}/messages"
    run = (await agent.call("POST", path, 202, json=body))["run_id"]
    assert (await agent.events(run))[-1]["status"] == "done"
    return (await tasks(agent))[-1]


async def make_due(agent, task: dict, late: timedelta = timedelta()) -> None:
    service = agent.app.state.schedules
    async with service.db.session.begin() as session:
        (await session.get(Schedule, task["id"])).next_run_at = now() - late
    service._changed.set()


async def result(agent, count: int = 1, **expected) -> dict:
    """Wait for the newest result to look like this."""
    async with asyncio.timeout(10):
        while True:
            [task] = await tasks(agent)
            found = task["results"]
            if len(found) == count and expected.items() <= found[0].items():
                return found[0]
            await asyncio.sleep(0.02)


async def test_asked_for_and_then_done_by_itself(agent, model):
    task = await schedule(agent, model)
    assert (task["title"], task["prompt"], task["paused"]) == ("Morning mail", "Sum up my mail", False)
    planned = datetime.fromisoformat(task["next_run_at"])
    zone = ZoneInfo("America/Los_Angeles")
    assert (planned.astimezone(zone).hour, task["time_zone"]) == (6, zone.key)
    assert "first" not in task and str(planned.astimezone(zone).date()) in str(model.requests[-1]["messages"])

    model.replies = ["**Two** mails matter.\n\n1. The bank\n2. The school"]
    await make_due(agent, task)
    done = await result(agent, outcome="done")
    assert (done["note"], done["unread"], done["title"]) == ("Two mails matter.", True, "Morning mail")
    offered = [t["function"]["name"] for t in model.requests[-1]["tools"]]
    assert not {"schedule_task", "change_scheduled_task", "ask_user"} & set(offered)
    assert (await tasks(agent))[0]["next_run_at"] == task["next_run_at"]
    assert [q["title"] for q in await agent.call("GET", "/api/quick")] == [
        "Sum up my mail every morning at 6"
    ]
    assert await agent.call("GET", "/api/conversations") == []

    path = f"/api/conversations/{done['id']}"
    stored = await agent.call("GET", path)
    assert stored["messages"][-1]["blocks"][0]["text"].endswith("2. The school")
    await agent.call("PATCH", path, json={"unread": False})
    assert not (await result(agent))["unread"]

    # It can go on as a chat, which outlives the task.
    await agent.call("PATCH", path, json={"quick": False})
    await agent.call("DELETE", f"/api/schedules/{task['id']}", 204)
    assert await tasks(agent) == []
    model.replies = ["The bank wants a form."]
    assert (await agent.ask(done["id"], "What does the bank want?"))[-1]["status"] == "done"


async def test_missed_while_the_service_was_off(agent, model):
    task = await schedule(agent, model)
    model.replies = ["A little late."]
    await make_due(agent, task, timedelta(minutes=50))
    await result(agent, 1, outcome="done")
    await make_due(agent, task, timedelta(hours=3))
    missed = await result(agent, 2, outcome="stopped")
    assert missed["note"].startswith("Missed") and missed["unread"]


async def test_waits_for_a_yes(make_agent, model):
    port = free_port()
    app = {"mcp_servers": {"notes": {"url": f"http://127.0.0.1:{port}/mcp", "headers": {"x": "y"}}}}
    server = mcp_server(f"http://127.0.0.1:{port}").streamable_http_app()
    async with serve(server, port), make_agent(app=app) as agent:
        task = await schedule(agent, model)

        def add_note(request: dict) -> list[dict]:
            [name] = [t["function"]["name"] for t in request["tools"] if "add_note" in t["function"]["name"]]
            return [call(name, title="Milk")]

        model.replies = [add_note, add_note, "Noted."]
        await make_due(agent, task)
        await result(agent, waiting=True)
        # The next run takes over from one that still waits.
        await make_due(agent, task)
        waiting = await result(agent, 2, waiting=True)
        [task] = await tasks(agent)
        assert task["results"][1]["note"] == "It waited for your answer until the next run."
        run = (await agent.call("GET", f"/api/conversations/{waiting['id']}"))["run_id"]
        await agent.answer(run, (await agent.asked(run))[0], "once")
        assert (await result(agent, 2, outcome="done"))["note"] == "Noted."


async def test_says_what_is_missing(make_agent, model):
    app = {"mcp_servers": {"mail": {"label": "Mail", "url": f"http://127.0.0.1:{free_port()}/mcp"}}}
    async with make_agent(app=app) as agent:
        await schedule(agent, model)
        model.replies = ["I could not read your mail."]
        [task] = await tasks(agent)
        started = await agent.call("POST", f"/api/schedules/{task['id']}/run", 202)
        assert (await result(agent, outcome="done"))["id"] == started["conversation_id"]
        assert "Mail is not available" in str(model.requests[-1]["messages"][-1])


async def test_pausing_and_editing(agent, model):
    task = await schedule(agent, model)
    path = f"/api/schedules/{task['id']}"
    await agent.call("PATCH", path, 204, json={"paused": True})
    [paused] = await tasks(agent)
    assert (paused["paused"], paused["paused_until"], paused["next_run_at"]) == (True, None, None)

    zone = ZoneInfo("America/Los_Angeles")
    until = (now().astimezone(zone) + timedelta(days=10)).replace(hour=0, minute=0, second=0, microsecond=0)
    body = {"paused": True, "paused_until": until.replace(tzinfo=None).isoformat()}
    await agent.call("PATCH", path, 204, json=body)
    [paused] = await tasks(agent)
    assert paused["paused"]
    assert datetime.fromisoformat(paused["next_run_at"]) == until.replace(hour=6)
    assert datetime.fromisoformat(paused["paused_until"]) == until

    await agent.call("PATCH", path, 204, json={"paused": False})
    assert (await tasks(agent))[0]["next_run_at"] == task["next_run_at"]

    timing = {"times": ["07:30"], "days": ["sat"]}
    body = {"title": "Weekend", "prompt": "Do less", "timing": timing, "time_zone": "Europe/Berlin"}
    await agent.call("PATCH", path, 204, json=body)
    [changed] = await tasks(agent)
    start = datetime.fromisoformat(changed["next_run_at"]).astimezone(BERLIN)
    assert (changed["title"], changed["prompt"], start.weekday(), start.hour) == ("Weekend", "Do less", 5, 7)

    over = {"timing": {"times": ["07:30"], "date": "2020-01-01"}}
    await agent.call("PATCH", path, 409, json=over)
    for wrong in ({"time_zone": "Mars"}, {"timing": {"times": ["25:00"]}}, {"timing": {"times": []}}):
        await agent.call("PATCH", path, 422, json=wrong)
    assert await tasks(agent) == [changed]
    await agent.call("DELETE", "/api/schedules/nope", 404)


async def test_changing_by_asking(agent, model):
    task = await schedule(agent, model, days=["mon"])
    id = task["id"]
    tomorrow = (now() + timedelta(days=2)).date().isoformat()
    model.replies = [
        [call("list_scheduled_tasks")],
        [call("change_scheduled_task", task_id=id, times=["07:00"], paused_until=tomorrow)],
        [call("change_scheduled_task", task_id=id, paused_until="2020-01-01")],
        [call("change_scheduled_task", task_id=id, times=["7am"])],
        [call("change_scheduled_task", task_id="nope", title="x")],
        "At seven from now on.",
    ]
    chat = await agent.new_chat()
    events = await agent.ask(chat, "Make it 7, and pause it until then")
    results = [e for e in events if e["type"] == "tool_end"]
    assert [r["is_error"] for r in results] == [False, False, True, True, True]
    assert id in results[0]["text"]
    [changed] = await tasks(agent)
    assert (changed["timing"]["times"], changed["timing"]["days"]) == (["07:00"], ["mon"])
    assert changed["paused"] and changed["paused_until"]

    model.replies = [[call("delete_scheduled_task", task_id=id)], "Gone."]
    await agent.ask_and_allow(chat, "Delete it", 1)
    assert await tasks(agent) == []


async def test_outside_text_cannot_schedule_by_itself(agent, model):
    model.replies = [
        [call("web_search", query="news")],
        [call("schedule_task", **MORNING)],
        "Not done.",
    ]
    run = await agent.send(await agent.new_chat(), "What's new?")
    await agent.answer(run, (await agent.asked(run))[0], "deny")
    await agent.events(run)
    assert await tasks(agent) == []


async def test_limits(agent, model, monkeypatch):
    monkeypatch.setattr(schedules, "MAX_SCHEDULES", 1)
    await schedule(agent, model)
    model.replies = [[call("schedule_task", **MORNING)], "There are too many."]
    events = await agent.ask(await agent.new_chat(), "Another")
    assert "already 1" in next(e for e in events if e["type"] == "tool_end")["text"]


async def test_not_for_people_who_lost_access(agent, model):
    task = await schedule(agent, model)
    agent.app.state.settings.dev_login_email = ""
    await make_due(agent, task)
    await asyncio.sleep(0.3)
    agent.app.state.settings.dev_login_email = "rico@example.com"
    assert (await tasks(agent))[0]["results"] == []


async def test_cleaning_up_results(agent, model):
    task = await schedule(agent, model)
    path = f"/api/schedules/{task['id']}"
    for count in (1, 2, 3):
        model.replies = [
            [call("create_document", filename=f"list{count}", format="md", content="- [ ] a")],
            f"Result {count}.",
        ]
        await agent.call("POST", f"{path}/run", 202)
        await result(agent, count, outcome="done")
    [task] = await tasks(agent)
    newest, middle, oldest = task["results"]

    await agent.call("DELETE", f"/api/conversations/{oldest['id']}", 204)
    # One that began later than what the person saw stays, and so does one that is still going.
    await agent.call("DELETE", f"{path}/results", 204, params={"until": middle["created_at"]})
    assert (await result(agent, 1))["id"] == newest["id"]
    model.hold.clear()
    model.replies = ["Still going."]
    started = await agent.call("POST", f"{path}/run", 202)
    until = {"until": (now() + timedelta(minutes=1)).isoformat()}
    await agent.call("DELETE", f"{path}/results", 204, params=until)
    assert (await result(agent, 1, running=True))["id"] == started["conversation_id"]
    model.hold.set()
    await result(agent, 1, outcome="done")
    await agent.call("DELETE", f"{path}/results", 204, params=until)
    [task] = await tasks(agent)
    assert task["results"] == [] and task["next_run_at"]
    assert len(await agent.call("GET", "/api/files")) == 3

    await agent.call("DELETE", f"{path}/results", 422)
    await agent.call("DELETE", "/api/schedules/nope/results", 404, params=until)
