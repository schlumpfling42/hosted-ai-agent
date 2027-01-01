from hosted_agent.db import StoredFile

from .fakes import call
from .test_schedules import result, schedule

LIST = (
    "# Today\n\n- [ ] 9:00 **Dentist**\n- [x] Pay the bill\n  - [ ] Keep the [receipt](https://example.com)\n"
)


async def notes(agent) -> list[dict]:
    return await agent.call("GET", "/api/notes")


async def test_a_scheduled_checklist_opens_in_the_app(agent, model):
    await schedule(agent, model, prompt="Create a checklist. Save it as a file I can download.")
    model.replies = [[call("create_document", filename="list", format="md", content=LIST)], "It's ready."]
    [task] = await agent.call("GET", "/api/schedules")
    await agent.call("POST", f"/api/schedules/{task['id']}/run", 202)
    await result(agent, outcome="done")
    assert "can tick it off" in str(model.requests[-2]["messages"][-1])

    [listed] = await notes(agent)
    assert (listed["title"], listed["done"], listed["open"], listed["next"]) == (
        "Today",
        1,
        2,
        "9:00 Dentist",
    )
    path = f"/api/notes/{listed['id']}"
    note = await agent.call("GET", path)
    assert note["text"] == LIST

    ticked = LIST.replace("[ ] 9:00", "[x] 9:00")
    saved = await agent.call("PUT", path, json={"text": ticked, "version": note["version"]})
    assert (saved["done"], saved["next"]) == (2, "Keep the receipt")
    # Someone who still has the old version can't undo that.
    await agent.call("PUT", path, 409, json={"text": "x", "version": note["version"]})
    assert (await agent.call("GET", path))["text"] == ticked
    assert (await agent.call("GET", f"/api/files/{note['id']}/content")).text == ticked
    [file] = await agent.call("GET", "/api/files")
    assert file["size"] == len(ticked)


async def test_any_markdown_file_is_a_note(agent):
    file = await agent.upload("my_ideas.md", b"```\n- [ ] only code\n```\r\n- plain")
    await agent.upload("letter.txt", b"- [ ] no")
    [note] = await notes(agent)
    assert (note["id"], note["title"], note["open"], note["generated"]) == (file["id"], "my ideas", 0, False)
    await agent.call("GET", "/api/notes/nope", 404)
    await agent.call("DELETE", f"/api/files/{file['id']}", 204)
    assert await notes(agent) == []


async def test_the_agent_changes_a_note_from_another_chat(agent, model):
    file = await agent.upload("groceries.md", b"# Groceries\n- [ ] Milk\n- [ ] Eggs\n")
    id = file["id"]
    model.replies = [
        [call("list_notes")],
        [call("read_note", note_id=id)],
        [call("change_note", note_id=id, new_text="- [ ] Bread")],
        [call("change_note", note_id=id, old_text="- [ ] Milk", new_text="- [x] Milk")],
        [call("change_note", note_id=id, old_text="- [ ] ", new_text="")],
        [call("change_note", note_id="nope", new_text="x")],
        "Done.",
    ]
    events = await agent.ask(await agent.new_chat(), "Add bread, and I have the milk")
    results = [e for e in events if e["type"] == "tool_end"]
    assert [r["is_error"] for r in results] == [False, False, False, False, True, True]
    assert id in results[0]["text"] and "Eggs" in results[1]["text"]
    text = (await agent.call("GET", f"/api/notes/{id}"))["text"]
    assert text == "# Groceries\n- [x] Milk\n- [ ] Eggs\n- [ ] Bread\n"


async def test_notes_are_private_and_limited(make_agent):
    async with make_agent(max_storage_mb_per_user=1) as agent:
        file = await agent.upload("a.md", b"hi")
        note = await agent.call("GET", f"/api/notes/{file['id']}")
        assert await agent.app.state.notes.get("someone else", file["id"]) is None
        await agent.upload("big.bin", b"x" * 999_000)
        body = {"text": "x" * 2000, "version": note["version"]}
        await agent.call("PUT", f"/api/notes/{file['id']}", 422, json=body)
        assert (await agent.call("GET", f"/api/notes/{file['id']}"))["text"] == "hi"


async def test_boxes_in_an_answer_stay_ticked(agent, model):
    answer = "Two things today.\n\n```markdown\n- [ ] Call Ann\n- [ ] Pay the bill\n```"
    model.replies = [answer]
    chat = await agent.new_chat(quick=True)
    assert (await agent.ask(chat, "What is there to do?"))[-1]["note"] == "Two things today."
    message = (await agent.call("GET", f"/api/conversations/{chat}"))["messages"][-1]
    path = f"/api/conversations/{chat}/messages/{message['id']}/ticks"
    ticked = answer.replace("[ ] Call", "[x] Call")
    body = {"block": 0, "before": answer, "after": ticked}
    await agent.call("PUT", path, 422, json={**body, "after": ticked.replace("Ann", "Bob")})
    await agent.call("PUT", path, 404, json={**body, "block": 7})
    await agent.call("PUT", path, 204, json=body)
    await agent.call("PUT", path, 409, json=body)
    stored = await agent.call("GET", f"/api/conversations/{chat}")
    assert stored["messages"][-1]["blocks"][0]["text"] == ticked
    other = await agent.new_chat()
    await agent.call("PUT", f"/api/conversations/{other}/messages/{message['id']}/ticks", 404, json=body)

    # The agent knows what is done when the chat goes on.
    await agent.call("PATCH", f"/api/conversations/{chat}", json={"quick": False})
    model.replies = ["The bill."]
    await agent.ask(chat, "What is left?")
    assert "[x] Call Ann" in str(model.requests[-1]["messages"])


async def test_a_note_stays_while_another_chat_uses_it(agent, model):
    model.replies = [[call("create_document", filename="list", format="md", content="- [ ] Milk")], "Made."]
    first = await agent.new_chat()
    await agent.ask(first, "Make a list")
    uploaded = await agent.upload("mine.md", b"- [ ] Call Sam")
    [made] = [n for n in await notes(agent) if n["generated"]]
    model.replies = [
        [
            call("change_note", note_id=made["id"], new_text="- [ ] Eggs"),
            call("change_note", note_id=uploaded["id"], new_text="- [ ] Call Kim"),
        ],
        "Added.",
    ]
    second = await agent.new_chat(quick=True)
    await agent.ask(second, "Add eggs, and call Kim")

    await agent.call("DELETE", f"/api/conversations/{first}", 204)
    assert {n["name"] for n in await notes(agent)} == {"list.md", "mine.md"}
    # The one that someone uploaded isn't part of the quick prompt that changed it.
    [entry] = await agent.call("GET", "/api/quick")
    assert entry["files"] == 1
    await agent.call("DELETE", f"/api/conversations/{second}", 204)
    assert [n["name"] for n in await notes(agent)] == ["mine.md"]


async def test_a_note_on_its_own_survives_what_changes_it(agent, model):
    file = await agent.upload("list.md", b"- [ ] Milk")
    async with agent.app.state.db.session.begin() as session:
        # As left behind by a chat that was deleted when files still stayed.
        (await session.get(StoredFile, file["id"])).origin = "generated"
    model.replies = [[call("change_note", note_id=file["id"], new_text="- [ ] Eggs")], "Added."]
    chat = await agent.new_chat(quick=True)
    await agent.ask(chat, "Add eggs")
    [entry] = await agent.call("GET", "/api/quick")
    assert entry["files"] == 0
    await agent.call("DELETE", f"/api/conversations/{chat}", 204)
    assert len(await notes(agent)) == 1
