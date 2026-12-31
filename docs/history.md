# How the agent came to be

The service was built from December 29 to 31, 2026. This page lists what was added when, and the reasons behind the
choices, so that a later change doesn't undo one of them by accident. Dates are in Pacific time.

## What was added

| Date | What | Where |
|---|---|---|
| Dec 29 | LibreChat was studied as a possible base. The decision was to build an own service on FastAPI with its concepts, and none of its code. | |
| Dec 29 | Agent service: Google sign-in, chats, files, plugins, documents, MCP connectors, and a plain web page | `fa00e63` |
| Dec 29 | Web UI in SvelteKit, which replaced the plain page | `a98f125` |
| Dec 29 | Any server with the OpenAI chat completions API as the default, instead of Claude | `3c1ffc9` |
| Dec 29 | New look, live progress, installable as an app | `78603ba` |
| Dec 29 | Web search through SearXNG | `6eada06` |
| Dec 29 | Questions before connector tools are used | `fda2099` |
| Dec 29 | Running under a path, and with an existing SearXNG. First install on a server. | `d07c84e` |
| Dec 29 | PostgreSQL with Docker Compose, and a tool that copies the data over from SQLite | `8131e24` |
| Dec 29 | Home Assistant plugin, with an account for each person | [PR 1](https://github.com/schlumpfling42/hosted-ai-agent/pull/1) |
| Dec 29 | Voice input | [PR 2](https://github.com/schlumpfling42/hosted-ai-agent/pull/2) |
| Dec 29 | Setting for how much the model thinks | [PR 3](https://github.com/schlumpfling42/hosted-ai-agent/pull/3), [PR 4](https://github.com/schlumpfling42/hosted-ai-agent/pull/4) |
| Dec 29 | Receiving files from Android's share menu | [PR 5](https://github.com/schlumpfling42/hosted-ai-agent/pull/5) |
| Dec 31 | Quick prompts and their history | [PR 6](https://github.com/schlumpfling42/hosted-ai-agent/pull/6) |
| Dec 31 | Start page with tiles | [PR 7](https://github.com/schlumpfling42/hosted-ai-agent/pull/7) |
| Dec 31 | Quick prompts in a small panel | [PR 8](https://github.com/schlumpfling42/hosted-ai-agent/pull/8) |
| Dec 31 | Gmail and Google Calendar | [PR 9](https://github.com/schlumpfling42/hosted-ai-agent/pull/9) |
| Dec 31 | Scheduled tasks | [PR 11](https://github.com/schlumpfling42/hosted-ai-agent/pull/11) |

## Why it is built this way

- **An own service instead of LibreChat.** The goal was an own product with a plugin system, not a rebranded one.
- **One process, and the UI built into it.** Answers in progress are held in memory, so there must be exactly one server
  process. Node.js is needed only to build the UI.
- **The path is built into the UI.** That lets the agent share an address with another app. The price is a new build when
  the path changes, and that apps on one address have to trust each other.
- **Questions before risky steps.** A web page or a mail can contain text that tries to steer the agent. So connector
  tools, addresses that the agent made up, and risky devices wait for a yes on the screen. Speech can't give it.
- **Every change to mail or calendar asks, each time.** There is no "Always allow" for these, on purpose.
- **Google's own MCP servers for Gmail and Calendar.** Google's terms require them for AI agents, which is why this isn't
  a plugin on the normal APIs.
- **Each person has their own accounts.** The agent gets the rights that this person has in Home Assistant or at Google,
  and never sees a password.
- **Home Assistant is a general plugin.** Everything about one particular home is in `config.yaml`, outside the
  repository.
- **Speech runs on the own server.** The speech recognition in the browser may send recordings to its maker. It also runs
  on the processor, so the graphics memory stays free for the model.
- **PostgreSQL in Docker, SQLite outside.** Trying it on a PC needs no database server.
- **Closing a quick prompt that waits for an answer cancels it.** Work that needs no answer goes on. `dismissed()` in
  `quick/+page.svelte` decides this.
- **A scheduled task waits for a yes instead of going on without one.** Nobody is there when it runs, and the rule about
  risky steps stays the same. It gives up after 12 hours, or when the task's next run starts.
- **A task that was missed by more than an hour is skipped.** Something meant for six in the morning, such as switching a
  device, can be wrong in the afternoon.

## Considered and left out

- **Remembering what a vague name meant** in a quick prompt. The agent asks again the next time.
- **Spoken answers and a wake word.** Answers are text.
- **Attachments in mail.** The agent can't send them yet.
- **OpenAI's GPT-6 models.** They take tools only through the newer Responses API, which the service doesn't use.
- **Notifications on the phone** when a scheduled task has a result. It waits on the start page instead.

Reminders are an idea for later. The start page has room for more tiles, and nothing is built for them yet.
