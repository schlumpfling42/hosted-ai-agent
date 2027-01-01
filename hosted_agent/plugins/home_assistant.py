"""Lets the agent see and control a home through Home Assistant, with each person's own account there."""

import asyncio
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from difflib import get_close_matches
from fnmatch import fnmatchcase
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit

import httpx2
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import AccountPlugin, SignInRequired, Tool, ToolContext, ToolError, has_outside_text, tool

REGISTRY_SECONDS = 60
SETTLE_SECONDS = 1.0
"""How long devices get to report their new state after a command."""
MAX_LISTED = 60
NOISE = {
    "ai_task", "assist_satellite", "conversation", "event", "image", "notify", "stt", "tts", "update",
    "wake_word", "zone",
}  # fmt: skip
"""Kinds that are left out unless the settings name them, because there is little to see or do."""
SHOWN = {
    "current_temperature": "now {}°",
    "temperature": "set to {}°",
    "humidity": "humidity {}%",
    "hvac_action": "{}",
    "current_position": "{}% open",
    "percentage": "speed {}%",
    "media_title": "“{}”",
    "media_artist": "by {}",
    "options": "options: {}",
    "hvac_modes": "modes: {}",
    "preset_modes": "presets: {}",
}


# --- Settings ---


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeviceSettings(Strict):
    name: str = ""
    area: str = ""
    kind: str = ""
    """What it is, if Home Assistant can't tell, such as `light` for a switch that a lamp hangs on."""


class HomeSettings(Strict):
    url: str = ""
    """Where the agent reaches Home Assistant."""
    public_url: str = ""
    """Where people's browsers reach it, if that is another address."""
    label: str = "Home Assistant"
    notes: str = ""
    """What the agent should know about this home."""
    only_exposed: bool = False
    """Offer only what is exposed to Home Assistant's own Assist, and what `devices` and `include` name."""
    include: list[str] = []
    exclude: list[str] = []
    read_only: list[str] = []
    ask: list[str] = []
    """What needs the user's permission, in addition to locks and the like."""
    devices: dict[str, DeviceSettings] = {}

    @field_validator("url", "public_url")
    @classmethod
    def _address(cls, value: str) -> str:
        parts = urlsplit(value)
        if value and (parts.scheme not in ("http", "https") or not parts.hostname):
            raise ValueError("must look like http://homeassistant.local:8123")
        return value.rstrip("/")


# --- Actions ---


class Use(BaseModel):
    """How one kind of device does an action."""

    service: str
    data: Callable[[Any], dict[str, Any]] | None = None
    """Turns the value into the service's data. None if the action takes no value."""


def _number(low: float, high: float) -> Callable[[Any], float]:
    def convert(value: Any) -> float:
        try:
            number = float(str(value).strip().rstrip("%°"))
        except ValueError:
            raise ToolError(f"The value must be a number, not {value!r}.") from None
        if not low <= number <= high:
            raise ToolError(f"The value must be from {low:g} to {high:g}.")
        return int(number) if number.is_integer() else number

    return convert


_percent, _any_number = _number(0, 100), _number(-1e9, 1e9)


def _color(value: Any) -> dict[str, Any]:
    text = str(value).strip().lower()
    if kelvin := re.fullmatch(r"(\d{4,5})\s*k?", text):
        return {"color_temp_kelvin": int(kelvin[1])}
    if code := re.fullmatch(r"#?([0-9a-f]{6})", text):
        return {"rgb_color": list(bytes.fromhex(code[1]))}
    return {"color_name": text.replace(" ", "")}


def _uses(domains: str, service: str, data: Callable[[Any], dict[str, Any]] | None = None) -> dict[str, Use]:
    return {domain: Use(service=service, data=data) for domain in domains.split()}


