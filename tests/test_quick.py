import pytest

from hosted_agent import runs

from .fakes import call
from .test_home_assistant import home, settings, sign_in, state  # noqa: F401


async def start(agent, text: str) -> tuple[str, str]:
    chat = await agent.new_chat(quick=True)
    return chat, await agent.send(chat, text)


async def reply(agent, run: str, question: dict, text: str, status: int = 204) -> None:
    path = f"/api/runs/{run}/questions/{question['question_id']}"
    await agent.call("POST", path, status, json={"text": text})


async def history(agent) -> list[tuple[str, str, str]]:
    return [(q["title"], q["outcome"], q["note"]) for q in await agent.call("GET", "/api/quick")]


def told(request: dict) -> str:
    return str(request["messages"][-1]["content"])


async def test_checks_a_guess_then_acts_and_leaves_a_note(make_agent, model, home):  # noqa: F811
    home.states.append(state("light.matt", "on", "Matt’s room ceiling"))
    off = call("home_control", "c", devices=["light.matt"], action="turn_off")
    question = {"question": "Do you mean Matt’s room ceiling?", "options": ["Yes", "No"]}
    model.replies = [
        [call("home_devices", "a", search="Matts light")],
        [call("ask_user", "b", **question), {**off, "id": "early"}],
        [off],
        "Matt’s room ceiling is off.",
    ]
    async with make_agent(app=settings(home)) as agent:
        await sign_in(agent, home)
        chat, run = await start(agent, "Turn off Matts light")
        [asked] = await agent.asked(run, kind="question")
        assert (asked["text"], asked["options"]) == (question["question"], ["Yes", "No"])
        assert "light.matt" in told(model.requests[1])
        assert not home.calls, "nothing may happen before the answer"
        [entry] = await agent.call("GET", "/api/quick")
        assert (entry["outcome"], entry["waiting"]) == ("running", True)

        await agent.call("PATCH", f"/api/conversations/{chat}", 409, json={"quick": False})
        await reply(agent, run, asked, "Yes")
        events = await agent.events(run)
        await reply(agent, run, asked, "No", 409)
        assert events[-1]["note"] == "Matt’s room ceiling is off."
        assert home.calls == [("light.turn_off", {"entity_id": ["light.matt"]})]
        assert await history(agent) == [("Turn off Matts light", "done", "Matt’s room ceiling is off.")]
        assert await agent.call("GET", "/api/conversations") == []

        # It is over, but can go on as a normal chat.
        await agent.call("POST", f"/api/conversations/{chat}/messages", 409, json={"text": "And on"})
        await agent.call("PATCH", f"/api/conversations/{chat}", json={"quick": False})
        assert await history(agent) == []
        model.replies = ["Sure", "Yes"]
        await agent.ask(chat, "And on")
        assert "normal chat" in told(model.requests[-1])
        assert "ask_user" not in [t["function"]["name"] for t in model.requests[-1]["tools"]]
        await agent.ask(chat, "More")
        assert "normal chat" not in told(model.requests[-1])


async def test_a_question_written_as_text_waits_too(agent, model):
    model.replies = ["Which **room?**", "The kitchen is warm."]
    chat, run = await start(agent, "How warm is it?")
    [asked] = await agent.asked(run, kind="question")
    assert asked["written"]
    await reply(agent, run, asked, "Kitchen")
    assert (await agent.events(run))[-1]["status"] == "done"
    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert [m["role"] for m in stored["messages"]] == ["user", "assistant", "user", "assistant"]
    assert await history(agent) == [("How warm is it?", "done", "The kitchen is warm.")]


async def test_only_a_few_questions(agent, model):
    model.replies = [[call("ask_user", question="Which?")] for _ in range(4)] + ["I could not tell which."]
    _, run = await start(agent, "Do it")
    for count in (1, 2, 3):
        await reply(agent, run, (await agent.asked(run, count, "question"))[-1], "That one")
    events = await agent.events(run)
    assert [e["type"] for e in events].count("question") == 3
    assert "can't ask" in told(model.requests[-1])


@pytest.mark.parametrize("stop", [True, False])
async def test_ends_without_an_answer(agent, model, monkeypatch, stop):
    if not stop:
        monkeypatch.setattr(runs, "ANSWER_SECONDS", 0.05)
    model.replies = [[call("ask_user", question="Which lamp?")]]
    _, run = await start(agent, "Lamp off")
    await agent.asked(run, kind="question")
    if stop:
        await agent.call("POST", f"/api/runs/{run}/stop", 204)
    assert (await agent.events(run))[-1]["status"] == "stopped"
    assert await history(agent) == [
        ("Lamp off", "stopped", "Stopped." if stop else "No answer to: Which lamp?")
    ]
    assert len(model.requests) == 1


async def test_a_photo_can_have_a_longer_answer(agent, model):
    model.replies = ["**The trip is on May 4.**\n\n- Bring lunch", "It was May 4."]
    photo = await agent.upload("photo.jpg", b"\xff\xd8\x00")
    chat = await agent.new_chat(quick=True)
    events = await agent.ask(chat, "What is this?", (photo["id"],))
    picture, text = model.requests[0]["messages"][-1]["content"]
    assert picture["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "attached photo" in text["text"]
    assert events[-1]["note"] == "The trip is on May 4."
    assert await history(agent) == [("What is this?", "done", "The trip is on May 4.")]

    # The photo comes along when it goes on as a chat.
    await agent.call("PATCH", f"/api/conversations/{chat}", json={"quick": False})
    await agent.ask(chat, "When was it?")
    assert picture in model.requests[1]["messages"][1]["content"]


async def test_files_go_with_what_they_were_made_in(agent, model):
    def make(name: str) -> list:
        return [[call("create_document", filename=name, format="md", content="- [ ] a")], "Done."]

    async def names() -> set[str]:
        return {f["name"] for f in await agent.call("GET", "/api/files")}

    photo = await agent.upload("photo.jpg", b"\xff\xd8\x00")
    letter = await agent.upload("letter.txt", b"Dear Sam")
    model.replies = [*make("list"), *make("shared"), *make("plan"), "Read it."]
    quick, other, chat = [await agent.new_chat(quick=quick) for quick in (True, True, False)]
    await agent.ask(quick, "Make a list", (photo["id"],))
    await agent.ask(other, "Make a list")
    await agent.ask(chat, "Make a plan", (letter["id"],))
    [shared] = [f for f in await agent.call("GET", "/api/files") if f["name"] == "shared.md"]
    await agent.ask(chat, "Read this", (shared["id"],))
    counts = {e["id"]: e["files"] for e in await agent.call("GET", "/api/quick")}
    assert counts == {quick: 2, other: 0}
    assert (await agent.call("GET", f"/api/conversations/{quick}"))["files"] == 2

    await agent.call("DELETE", f"/api/conversations/{quick}", 204)
    assert await names() == {"letter.txt", "shared.md", "plan.md"}
    # It is also in the chat, and goes with the last place that it is in. What was uploaded for a chat stays.
    await agent.call("DELETE", f"/api/conversations/{other}", 204)
    assert await names() == {"letter.txt", "shared.md", "plan.md"}
    await agent.call("DELETE", f"/api/conversations/{chat}", 204)
    assert await names() == {"letter.txt"}
    folder = agent.app.state.files.directory
    assert {p.stem for p in folder.rglob("*") if p.is_file()} == {letter["id"]}
