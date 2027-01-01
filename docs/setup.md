# Set up the agent on a Linux server

This takes you from an empty server to an agent on its own `https` address, with sign-in, web search, voice, Home
Assistant, Gmail and nightly backups. The [README](../README.md) describes each feature and setting. To only try the
agent on your own computer, follow [Run it](../README.md#run-it) there instead.

Do steps 1 to 6 first: they give you a working agent. The rest is optional, except that you should do the backups.

1. [What you need](#1-what-you-need)
2. [Get the code](#2-get-the-code)
3. [Create the Google client for signing in](#3-create-the-google-client-for-signing-in)
4. [Fill in the settings](#4-fill-in-the-settings)
5. [Start it and check it](#5-start-it-and-check-it)
6. [Put it behind HTTPS](#6-put-it-behind-https)
7. [Set up backups](#7-set-up-backups)
8. [Add voice input](#8-add-voice-input)
9. [Add Home Assistant](#9-add-home-assistant)
10. [Add Gmail and Google Calendar](#10-add-gmail-and-google-calendar)
11. [Install it on phones](#11-install-it-on-phones)

After that: [update](#update), [go back to an older version](#go-back-to-an-older-version),
[restore a backup](#restore-a-backup), [change who may sign in](#change-who-may-sign-in) and
[solve problems](#solve-problems).

The commands are for `bash`. If your login shell is another one, such as fish, run `bash` first.

## 1. What you need

- **Docker with Compose.** Check with `docker compose version`. Your user should be able to run `docker` without `sudo`.
- **A model server** with the OpenAI chat completions API, such as llama.cpp, Ollama or vLLM. The model has to
  support tool calls. It can run on the same machine or elsewhere.
- **A public `https` address** with a certificate, and nginx or another reverse proxy. An address that you share with
  another app works too, with the agent under a path.
- **A Google account**, to create the sign-in client.
- **Port 8000** free on the server. Voice input also uses 8001, and the included SearXNG uses 8888. All three are open to
  the server itself only.

## 2. Get the code

```
mkdir -p ~/projects && cd ~/projects
git clone https://github.com/schlumpfling42/hosted-ai-agent
cd hosted-ai-agent
mkdir -p plugins
cp .env.example .env && chmod 600 .env
cp config.example.yaml config.yaml
```

Create `config.yaml` and `plugins` before the first start. If they are missing, Docker creates folders with those names,
which belong to root. Git ignores `.env`, `config.yaml` and `plugins/`.

## 3. Create the Google client for signing in

1. In the [Google Cloud console](https://console.cloud.google.com/projectcreate), create a project.
2. Under [Audience](https://console.cloud.google.com/auth/audience), choose "External".
3. Under [Clients](https://console.cloud.google.com/auth/clients), create a client of the type "Web application". Leave
   "Use this client for an AI-powered agent" off. Add this redirect URI, with your own address:

   ```
   https://example.com/agent/auth/callback
   ```

4. Keep the ID and the secret for the next step.

Google's list of test users doesn't limit who gets in, because the agent asks Google only for name, email and profile.
The list that counts is `ALLOWED_EMAILS` in the next step.

## 4. Fill in the settings

Open `.env` and set these. The comments in the file explain the others.

| Setting | Value |
|---|---|
| `SECRET_KEY` | The output of `openssl rand -hex 32`. It encrypts connector sign-ins, so keep it for good. |
| `POSTGRES_PASSWORD` | Another output of `openssl rand -hex 32`. PostgreSQL takes it over at its first start. |
| `BASE_URL` | The public address, with the path if there is one, such as `https://example.com/agent`. No `/` at the end. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | From step 3. |
| `ALLOWED_EMAILS` | The Google addresses that may sign in, separated by commas. |
| `MODEL_BASE_URL`, `MODEL_NAME`, `MODEL_API_KEY` | Your model server. |
| `MODEL_EFFORT` | `low` is a good start. Leave it empty for a model that can't think. |
| `COMPOSE_PROFILES` | `searxng` starts a SearXNG for web search. Leave it empty if you already have one. |
| `SEARXNG_URL` | Only for a SearXNG that you already have. It needs `json` under `search.formats` in its settings. |

Don't put a whole provider such as `gmail.com` in `ALLOWED_DOMAINS`. Everyone with an address there could sign in.

**Services on the same machine.** Inside the container, `localhost` is the container itself. Use `host.docker.internal`
instead, as in `http://host.docker.internal:10100/v1`. The service must listen on more than `127.0.0.1`. A firewall such
as ufw usually blocks containers from it, so allow each port that the agent needs:

```
sudo ufw allow from 172.16.0.0/12 to any port 10100 proto tcp comment 'Docker to model server'
```

This lets every container on the machine reach that port, but nothing from outside. A port that another container
publishes needs no rule.

`config.yaml` works as it is. For a better fit, set these two for the model:

- `vision: true`, if it can look at images. The "Photo" tile on the start page needs it.
- `context_tokens`, to a bit less than the server's limit. With a limit of 131,072 tokens, 90,000 leaves enough room.

## 5. Start it and check it

```
docker compose up -d --build --wait
curl -s http://127.0.0.1:8000/healthz
```

You should see `{"status":"ok"}`. Then check that the agent reaches the model server and SearXNG. Both should print `200`:

```
docker compose exec agent python -c "import os,httpx2; print(httpx2.get(os.environ['MODEL_BASE_URL']+'/models', headers={'Authorization':'Bearer '+os.environ['MODEL_API_KEY']}).status_code)"
docker compose exec agent python -c "import os,httpx2; print(httpx2.get(os.environ['SEARXNG_URL']+'/search?q=test&format=json', timeout=30).status_code)"
```

The containers start again by themselves after a reboot, if Docker does.

## 6. Put it behind HTTPS

For nginx, add the `location` block from the [README](../README.md#docker) to the `server` block that has your
certificate. The path in it must be the same as in `BASE_URL`, with a `/` at the end. For an address without a path, use
`location / {`.

Then check the configuration and load it:

```
sudo nginx -t && sudo nginx -s reload
```

If nginx runs in a container, use `docker exec nginx nginx -t && docker exec nginx nginx -s reload`. It must be on the
host network to reach `127.0.0.1:8000`. If `nginx.conf` is mounted as a single file, change the file in place, for example
with `nano`. After an editor or `mv` replaces the file, the container keeps seeing the old one until it restarts.

Open the public address and sign in. Send a message, and ask for something from the web.

## 7. Set up backups

The backup copies the database, the files, the connector sign-ins and the settings every night, and keeps 14 copies. The
copies contain your keys, so only your user can open them.

Save this as `~/backups/hosted-ai-agent/backup.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077
app="$HOME/projects/hosted-ai-agent"
root="$HOME/backups/hosted-ai-agent"
keep=14

exec 9> "$root/.lock"
flock -n 9 || { echo "Another backup is running"; exit 1; }
rm -rf "$root"/.partial-*
name=$(date +%Y-%m-%d_%H%M%S)
work="$root/.partial-$name"
mkdir "$work"

cd "$app"
# The database first, so that every file it mentions is in the copy of the files.
docker compose exec -T postgres pg_dump -U agent agent < /dev/null | gzip > "$work/database.sql.gz"
docker run --rm --network none -v hosted-ai-agent_agent-data:/data:ro --entrypoint tar postgres:18-alpine \
  -C /data -cf - . | gzip > "$work/agent-data.tar.gz"
tar -czf "$work/settings.tar.gz" .env config.yaml plugins
git rev-parse HEAD > "$work/version.txt"

# Only a complete copy gets its final name, and only then are old ones removed.
gzip -t "$work"/*.gz
[ "$(zcat "$work/database.sql.gz" | grep -c '^-- PostgreSQL database dump complete')" = 1 ]
mv "$work" "$root/$name"
find "$root" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??_??????' | sort | head -n "-$keep" \
  | xargs -r -d '\n' rm -rf --
echo "Saved $root/$name"
```

`hosted-ai-agent_agent-data` is the name of the volume when the project folder is called `hosted-ai-agent`. Check yours
with `docker volume ls`.

Save this as `~/.config/systemd/user/hosted-ai-agent-backup.service`:

```ini
[Unit]
Description=Back up the hosted AI agent

[Service]
Type=oneshot
ExecStart=%h/backups/hosted-ai-agent/backup.sh
TimeoutStartSec=1h
```

And this as `~/.config/systemd/user/hosted-ai-agent-backup.timer`:

```ini
[Unit]
Description=Back up the hosted AI agent every night

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true

[Install]
WantedBy=timers.target
```

Turn it on, and make the first copy now. `enable-linger` lets the timer run while you aren't logged in.

```
chmod 700 ~/backups/hosted-ai-agent ~/backups/hosted-ai-agent/backup.sh
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now hosted-ai-agent-backup.timer
~/backups/hosted-ai-agent/backup.sh
```

`systemctl --user status hosted-ai-agent-backup` shows how the last run went. Nobody is told when a run fails, so look now
and then. The copies are on the same disk as the agent. Copy them to another machine too, in case the disk fails. They
don't cover the model server, SearXNG, Home Assistant or nginx.

## 8. Add voice input

In `.env`, add `speech` to `COMPOSE_PROFILES`, separated by a comma, and set:

```
SPEECH_BASE_URL=http://speech:8000/v1
```

Run `docker compose up -d`. At its first start, the speech server downloads a model of about 460 MB. It is ready when
`docker compose logs speech` shows "Application startup complete". It needs about 600 MB of memory and 4 GB of disk.

If everyone speaks the same language, set `SPEECH_LANGUAGE` too, such as `en`. For fewer mistakes, see
[Voice input](../README.md#voice-input).

## 9. Add Home Assistant

1. In Home Assistant, expose the devices that the agent may use to Assist.
2. In `config.yaml`, remove the `#` in front of the `home-assistant` section under `plugins`, and fill it in. `url` is
   where the agent reaches Home Assistant, and `public_url` is where browsers do.
3. If Home Assistant runs on the same machine, allow the port as in [step 4](#4-fill-in-the-settings), with 8123.
4. Check the way there, which should print `200`, and restart:

   ```
   docker compose exec agent python -c "import httpx2; print(httpx2.get('http://host.docker.internal:8123/manifest.json').status_code)"
   docker compose restart agent
   ```

5. Each person opens Connectors in the agent and signs in with their own Home Assistant account.

Give devices plain names, either in Home Assistant or under `devices`. A small model then finds "the kitchen light" at
once. Your `config.yaml` describes your home, so keep it out of public places.

## 10. Add Gmail and Google Calendar

Follow the steps in the [README](../README.md#gmail-and-google-calendar), and mind these points at Google:

- **Use a new project with the audience "External".** The "Quick setup for personal use" in Google's guide makes a
  project that works only for the account that created it, and that can't be changed later.
- **"Publish app" can stay grey.** It did until the Branding page had an app name, a support email, a developer contact,
  an authorized domain, and links to a home page, a privacy policy and terms of service.
- **Enable all four APIs**, not only the two MCP ones.
- **Accounts with Google's Advanced Protection can't sign in.** Google refuses them with "not approved by Advanced
  Protection", because it hasn't verified your client. Neither the tester list nor publishing changes that.

After changing `.env`, run `docker compose up -d agent`. To check the ID and secret without signing in, ask Google to
exchange a made-up code. `invalid_grant` means that they are right, and `invalid_client` means that they are wrong:

```
docker compose exec -T agent python - <<'PY'
import os, httpx2
print(httpx2.post("https://oauth2.googleapis.com/token", data={
    "client_id": os.environ["GOOGLE_AGENT_CLIENT_ID"],
    "client_secret": os.environ["GOOGLE_AGENT_CLIENT_SECRET"],
    "grant_type": "authorization_code",
    "code": "x",
    "redirect_uri": os.environ["BASE_URL"]
    + "/api/connectors/oauth/shared/89a8000a68d759c68bfaeab5056d6734/callback",
}).json()["error"])
PY
```

The sign-in and the tools have been tested only against a stand-in for Google so far, not with a real account.

## 11. Install it on phones

See [Install it on a phone](../README.md#install-it-on-a-phone). If another web app is at the root of the same address,
such as Home Assistant, Chrome may say that the agent is already installed. Remove the other app from the phone, install
the agent, and then add the other one again, or use its app from the Play Store.

## Update

An update restarts the agent, which ends an answer in progress. Make a backup first, because some updates change the
database.

```
~/backups/hosted-ai-agent/backup.sh
cd ~/projects/hosted-ai-agent
git rev-parse HEAD              # Note it, as the way back.
git pull --ff-only
docker compose up -d --build --wait
curl -s http://127.0.0.1:8000/healthz
docker compose logs --tail 50 agent
```

Changes to the database run by themselves at the start. If a browser still shows the old page, reload it once, or close the
installed app and open it again.

After a change to `.env`, run `docker compose up -d`, because `restart` doesn't read the file again. A change to `BASE_URL`
needs `--build` too. After a change to `config.yaml` or `plugins/`, run `docker compose restart agent`.

## Go back to an older version

If nothing changed in `hosted_agent/migrations/versions` between the two versions, check out the old commit and build:

```
git checkout <old commit>
docker compose up -d --build --wait
```

Otherwise the old version refuses to start on the newer database. [Restore the backup](#restore-a-backup) from before the
update. Chats since then are lost.

`config.yaml` may have settings that the old version doesn't know, and it then doesn't start either. Take those out first.
To return to the newest version later, run `git checkout main`.

## Restore a backup

This replaces the live data, so make a fresh backup first if there is anything to keep. On a new server, do step 2 first,
without the two `cp` lines, copy the backup over, and leave out the line with `stop`.

```
COPY=~/backups/hosted-ai-agent/<date>
cd ~/projects/hosted-ai-agent
git checkout "$(cat $COPY/version.txt)"        # The version that the copy belongs to.
tar -xzf $COPY/settings.tar.gz                 # .env has the key for the connector sign-ins.
docker compose build agent
docker compose stop agent
docker compose up -d --wait postgres
docker compose exec -T postgres dropdb -U agent --force agent
docker compose exec -T postgres createdb -U agent agent
zcat $COPY/database.sql.gz | docker compose exec -T postgres psql -q -U agent -v ON_ERROR_STOP=1 agent
docker run --rm -i -v hosted-ai-agent_agent-data:/data --entrypoint sh postgres:18-alpine \
  -c 'find /data -mindepth 1 -delete && tar -C /data -xzf -' < $COPY/agent-data.tar.gz
docker compose up -d --wait
```

If PostgreSQL already ran with another password than the one in the restored `.env`, put that password back into `.env`.

## Change who may sign in

Edit `ALLOWED_EMAILS` in `.env`, and run `docker compose up -d`. Nothing has to change at Google for signing in. Everyone
has their own chats, files and connector sign-ins.

## Solve problems

| What you see | What to do |
|---|---|
| A container keeps restarting | `docker compose logs --tail 50 agent` names the setting that is missing or wrong. |
| The agent can't reach the model server or Home Assistant | A timeout is usually the firewall, and "Connection refused" a service that listens only on `127.0.0.1`. See [step 4](#4-fill-in-the-settings). |
| Google says `redirect_uri_mismatch` | The redirect URI at Google must match `BASE_URL` exactly, with the path. |
| Google lets you in, but the agent doesn't | The address is missing in `ALLOWED_EMAILS`. |
| The page is blank or has no style after a change of address | The path is built in. Run `docker compose up -d --build`. |
| Answers appear all at once instead of word by word | `proxy_buffering off;` is missing in nginx. |
| Uploads fail with error 413 | Raise `client_max_body_size` in nginx. |
| No microphone | `SPEECH_BASE_URL` is empty, or the address isn't `https`. |
| The first answer takes minutes | The model server may be loading the model. Many unload it when it isn't used. |
| A connector's sign-in fails | The agent's log has a line "A connector's sign-in failed" with the reason. |

`docker compose down` is safe. Never add `-v`: that deletes the chats, the files and the connector sign-ins.
