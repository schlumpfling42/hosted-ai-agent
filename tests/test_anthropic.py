import json

from starlette.applications import Starlette
from starlette.responses import StreamingResponse
from starlette.routing import Route

from .conftest import free_port, serve

THINKING = {"type": "thinking", "thinking": "", "signature": "signed"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def reply(blocks: list[dict], stop: str) -> str:
    start = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": []}
    usage = {"input_tokens": 5, "output_tokens": 1}
    events = [{"type": "message_start", "message": {**start, "stop_reason": None, "usage": usage}}]
    for index, block in enumerate(blocks):
        if block["type"] == "text":
            empty, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
        elif block["type"] == "thinking":
            empty = {"type": "thinking", "thinking": "", "signature": ""}
            delta = {"type": "signature_delta", "signature": block["signature"]}
        else:
            empty = {**block, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        events += [
            {"type": "content_block_start", "index": index, "content_block": empty},
            {"type": "content_block_delta", "index": index, "delta": delta},
            {"type": "content_block_stop", "index": index},
        ]
    events.append({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 9}})
    events.append({"type": "message_stop"})
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


async def test_claude_turns_are_replayed_unchanged(make_agent):
    requests, replies = [], []

    async def messages(request):
        requests.append((await request.json(), request.headers["anthropic-beta"]))
        return StreamingResponse(iter([replies.pop(0)]), media_type="text/event-stream")

    port = free_port()
    claude = {
        "id": "claude",
        "provider": "anthropic",
        "model": "claude-opus-5-6",
        "api_key": "k",
        "base_url": f"http://127.0.0.1:{port}",
        "effort": "medium",
        "vision": True,
    }
    app = Starlette(routes=[Route("/v1/messages", messages, methods=["POST"])])
    async with serve(app, port), make_agent(app={"models": [claude]}) as agent:
        turn = [THINKING, {"type": "tool_use", "id": "toolu_1", "name": "list_files", "input": {}}]
        replies += [
            reply(turn, "tool_use"),
            reply([{"type": "text", "text": "One image"}], "end_turn"),
            reply([{"type": "text", "text": "cut"}, {**turn[1], "id": "toolu_2"}], "max_tokens"),
            reply([{"type": "text", "text": "ok"}], "end_turn"),
        ]
        image = await agent.upload("a.png", PNG)
        chat = await agent.new_chat()
        events = await agent.ask(chat, "What is here?", (image["id"],))
        assert events[-1]["status"] == "done"
        cut = await agent.ask(chat, "Go on")
        assert "length limit" in cut[-1]["error"]
        await agent.ask(chat, "And again")

    bodies = [body for body, _ in requests]
    assert "thinking-binding-controls-2026-08-01" in requests[0][1]
    assert bodies[0]["messages"][0]["content"][0]["type"] == "image"
    assert bodies[1]["messages"][1] == {"role": "assistant", "content": turn}
    assert bodies[1]["messages"][2]["content"][0]["tool_use_id"] == "toolu_1"
    for before, after in zip(bodies, bodies[1:], strict=False):
        assert after["system"] == before["system"] and after["tools"] == before["tools"]
        assert after["messages"][: len(before["messages"])] == before["messages"]
    assert bodies[3]["messages"][5]["content"] == [{"type": "text", "text": "cut"}], "drop cut-off calls"