SWITCHED = (
    "light switch fan climate media_player humidifier input_boolean siren remote water_heater automation"
)
ACTIONS: dict[str, dict[str, Use]] = {
    "turn_on": _uses(SWITCHED, "turn_on"),
    "turn_off": _uses(SWITCHED, "turn_off"),
    "toggle": _uses("light switch fan input_boolean", "toggle"),
    "set_brightness": _uses("light", "turn_on", lambda v: {"brightness_pct": _percent(v)}),
    "set_color": _uses("light", "turn_on", _color),
    "set_speed": _uses("fan", "set_percentage", lambda v: {"percentage": _percent(v)}),
    "set_temperature": _uses(
        "climate water_heater", "set_temperature", lambda v: {"temperature": _any_number(v)}
    ),
    "set_mode": {
        **_uses("climate", "set_hvac_mode", lambda v: {"hvac_mode": str(v)}),
        **_uses("fan", "set_preset_mode", lambda v: {"preset_mode": str(v)}),
        **_uses("humidifier", "set_mode", lambda v: {"mode": str(v)}),
        **_uses("water_heater", "set_operation_mode", lambda v: {"operation_mode": str(v)}),
    },
    "set_value": {
        **_uses("number input_number", "set_value", lambda v: {"value": _any_number(v)}),
        **_uses("text input_text", "set_value", lambda v: {"value": str(v)}),
        **_uses("select input_select", "select_option", lambda v: {"option": str(v)}),
        **_uses("humidifier", "set_humidity", lambda v: {"humidity": _percent(v)}),
    },
    "open": {**_uses("cover", "open_cover"), **_uses("valve", "open_valve")},
    "close": {**_uses("cover", "close_cover"), **_uses("valve", "close_valve")},
    "set_position": {
        **_uses("cover", "set_cover_position", lambda v: {"position": _percent(v)}),
        **_uses("valve", "set_valve_position", lambda v: {"position": _percent(v)}),
    },
    "stop": {
        **_uses("cover", "stop_cover"),
        **_uses("valve", "stop_valve"),
        **_uses("media_player", "media_stop"),
        **_uses("vacuum", "stop"),
    },
    "lock": _uses("lock", "lock"),
    "unlock": _uses("lock", "unlock"),
    "arm_home": _uses("alarm_control_panel", "alarm_arm_home"),
    "arm_away": _uses("alarm_control_panel", "alarm_arm_away"),
    "arm_night": _uses("alarm_control_panel", "alarm_arm_night"),
    "disarm": _uses("alarm_control_panel", "alarm_disarm"),
    "play": _uses("media_player", "media_play"),
    "pause": {
        **_uses("media_player", "media_pause"),
        **_uses("vacuum", "pause"),
        **_uses("lawn_mower", "pause"),
    },
    "next": _uses("media_player", "media_next_track"),
    "previous": _uses("media_player", "media_previous_track"),
    "set_volume": _uses("media_player", "volume_set", lambda v: {"volume_level": _percent(v) / 100}),
    "mute": _uses("media_player", "volume_mute", lambda v: {"is_volume_muted": True}),
    "unmute": _uses("media_player", "volume_mute", lambda v: {"is_volume_muted": False}),
    "start": {**_uses("vacuum", "start"), **_uses("lawn_mower", "start_mowing")},
    "dock": {**_uses("vacuum", "return_to_base"), **_uses("lawn_mower", "dock")},
    "run": {
        **_uses("scene script", "turn_on"),
        **_uses("automation", "trigger"),
        **_uses("button input_button", "press"),
    },
    "add_item": _uses("todo", "add_item", lambda v: {"item": str(v)}),
    "complete_item": _uses("todo", "update_item", lambda v: {"item": str(v), "status": "completed"}),
}
NEEDS_NO_VALUE = {"mute", "unmute"}  # Their data is always the same.
MAKES_SAFE = {"lock", "close", "stop", "arm_home", "arm_away", "arm_night", "turn_off"}
"""These need no question, unless the settings ask for one."""


# --- Devices ---


