# Hosted AI agent

A self-hosted AI agent service built on FastAPI, with a web UI in SvelteKit that installs as an app on phones. People
sign in with Google, chat with an agent, and give it files, plugins and connectors to work with.

- **Sign-in:** Google, limited to the email addresses or domains that you allow. Login sessions can be listed and
  revoked.
- **Quick prompts:** one request, such as "Turn off Matt's light". The agent may ask a short question
  or two, does it, and leaves a note in the history.
- **Photos:** take a picture of a letter, a plant or a label, and ask about it.
- **Scheduled tasks:** "Check my mail every morning at 6 and tell me what is important". The agent does it by itself,
  and keeps the result for you.
- **Lists and notes:** every Markdown file, such as a checklist that the agent writes each morning, opens in the app, where
  you tick things off and edit it.
- **Notifications:** your phone or computer tells you about an answer, a result or a question that you haven't seen, also
  while the app is closed.
- **Chats:** stored in a database. An answer keeps going if you close the tab, and is there when you return.
- **Files:** uploads and generated files, with text extraction for PDF, Word, Excel, PowerPoint and text formats.
- **Plugins:** a Python file in `plugins/`, or an installed package. Document generation (Word, PDF, Excel,
  PowerPoint) and web search are built in.
- **Web search:** through your own [SearXNG](https://docs.searxng.org), which comes with the Docker setup. The agent can
  read the pages that it finds.
- **Home Assistant:** find and control the devices in your home, with each person's own account.
- **Gmail and Google Calendar:** find mail and events, and send or change them after you say yes.
- **Voice:** say what you want instead of typing it. Your own server turns the speech into text.
- **Connectors:** MCP servers, with an OAuth sign-in for each person. The operator can share some, and people can add
  their own.
- **Models:** any server that speaks the OpenAI chat completions API, such as llama.cpp, Ollama or vLLM.

To set it up on a server from scratch, follow [docs/setup.md](docs/setup.md). It also covers updates, backups and
problems. [docs/history.md](docs/history.md) tells how the service came to be, and why it is built this way.

## Run it

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), and [Node.js](https://nodejs.org) 22.17 or later to
build the web UI.

```
uv sync
cp .env.example .env                  # then fill it in
cp config.example.yaml config.yaml    # then pick your models
npm --prefix frontend ci
npm --prefix frontend run build       # again after each update
uv run --env-file .env uvicorn hosted_agent.main:create_app --factory
```

Open http://localhost:8000. To try it before setting up Google, put your address in `DEV_LOGIN_EMAIL`. That works
only while `BASE_URL` is localhost.

### Model server

Set `MODEL_BASE_URL`, `MODEL_NAME` and `MODEL_API_KEY` in `.env`. To offer several models, list them in `config.yaml`.
The model has to support tool calls. OpenAI's own GPT-6 models don't work yet, because they take tools only through
OpenAI's newer Responses API.

`MODEL_EFFORT` sets how much the model thinks before each step, or `effort` for a model in `config.yaml`. New installs
start with `low`, which is faster. If hard questions get weak answers, try `high`. Servers differ in the values that they
take, and some models take none. Leave it empty then, and the server decides.

### Web search

With `COMPOSE_PROFILES=searxng` in `.env`, Docker Compose runs SearXNG next to the agent. If you run the agent outside
Docker, start only SearXNG with `docker compose up -d searxng`, and set `SEARXNG_URL=http://localhost:8888` in `.env`.
To use a SearXNG that you already have, set `SEARXNG_URL` to its address and remove `COMPOSE_PROFILES`. It needs `json`
under `search.formats` in its settings.

SearXNG asks public search engines, which can block an address that searches a lot. To choose engines, edit
[`searxng/settings.yml`](searxng/settings.yml). The agent reads only public `https` pages, never your private network.
See also [what the agent asks first](#what-the-agent-asks-first).

### Voice input

With `speech` in `COMPOSE_PROFILES` and `SPEECH_BASE_URL=http://speech:8000/v1` in `.env`, Docker Compose runs
[Speaches](https://speaches.ai), and the message box gets a microphone. It downloads the speech model at its first
start. Any other server with the OpenAI transcriptions API works too.

Press the microphone and speak. The message is sent when you pause. If there is already something in the message box,
your words are added to it and nothing is sent. To check every message first, switch on "Check speech before sending"
on the Account page. Your words then appear while you speak, and wait for you to correct and send them. The agent still asks on the screen before
[risky actions](#what-the-agent-asks-first), and speech can't answer that question.

On Android, "Use this phone's speech recognition" on the Account page lets the phone listen instead. It takes no work
from your server, but the phone may send the audio to Google, and it doesn't know the names of your devices. If the
phone can't do it, the speech server takes over.

Otherwise recordings go only to the speech server, and the agent doesn't store them. Browsers allow the
microphone only on `https` addresses and on localhost.

If it often gets words wrong:

- Set `SPEECH_LANGUAGE`, such as `en`, if everyone speaks the same language.
- Set `SPEECH_MODEL` to `deepdml/faster-whisper-large-v3-turbo-ct2`. It makes fewer mistakes, but needs 2 GB of memory
  and more time.
- Sign in to Home Assistant on the Connectors page. The speech server then gets the names of your devices and rooms, and
  recognizes them much better.

### Quick prompts

The start page offers a quick prompt or a chat. A quick prompt opens in a small panel. If the agent isn't sure what you
mean, it checks its guess, with answers to tap. You can also type or speak the answer. It asks three questions at most,
and gives up when one goes unanswered for ten minutes.

Close the panel at any time: with the cross, by pressing next to it, or with Escape or the back button. Work in progress
goes on. If the agent was waiting for an answer, closing the panel cancels the request.

What you asked and what came of it is in the [history](#history). "Continue as a chat" turns an entry into a normal chat.
For longer work, or with files, start with "New chat".

How well it guesses depends on the model. Good names in Home Assistant, or under `devices` in `config.yaml`, save questions.

### Photos

"Photo" on the start page or in a quick prompt opens the camera, and so does the camera button in the menu on a computer.
The photo then appears in the same panel as a quick prompt: tap a suggestion, or type or say what to do with it. "Ask more about it" asks something else about the same photo, and
"Continue as a chat" takes it along. "Choose a picture" takes one that you already have.

Until you send something, "Prompt" and "Photo" at the top of the panel switch between the two. What you typed and the
photo both stay, and a prompt goes out without the photo.

"Photo" appears only if a model has `vision: true` in `config.yaml` and can look at pictures. The photo is made smaller
and loses the place where it was taken before it leaves the phone. It is uploaded with the first question about it, and is
then on the "Files" page, where you can delete it.

### Scheduled tasks

Say what should happen and when, in a quick prompt or a chat: every day, on some days of the week, once a month, or once.
In the same way, ask the agent to change, pause or delete a task. The "Scheduled" page does all that too, and has the
results. A pause ends on a date, or when you resume the task. Deleting a task deletes its results
and the files that they made.

To clean up, press the trash can next to a result, or "Delete all results" below them. Files and lists that a result made
go with it, and so they do with a chat or a quick prompt. If there are any, you are asked once more. What stays is a file
that is also in another chat or was changed from there, a file that you uploaded for a chat, and a run that is still going.

- **Times** are in the time zone that your browser had when you set up the task. You can change it under "Edit".
- **Questions:** nobody is there to say yes, so a task that needs [your permission](#what-the-agent-asks-first) waits for
  up to 12 hours, or until its next run. The start page shows that, and you get a [notification](#notifications). Without a yes, that step isn't done.
  Tools under "Always allow" need no question here either.
- **If the service was off** at the time, the task runs when it is back, if that is within an hour. Otherwise the
  results say that it was missed. `SCHEDULE_CATCH_UP_MINUTES` in `.env` changes the hour.
- A task starts fresh each time. It doesn't see the chat that it comes from, or its own earlier results.

### Lists and notes

Any answer can contain a checklist, in a chat, a quick prompt or the result of a scheduled task. Tick things off right in
the answer. The ticks are stored with it, so you see them on every device, and so does the agent when you go on with the
chat. For a list that you want to keep and change over time, ask for a file.

Every Markdown file opens in a small panel: one that the agent made in a chat, a quick prompt or a scheduled task, and one
that you uploaded. Tick things off, add to the list, or press the pencil to edit all of it. Changes are saved at once, and
the file can still be downloaded.

The start page has the two that were changed last, and the "Files" page has all of them. The agent knows them too, so you
can say "Add milk to my groceries list" in any chat.

To get a checklist every morning, say "Every morning at 6, check my mail and calendar, and make a checklist for the day".
It is in the result of each run, and goes when you delete the result.

### History

"History" has everything in one list, the newest first: chats, quick prompts, results of scheduled tasks, and files. Press
one of the kinds at the top to see only those, or type to find something by its title, its answer's first lines or its
file name. Press an entry to open it. Files other than Markdown are downloaded. The trash can deletes an entry as it does
on the other pages, and asks first if it is a chat or if files go with it.

### Notifications

The app keeps track of what you haven't seen: answers in chats, results of quick prompts and scheduled tasks, and
questions that the agent waits with. They are at the top of the start page and on the "Notifications" page. On a phone,
their number is on the Home button at the bottom of every page. Something counts as seen once it was on the screen of
any of your devices, or when you press its check mark.

To be told while the app is closed, press "Turn on" on the start page, or use the switch on the "Notifications" page. Do
this on each device. A test notification arrives at once. From then on you get one whenever something new isn't on a
screen within five seconds. Pressing it opens the answer or the question. Signing out ends this for the device.

- It needs an `https` address, like installing the app. There is nothing to set up on the server, but it has to reach the
  push service of the browser's maker, such as `fcm.googleapis.com` for Chrome.
- Messages are encrypted, so the push service can't read them. But they show how the answer begins, also on the lock
  screen. Android's settings can hide that.
- On an iPhone, add the app to the Home Screen first.
- If you change `SECRET_KEY`, notifications work again on a device after you have opened the app there.

### Home Assistant

Add a `home-assistant` section under `plugins` in `config.yaml`. Only `url` is required. See
[`config.example.yaml`](config.example.yaml) for the settings that describe your home: which devices the agent may see,
which it may only read, which it has to ask about, and better names for them. A pattern is an id with `*` in it, or
`area:` and the name of a room.

Everyone then signs in to Home Assistant on the Connectors page, and the agent has the rights of that account. It never
sees the password. To take the access away, press "Sign out" there, or remove the agent in your Home Assistant profile.

`url` can be a private address. From Docker, a Home Assistant on the same machine is at
`http://host.docker.internal:8123`, if the machine's firewall lets containers in.

### Google sign-in

In the [Google Cloud console](https://console.cloud.google.com/apis/credentials), create an OAuth client ID of the
type "Web application" with the redirect URI `<BASE_URL>/auth/callback`. Put its ID and secret in `.env`, and list who
may sign in under `ALLOWED_EMAILS` or `ALLOWED_DOMAINS`. While both are empty, nobody can.

### Gmail and Google Calendar

The agent uses [Google's own MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers), which
[Google requires](https://workspace.google.com/terms/ai-tools/) for AI agents. It reads mail and events without asking.
It asks before every draft, mail and change to an event, and there is no "Always allow" for these. Google may ask once
more, for example before mail goes out, and that question appears in the chat too.

1. In the [Google Cloud console](https://console.cloud.google.com/auth/clients), create a second OAuth client of the type
   "Web application", with "Use this client for an AI-powered agent" switched on. The one for signing in to this service
   can't be used. Its redirect URI is
   `<BASE_URL>/api/connectors/oauth/shared/89a8000a68d759c68bfaeab5056d6734/callback`, for both connectors.
2. In the same project, enable the Gmail API, the Gmail MCP API, the Google Calendar API and the Calendar MCP API.
3. Put the client's ID and secret in `.env` as `GOOGLE_AGENT_CLIENT_ID` and `GOOGLE_AGENT_CLIENT_SECRET`.
4. Copy the `gmail` and `google-calendar` sections from [`config.example.yaml`](config.example.yaml) to `mcp_servers` in
   `config.yaml`, and restart.
5. Everyone who wants to use them presses "Sign in" on the Connectors page.

Who can sign in depends on the project's [audience](https://support.google.com/cloud/answer/15549945) at Google.
"Personal" is the easiest, but only for the Google account that owns the project. "External" is for several people.
Publish the app then, because in "Testing" every sign-in ends after seven days. Google shows a warning about an
unverified app, and lets in 100 people at most.

### Docker

```
docker compose up -d --build
```

Set `POSTGRES_PASSWORD` in `.env` first. Chats and accounts are in a PostgreSQL that only the agent can reach, in the
`postgres-data` volume. Files and connector sign-ins are in the `agent-data` volume. To back up the database:

```
docker compose exec -T postgres pg_dump -U agent agent > agent.sql
```

`compose.yaml` publishes port 8000 on the server itself only, so put
a reverse proxy with HTTPS in front, and set `BASE_URL` to the public address. Google requires HTTPS for any address
except localhost.

The service can share an address with other apps, under a path such as `https://example.com/agent`. Put the path in
`BASE_URL`, build again, and let the proxy pass the path on unchanged. For nginx, inside the `server` block:

```
location /agent/ {
    proxy_pass http://127.0.0.1:8000;  # Without a path or a slash at the end.
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_buffering off;               # Answers appear while they are written.
    proxy_request_buffering off;
    client_max_body_size 60m;          # A little more than MAX_UPLOAD_MB.
}
```

Apps on one address can reach each other in the browser, so share it only with apps that you trust.

### Install it on a phone

Open the service's `https` address in Chrome on Android, and pick "Install app" in the menu of the page or of Chrome. It
then has its own icon and opens in full screen. Browsers install apps only from an `https` address with a certificate
that they trust.

The installed app is also in Android's share menu. Share files, text or a link to it from any other app, and they wait in
the message box of a new chat until you send them. If you installed the app before it could do this, remove it and
install it again, or wait a few days until Chrome updates it. iPhones don't offer this to web apps.

## Write a plugin

Copy [`examples/plugins/word_count.py`](examples/plugins/word_count.py) to `plugins/` and restart. A plugin is a class
with methods marked `@tool`. Each takes a context, which can read and save files in the current chat, and a pydantic
model that describes the arguments. Settings under `plugins: <name>:` in `config.yaml` arrive in `self.config`.

A plugin for a service where people have their own accounts extends `AccountPlugin`. It then appears on the Connectors
page, where people sign in. See [`home_assistant.py`](hosted_agent/plugins/home_assistant.py).

Plugins run inside the service with all of its rights, so install only code that you trust.

## Connectors

Shared connectors go in `config.yaml`. See [`config.example.yaml`](config.example.yaml) for servers that use OAuth, a
fixed token, or a local process. Anyone who is signed in can add more by URL, with these limits:

- They must be public `https` addresses, so nobody can reach your private network through the service. Set
  `ALLOW_PRIVATE_USER_CONNECTORS=true` to lift this if you trust everyone who can sign in.
- They can't start processes or use the server's environment variables.

For a shared connector, `free_tools` and `ask_tools` pick the tools that the agent gets, and which of them need a yes for
every call.

Tokens are encrypted with `SECRET_KEY`. If you change it, everyone has to sign in to their connectors again.

## What the agent asks first

- **Connector tools:** the agent asks in the chat before each call, and shows what it is about to send. "Always
  allow" stops the question for that tool, and "Ask again" on the Connectors page brings it back.
  In `config.yaml`, tools under `free_tools` never ask, and tools under `ask_tools` ask every time.
- **Web pages:** a page can try to talk the agent into putting private data into an address. So the agent asks before it
  opens an address that it wrote itself, in any chat with files, or data from connectors and most plugins. It doesn't ask for addresses that you
  or a search result gave it.
- **Your home:** the agent asks before it unlocks, disarms, or opens a garage door, a gate or a valve, and before
  anything under `ask` in the settings. After it has used the web or a connector in a chat, it asks before every action
  in your home.
- **Scheduled tasks:** the agent asks before it deletes one. After it has used the web or a connector in a chat, it also
  asks before it sets one up or changes one.
- **Plugins:** `@tool(..., ask=True)` makes the agent ask before each call, and `context.ask()` in the middle of one.

A question waits up to 12 hours, also with the page closed. In a quick prompt it waits ten minutes. Restarting the service ends the answer that it belongs to.
What the agent searches for goes to public search engines without a question.

## How it fits together

| File | Role |
|---|---|
| `main.py` | Puts the app together, and serves the built web UI |
| `auth.py` | Google sign-in and login sessions |
| `api.py` | HTTP API for the web UI |
| `runs.py` | The agent loop, streaming, stopping |
| `quick.py` | What the agent is told in a quick prompt, and its limits |
| `schedules.py` | Scheduled tasks: when they run, running them, and the agent's tools for them |
| `providers/` | One file for each kind of model API |
| `connectors.py`, `network.py` | MCP servers, their OAuth, and the private-address check |
| `accounts.py` | Sign-ins to the services that plugins work with |
| `notifications.py`, `push.py` | What people haven't seen, and telling their devices about it |
| `speech.py` | Speech to text for voice input |
| `files.py` | File storage and text extraction |
| `notes.py` | Markdown files that people tick off and edit, and the agent's tools for them |
| `plugins/` | The plugin interface, the loader, and the built-in plugins |

The web UI is in `frontend/`. It runs in the browser only, so Node.js is needed to build it but not to run the service.
`npm run build` writes it to `hosted_agent/static`.

Run exactly one server process, because runs in progress are held in memory. The database is PostgreSQL with Docker
Compose, and SQLite in the data folder otherwise. To use PostgreSQL without Compose, install the `postgres` extra and
set `DATABASE_URL=postgresql+asyncpg://...`.

To move from SQLite to PostgreSQL, stop the agent and copy the data. The SQLite file stays as it is.

```
docker compose stop agent
docker compose run --rm --build agent python -m hosted_agent.copy_database
docker compose up -d
```

## Develop

To work on the web UI with live reload, set `BASE_URL=http://localhost:5173` in `.env`, start the service as above, and
run `npm run dev` in `frontend/`. Then open http://localhost:5173, which passes API calls on to the service.

```
uv run pytest
uv run ruff check . && uv run ruff format --check .
cd frontend && npm run check && npm test && npm run format
```

The tests use SQLite. To run them on PostgreSQL, set `TEST_DATABASE_URL` to an empty database that they may erase.

After changing a table in `db.py`, run `uv run python scripts/new_migration.py "What changed"`. Migrations are applied
when the service starts.