@dataclass
class Device:
    id: str
    name: str
    area: str
    kind: str
    state: str
    attributes: dict[str, Any]
    changed: str
    words: str
    """Everything that a search can match."""

    @property
    def domain(self) -> str:
        return self.id.partition(".")[0]

    @property
    def risky(self) -> bool:
        """Whether it can let someone in, or do damage."""
        if self.domain == "cover":
            return self.attributes.get("device_class") in ("garage", "door", "gate")
        return self.domain in ("lock", "alarm_control_panel", "valve", "siren")

    def line(self) -> str:
        state = self.state
        if unit := self.attributes.get("unit_of_measurement"):
            state += f" {unit}"
        if self.domain in ("binary_sensor", "sensor") and (what := self.attributes.get("device_class")):
            state += f" ({what})"
        details = [state]
        if (brightness := self.attributes.get("brightness")) is not None:
            details.append(f"brightness {round(brightness / 2.55)}%")
        if (volume := self.attributes.get("volume_level")) is not None:
            details.append(f"volume {round(volume * 100)}%")
        for key, text in SHOWN.items():
            if self.domain == "weather" and key == "temperature":
                text = "{}°"
            value = self.attributes.get(key)
            if value not in (None, "", []):
                shown = ", ".join(map(str, value[:12])) if isinstance(value, list) else value
                details.append(text.format(shown))
        if since := _ago(self.changed):
            details.append(f"for {since}")
        parts = [self.id, self.name, self.area, self.kind, "; ".join(details)]
        return " | ".join(p for p in parts if p)


def _plain(text: str) -> str:
    """For searching. Speech and typing often leave out the apostrophe in "Matt's"."""
    return re.sub(r"['’]", "", text.lower().replace("_", " "))


def _ago(moment: str) -> str:
    try:
        seconds = (datetime.now(UTC) - datetime.fromisoformat(moment)).total_seconds()
    except (ValueError, TypeError):
        return ""
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{int(seconds // size)} {unit}"
    return "less than a minute"


def _matches(patterns: list[str], entity: str, area: str) -> bool:
    for pattern in patterns:
        if pattern.startswith("area:"):
            if pattern.removeprefix("area:").strip().lower() == area.lower():
                return True
        elif fnmatchcase(entity, pattern):
            return True
    return False


# --- The plugin ---


class FindDevices(BaseModel):
    search: str = Field(
        default="", max_length=200, description="Words from the device's name, room or kind. Empty for all."
    )


class Control(BaseModel):
    devices: list[str] = Field(
        min_length=1, max_length=50, description="Ids from home_devices, such as light.kitchen"
    )
    action: Literal[tuple(ACTIONS)]  # type: ignore[valid-type]
    value: str | float | None = Field(
        default=None,
        description="For actions that set or add something. Brightness, speed, position and volume are "
        "0 to 100. A color is a name, #rrggbb, or 2700K.",
    )


class HomeAssistantPlugin(AccountPlugin):
    """The settings are explained in config.example.yaml and in the README."""

    name = "home-assistant"

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self.settings = HomeSettings.model_validate(config)
        self.label = self.settings.label
        self.url = self.settings.url
        self.tokens: dict[str, tuple[str, float]] = {}
        """Access tokens and when they end, by refresh token."""
        self.registry: tuple[float, dict[str, Any], dict[str, str], dict[str, str]] | None = None

    async def startup(self) -> None:
        # The operator chose this address, so it may be a private one.
        self.http = httpx2.AsyncClient(timeout=30, trust_env=False)

    async def shutdown(self) -> None:
        await self.http.aclose()

    def tools(self) -> list[Tool]:
        if not self.url:
            return []
        found = super().tools()
        if notes := self.settings.notes.strip():
            found = [
                replace(t, description=f"{t.description}\nAbout this home: {notes}")
                if t.name == "home_devices"
                else t
                for t in found
            ]
        return found

    # --- Signing in ---
    # Home Assistant identifies an app by its address, and wants to send people back to that same address.

    def sign_in_url(self, redirect_uri: str, state: str) -> str:
        query = {
            "response_type": "code",
            "client_id": _client_id(redirect_uri),
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"{self.settings.public_url or self.url}/auth/authorize?{urlencode(query)}"

    async def finish_sign_in(self, redirect_uri: str, code: str) -> dict[str, Any]:
        client_id = _client_id(redirect_uri)
        granted = await self._grant(
            {"grant_type": "authorization_code", "code": code, "client_id": client_id}
        )
        self._remember(granted["refresh_token"], granted)
        return {"refresh_token": granted["refresh_token"], "client_id": client_id}

    async def sign_out(self, account: dict[str, Any]) -> None:
        self.tokens.pop(account["refresh_token"], None)
        await self.http.post(f"{self.url}/auth/revoke", data={"token": account["refresh_token"]})

    async def _grant(self, form: dict[str, str]) -> dict[str, Any]:
        try:
            response = await self.http.post(f"{self.url}/auth/token", data=form)
        except httpx2.HTTPError as exc:
            raise _unreachable(exc) from exc
        if response.status_code in (400, 401, 403):
            # The person removed the agent's access, or their account was switched off. Trying again would
            # only make Home Assistant ban the agent's address.
            raise SignInRequired
        if response.status_code != 200:
            raise ToolError(f"Home Assistant answered with error {response.status_code}.")
        return response.json()

    def _remember(self, refresh_token: str, granted: dict[str, Any]) -> str:
        self.tokens[refresh_token] = (granted["access_token"], time.monotonic() + granted["expires_in"] - 60)
        return granted["access_token"]

    async def _token(self, account: dict[str, Any]) -> str:
        token, ends = self.tokens.get(account["refresh_token"], ("", 0.0))
        if time.monotonic() < ends:
            return token
        form = {"grant_type": "refresh_token", **account}
        return self._remember(account["refresh_token"], await self._grant(form))

    # --- Talking to Home Assistant ---

    async def _request(self, account: dict[str, Any], method: str, path: str, **options: Any) -> Any:
        headers = {"Authorization": f"Bearer {await self._token(account)}"}
        try:
            return await self.http.request(method, f"{self.url}/api/{path}", headers=headers, **options)
        except httpx2.HTTPError as exc:
            raise _unreachable(exc) from exc

    async def _states(self, account: dict[str, Any]) -> list[dict[str, Any]]:
        response = await self._request(account, "GET", "states")
        if response.status_code == 401:
            # The access token ended early. If the sign-in is over too, getting a new one says so.
            self.tokens.pop(account["refresh_token"], None)
            response = await self._request(account, "GET", "states")
        if response.status_code != 200:
            raise ToolError(f"Home Assistant answered with error {response.status_code}.")
        return response.json()

    async def _call_service(
        self, account: dict[str, Any], service: str, data: dict[str, Any], answers: bool = False
    ) -> Any:
        query = {"return_response": ""} if answers else None
        response = await self._request(account, "POST", f"services/{service}", params=query, json=data)
        if response.status_code == 401:
            raise ToolError("Home Assistant doesn't let this person's account do that.")
        if response.status_code >= 400:
            try:
                reason = response.json()["message"]
            except (ValueError, KeyError, TypeError):
                reason = f"error {response.status_code}. The device may not support this, or not this value."
            raise ToolError(f"Home Assistant refused: {reason}")
        return response.json()

    async def _registry(self, account: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], dict]:
        """Entities by id, the area of each device, and the areas' names. They are the same for everyone."""
        if self.registry and time.monotonic() < self.registry[0]:
            return self.registry[1:]
        url = f"ws{self.url.removeprefix('http')}/api/websocket"
        lists = []
        token = await self._token(account)
        try:
            async with (
                asyncio.timeout(30),
                self.http.websocket(url, max_message_size_bytes=50_000_000) as socket,
            ):
                await socket.receive_text()
                await socket.send_text(json.dumps({"type": "auth", "access_token": token}))
                await socket.receive_text()  # If this says no, the first list doesn't come.
                for number, name in enumerate(("entity", "device", "area"), 1):
                    command = {"id": number, "type": f"config/{name}_registry/list"}
                    await socket.send_text(json.dumps(command))
                    lists.append(json.loads(await socket.receive_text())["result"])
        except Exception as exc:
            raise _unreachable(exc) from exc
        entities = {e["entity_id"]: e for e in lists[0]}
        device_areas = {d["id"]: d.get("area_id") or "" for d in lists[1]}
        areas = {a["area_id"]: a for a in lists[2]}
        self.registry = (time.monotonic() + REGISTRY_SECONDS, entities, device_areas, areas)
        return self.registry[1:]

    async def _devices(self, account: dict[str, Any]) -> dict[str, Device]:
        """What the settings let the agent see."""
        states = await self._states(account)
        entities, device_areas, areas = await self._registry(account)
        devices = {}
        for state in states:
            id = state["entity_id"]
            entry = entities.get(id, {})
            own = self.settings.devices.get(id) or DeviceSettings()
            area = areas.get(entry.get("area_id") or device_areas.get(entry.get("device_id"), ""), {})
            area_name = own.area or area.get("name", "")
            if not self._offered(id, area_name, entry):
                continue
            name = own.name or state["attributes"].get("friendly_name") or id
            words = [id, name, state["attributes"].get("friendly_name"), area_name, own.kind]
            words += [*area.get("aliases", []), id.partition(".")[0], state["attributes"].get("device_class")]
            devices[id] = Device(
                id=id,
                name=" ".join(str(name).split()),
                area=area_name,
                kind=own.kind,
                state=str(state["state"]),
                attributes=state["attributes"],
                changed=state.get("last_changed", ""),
                words=_plain(" ".join(str(w) for w in words if w)),
            )
        return devices

    async def spoken_names(self, account: dict[str, Any]) -> list[str]:
        devices = await self._devices(account)
        # Names such as "Turn off front light" sound like commands. As hints, they make the model repeat them.
        commands = {"automation", "script", "scene", "button", "input_button"}
        controlled = {domain for uses in ACTIONS.values() for domain in uses} - commands
        # What people control comes first. A home can have hundreds of sensors.
        ordered = sorted(
            (d for d in devices.values() if d.domain not in commands),
            key=lambda d: (d.domain not in controlled, d.area, d.name),
        )
        # A name that is only an id, such as sensor.0x12ab, is not what people say.
        return [name for d in ordered for name in (d.name, d.area) if name and name != d.id]

    def _offered(self, id: str, area: str, entry: dict[str, Any]) -> bool:
        settings = self.settings
        if id in settings.devices:
            return True
        if _matches(settings.exclude, id, area):
            return False
        if settings.include or settings.only_exposed:
            options = (entry.get("options") or {}).get("conversation") or {}
            exposed = settings.only_exposed and bool(options.get("should_expose"))
            return exposed or _matches(settings.include, id, area)
        return (
            id.partition(".")[0] not in NOISE
            and not entry.get("entity_category")
            and not entry.get("hidden_by")
        )

    # --- Tools ---

    @tool(
        "home_devices",
        "Find devices in the user's home and see their current state: lights, switches, locks, sensors, "
        "speakers, lists and so on. Each line has the id, name, room and state. Call it before home_control, "
        "and again for the current state, because it changes.",
    )
    async def home_devices(self, context: ToolContext, args: FindDevices) -> str:
        account = await context.account()
        devices = list((await self._devices(account)).values())
        if not devices:
            return "Home Assistant has no devices that the agent may see."
        found, words = devices, _plain(args.search).split()
        if words:
            # "lights" should find "light". The best matches are those with the most words.
            scores = [
                (sum(w in d.words or w.removesuffix("s") in d.words for w in words), d) for d in devices
            ]
            best = max(score for score, _ in scores)
            found = [d for score, d in scores if best and score == best]
            if not found:
                return f"Nothing matches {args.search!r}. " + _overview(devices)
        if len(found) > MAX_LISTED:
            return f"{len(found)} devices, too many to list. " + _overview(found)
        lines = [d.line() for d in sorted(found, key=lambda d: (d.area, d.name, d.id))]
        lines += await self._list_items(account, [d for d in found if d.domain == "todo"])
        return "\n".join(lines)

    async def _list_items(self, account: dict[str, Any], lists: list[Device]) -> list[str]:
        if not lists:
            return []
        data = {"entity_id": [d.id for d in lists], "status": ["needs_action"]}
        answer = await self._call_service(account, "todo/get_items", data, answers=True)
        lines = []
        for item in lists:
            items = answer["service_response"].get(item.id, {}).get("items", [])
            open_items = ", ".join(i["summary"] for i in items) or "nothing"
            lines.append(f"On {item.name}: {open_items}")
        return lines

    @tool(
        "home_control",
        "Control devices in the user's home. Do only what the user asked for. Use `run` for scenes, scripts, "
        "automations and buttons. Turning an automation on or off enables or disables it.",
    )
    async def home_control(self, context: ToolContext, args: Control) -> str:
        account = await context.account()
        known = await self._devices(account)
        chosen = list({d.id: d for d in (_pick(known, wanted) for wanted in args.devices)}.values())

        # Check everything before doing anything.
        uses, calls = ACTIONS[args.action], {}
        for device in chosen:
            use = uses.get(device.domain)
            if use is None:
                able = [name for name, kinds in ACTIONS.items() if device.domain in kinds]
                can = f"It can do: {', '.join(able)}." if able else "It can only be read."
                raise ToolError(f"{device.name} ({device.id}) can't do {args.action}. {can}")
            if _matches(self.settings.read_only, device.id, device.area):
                raise ToolError(f"The settings let the agent only read {device.name} ({device.id}).")
            if use.data and args.value in (None, "") and args.action not in NEEDS_NO_VALUE:
                raise ToolError(f"{args.action} needs a value.")
            data = use.data(args.value) if use.data else {}
            calls.setdefault((f"{device.domain}/{use.service}", json.dumps(data)), []).append(device)

        if note := self._question(context, args, chosen):
            await context.ask(note)

        failed = []
        for (service, data), group in calls.items():
            try:
                body = {"entity_id": [d.id for d in group], **json.loads(data)}
                await self._call_service(account, service, body)
            except ToolError as exc:
                failed.append(f"{', '.join(d.name for d in group)}: {exc}")
        if len(failed) == len(calls):
            raise ToolError("\n".join(failed))
        await asyncio.sleep(SETTLE_SECONDS)
        now = await self._devices(account)
        lines = [now[d.id].line() for d in chosen if d.id in now]
        return "\n".join(["Sent. The state now, which slow devices may still change:", *lines, *failed])

    def _question(self, context: ToolContext, args: Control, chosen: list[Device]) -> str | None:
        value = "" if args.value is None else f" ({args.value})"
        what = f"{args.action.replace('_', ' ').capitalize()}{value}: {', '.join(d.name for d in chosen)}."
        if any(
            (d.risky and args.action not in MAKES_SAFE) or _matches(self.settings.ask, d.id, d.area)
            for d in chosen
        ):
            return what
        if has_outside_text(context.history):
            return f"{what} This chat has web pages or connector data in it, which can mislead the agent."
        return None


def _client_id(redirect_uri: str) -> str:
    parts = urlsplit(redirect_uri)
    return f"{parts.scheme}://{parts.netloc}/"


def _unreachable(exc: BaseException) -> ToolError:
    return ToolError(f"Home Assistant can't be reached ({type(exc).__name__}). Tell the user.")


def _overview(devices: list[Device]) -> str:
    rooms = Counter(d.area for d in devices if d.area)
    kinds = Counter(d.kind or d.domain for d in devices)
    text = "Search for a name, or for one of these kinds: " + ", ".join(
        f"{k} ({n})" for k, n in kinds.items()
    )
    if rooms:
        text += ". Or for one of these rooms: " + ", ".join(f"{r} ({n})" for r, n in rooms.items())
    return text + "."


def _pick(known: dict[str, Device], wanted: str) -> Device:
    """Find a device by its id. A name works too, if only one device has it."""
    if wanted in known:
        return known[wanted]
    named = [d for d in known.values() if d.name.lower() == wanted.strip().lower()]
    if len(named) == 1:
        return named[0]
    close = [d.id for d in named] or get_close_matches(wanted, known, n=5, cutoff=0.5)
    hint = f"Did you mean {', '.join(close)}?" if close else "Look it up with home_devices."
    raise ToolError(f"There is no device {wanted!r}. {hint}")
