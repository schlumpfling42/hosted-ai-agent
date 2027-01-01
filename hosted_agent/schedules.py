"""Scheduled tasks: what the agent does by itself at set times, such as every morning at 6."""

import asyncio
import calendar
import contextlib
import json
import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, Field, ValidationError, model_validator
from sqlalchemy import func, select

from .config import Settings
from .db import Conversation, Database, PlainText, Schedule, User, now
from .files import FileService
from .plugins.base import Plugin, ToolContext, ToolError, has_outside_text, tool

if TYPE_CHECKING:
    from .runs import RunService

logger = logging.getLogger(__name__)
PLUGIN = "schedules"
MAX_SCHEDULES = 50
LONGEST_SLEEP = 60  # Seconds. The clock may be changed, so look at it now and then.
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Date = date  # Timing has a field of that name.
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# Part of the message, like the instructions of a quick prompt.
INSTRUCTIONS = """\
[This is a scheduled task. The person set it up earlier and isn't here now, so nobody can answer a question. \
Do it now, and decide small things yourself.
- Your final answer is kept for the person to read later. Begin it with one short, plain sentence that sums \
up the outcome, because lists show only that sentence.
- Some tools need the person's permission. The task then waits for hours, so do everything else first, and \
use such a tool only if the task asks for it.
- Put a checklist, a plan or any longer result into the answer itself, below that sentence, as Markdown. \
Begin each thing to do with “- [ ] ”, and the person can tick it off there. Create a file only if the task \
asks for one, as md unless it names another format.
- If something that you need is missing or fails, such as a connector, say so. Don't make anything up.
- Don't offer more help, and don't end with a question.]"""


class ScheduleError(ValueError):
    """Something about a schedule that can't be, in words for the person."""


class Timing(BaseModel):
    """When a task runs: at `times`, on every day unless one of the others narrows that down."""

    times: list[Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]] = Field(
        min_length=1, max_length=24
    )
    days: list[Day] = []
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    date: Date | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if sum(map(bool, (self.days, self.day_of_month, self.date))) > 1:
            raise ValueError("Use only one of days, day_of_month and date")
        self.times = sorted(set(self.times))
        self.days = [d for d in DAYS if d in self.days] if len(set(self.days)) < 7 else []
        return self

    def includes(self, day: Date) -> bool:
        if self.date:
            return day == self.date
        if self.day_of_month:
            # The 31st means the last day of a shorter month.
            return day.day == min(self.day_of_month, calendar.monthrange(day.year, day.month)[1])
        return not self.days or DAYS[day.weekday()] in self.days

    def next(self, zone: ZoneInfo, after: datetime) -> datetime | None:
        """The first run later than `after`, or None if there is none left."""
        start = self.date or after.astimezone(zone).date()
        for offset in range(1 if self.date else 32):
            day = start + timedelta(days=offset)
            if not self.includes(day):
                continue
            moments = (
                datetime.combine(day, time.fromisoformat(t), tzinfo=zone).astimezone(UTC) for t in self.times
            )
            if later := [m for m in moments if m > after]:
                return min(later)
        return None


def zone_info(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, OSError, ZoneInfoNotFoundError):
        return ZoneInfo("UTC")


def known_zone(name: str) -> str:
    if zone_info(name).key != name:
        raise ValueError(f"{name!r} is not a time zone")
    return name


def local_time(moment: datetime, time_zone: str) -> str:
    zone = zone_info(time_zone)
    return f"{moment.astimezone(zone):%A %Y-%m-%d %H:%M}, time zone {zone.key}"


def first_line(text: str) -> str:
    """The first line of an answer, without the signs that format it."""
    lines = (
        re.sub(r"^[#>\s]+|^\s*[-+*] \[[ xX]\] |[*`]+", "", line).strip()
        for line in text.splitlines()
        if not line.lstrip().startswith("```")
    )
    return next((line for line in lines if re.search(r"\w", line)), "")


def is_paused(schedule: Schedule) -> bool:
    return schedule.paused and (schedule.paused_until is None or schedule.paused_until > now())


def plan(schedule: Schedule) -> datetime | None:
    """When it runs next, by its timing and its pause."""
    after = now()
    if schedule.paused:
        if schedule.paused_until is None:
            return None
        # A run at the very moment when the pause ends still counts.
        after = max(after, schedule.paused_until - timedelta(microseconds=1))
    return Timing.model_validate(schedule.timing).next(zone_info(schedule.time_zone), after)


class Change(BaseModel):
    """What to change about a task. Only what is set counts."""

    title: PlainText | None = Field(default=None, min_length=1, max_length=200)
    prompt: PlainText | None = Field(default=None, min_length=1, max_length=20_000)
    timing: Timing | None = None
    time_zone: Annotated[str, AfterValidator(known_zone)] | None = None
    paused: bool | None = None
    paused_until: datetime | None = None
    """With `paused`: when it goes on, by the clock in the task's time zone. None means no end."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.paused_until and (not self.paused or self.paused_until.tzinfo):
            raise ValueError("paused_until needs paused, and has no time zone of its own")
        return self


class ScheduleService:
    def __init__(self, db: Database, settings: Settings, files: FileService) -> None:
        self.db = db
        self.settings = settings
        self.files = files
        self.runs: RunService | None = None
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None

    # --- Managing tasks ---

    async def list_for(self, user_id: str) -> list[Schedule]:
        async with self.db.session() as session:
            rows = await session.scalars(
                select(Schedule).where(Schedule.user_id == user_id).order_by(Schedule.created_at)
            )
            return list(rows)

    async def get(self, user_id: str, schedule_id: str) -> Schedule | None:
        async with self.db.session() as session:
            found = await session.get(Schedule, schedule_id)
        return found if found and found.user_id == user_id else None

    async def add(
        self, user_id: str, title: str, prompt: str, timing: Timing, time_zone: str, model_id: str
    ) -> Schedule:
        schedule = Schedule(
            user_id=user_id,
            title=title,
            prompt=prompt,
            timing=timing.model_dump(mode="json"),
            time_zone=zone_info(time_zone).key,
            model_id=model_id,
            paused=False,
            paused_until=None,
        )
        schedule.next_run_at = plan(schedule)
        if schedule.next_run_at is None:
            raise ScheduleError("That time is already over")
        async with self.db.session.begin() as session:
            count = select(func.count()).select_from(Schedule).where(Schedule.user_id == user_id)
            if await session.scalar(count) >= MAX_SCHEDULES:
                raise ScheduleError(f"There are already {MAX_SCHEDULES} scheduled tasks. Delete one first.")
            session.add(schedule)
        self._changed.set()
        return schedule

    async def change(self, schedule: Schedule, change: Change) -> Schedule:
        async with self.db.session.begin() as session:
            found = await session.get(Schedule, schedule.id)
            if found is None:
                raise ScheduleError("That task no longer exists")
            found.title = change.title or found.title
            found.prompt = change.prompt or found.prompt
            if change.timing:
                found.timing = change.timing.model_dump(mode="json")
            found.time_zone = change.time_zone or found.time_zone
            if change.paused is not None:
                until = change.paused_until
                if until:
                    # In UTC, because SQLite stores the clock time and forgets the zone.
                    until = until.replace(tzinfo=zone_info(found.time_zone)).astimezone(UTC)
                    if until <= now():
                        raise ScheduleError("The pause has to end in the future")
                found.paused, found.paused_until = change.paused, until
            if change.timing or change.time_zone or change.paused is not None:
                found.next_run_at = plan(found)
                if found.next_run_at is None and not (found.paused and found.paused_until is None):
                    raise ScheduleError("It would never run again. Pick a later date for it.")
        self._changed.set()
        return found

    async def delete(self, schedule: Schedule) -> None:
        """Its results go with it, and the files that they made."""
        for run in [r for r in self.runs.active.values() if r.schedule_id == schedule.id]:
            await self.runs.stop(run)
        await self.files.delete_conversations(Conversation.schedule_id == schedule.id)
        async with self.db.session.begin() as session:
            if found := await session.get(Schedule, schedule.id):
                await session.delete(found)

    async def clear(self, schedule: Schedule, until: datetime) -> None:
        """Delete the results up to this moment. A run that is still going stays."""
        active = [r.conversation_id for r in self.runs.active.values() if r.schedule_id == schedule.id]
        await self.files.delete_conversations(
            Conversation.schedule_id == schedule.id,
            Conversation.created_at <= until,
            Conversation.id.not_in(active),
        )

    # --- Running them ---

    def start(self, runs: "RunService") -> None:
        self.runs = runs
        self._task = asyncio.create_task(self._work())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.wait([self._task])

    async def _work(self) -> None:
        while True:
            self._changed.clear()
            seconds = LONGEST_SLEEP
            try:
                await self._run_due()
                async with self.db.session() as session:
                    upcoming = await session.scalar(select(func.min(Schedule.next_run_at)))
                if upcoming:
                    left = (upcoming - now()).total_seconds()
                    # One that is still due could not be started just now, so don't try again at once.
                    seconds = min(left, LONGEST_SLEEP) if left > 0 else 1
            except Exception:
                logger.exception("Could not look for scheduled tasks")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), seconds)

    async def _run_due(self) -> None:
        async with self.db.session() as session:
            due = list(await session.scalars(select(Schedule.id).where(Schedule.next_run_at <= now())))
        for schedule_id in due:
            try:
                await self._take(schedule_id)
            except Exception:
                logger.exception("Could not start the scheduled task %s", schedule_id)

    async def _take(self, schedule_id: str) -> None:
        # The next time is set before the work starts, so that a crash can't make a task run twice.
        async with self.db.session.begin() as session:
            schedule = await session.get(Schedule, schedule_id)
            if schedule is None or schedule.next_run_at is None or schedule.next_run_at > now():
                return
            planned = schedule.next_run_at
            schedule.paused, schedule.paused_until = False, None
            schedule.next_run_at = plan(schedule)
        if now() - planned > timedelta(minutes=self.settings.schedule_catch_up_minutes):
            missed = f"Missed, because the service was off on {local_time(planned, schedule.time_zone)}."
            await self._record(schedule, "stopped", missed)
        else:
            await self.run(schedule)

    async def run(self, schedule: Schedule) -> str | None:
        """Start the task now. Returns the id of the conversation, or None if the person lost their access."""
        async with self.db.session() as session:
            user = await session.get(User, schedule.user_id)
        if not self.settings.may_sign_in(user.email):
            logger.warning("Scheduled task %s: its owner may no longer sign in", schedule.id)
            return None
        for earlier in [r for r in self.runs.active.values() if r.schedule_id == schedule.id]:
            if not earlier.waiting:
                return await self._record(
                    schedule, "stopped", "Left out, because the run before was still going."
                )
            earlier.last_text = "It waited for your answer until the next run."
            await self.runs.stop(earlier)

        app = self.settings.app
        model = app.model(schedule.model_id) or app.model(app.default_model)
        conversation_id = await self._record(schedule, "running", "")
        run = self.runs.reserve(
            schedule.user_id, conversation_id, time_zone=schedule.time_zone, schedule_id=schedule.id
        )
        try:
            blocks = [
                {"type": "text", "text": schedule.prompt},
                {"type": "context", "text": f"[Sent {local_time(now(), schedule.time_zone)}]"},
                {"type": "context", "text": INSTRUCTIONS},
            ]
            await self.runs.add_message(conversation_id, "user", blocks)
            self.runs.start(run, model, app.system_prompt)
        except BaseException:
            self.runs.release(run)
            raise
        return conversation_id

    async def _record(self, schedule: Schedule, outcome: str, note: str) -> str:
        app = self.settings.app
        async with self.db.session.begin() as session:
            conversation = Conversation(
                user_id=schedule.user_id,
                title=schedule.title,
                model_id=schedule.model_id if app.model(schedule.model_id) else app.default_model,
                system_prompt=app.system_prompt,
                quick=True,
                schedule_id=schedule.id,
                outcome=outcome,
                note=note,
                unread=outcome != "running",
            )
            session.add(conversation)
        if conversation.unread:
            self.runs.notifications.announce(conversation.id)
        return conversation.id


# --- The agent's tools ---

TIMES = """When it runs, as HH:MM on a 24-hour clock in the person's time zone, such as ["06:00"]. \
List every time if it runs several times a day."""
WEEKDAYS = "Only on these days of the week. All seven mean every day."
MONTHLY = "Only once a month, on this day"
ONCE = "Only once, on this day, as YYYY-MM-DD"


class NewTask(BaseModel):
    title: PlainText = Field(min_length=1, max_length=200, description="A few words, such as Morning mail")
    prompt: PlainText = Field(
        min_length=1,
        max_length=20_000,
        description="What to do each time, as a complete request in the person's language with every detail "
        "that they gave. It can't see this chat or its files. Leave out when it runs, and don't add how to "
        "save or deliver the result unless they said so.",
    )
    times: list[str] = Field(min_length=1, max_length=24, description=TIMES)
    days: list[Day] | None = Field(default=None, description=f"{WEEKDAYS} Leave it out for every day.")
    day_of_month: int | None = Field(default=None, ge=1, le=31, description=MONTHLY)
    date: str | None = Field(default=None, description=ONCE)


class TaskChange(BaseModel):
    task_id: str = Field(description="The task's id from list_scheduled_tasks")
    title: PlainText | None = Field(default=None, min_length=1, max_length=200)
    prompt: PlainText | None = Field(
        default=None, min_length=1, max_length=20_000, description="The whole new request, if it changes"
    )
    times: list[str] | None = Field(default=None, max_length=24, description=TIMES)
    days: list[Day] | None = Field(default=None, description=WEEKDAYS)
    day_of_month: int | None = Field(default=None, ge=1, le=31, description=MONTHLY)
    date: str | None = Field(default=None, description=ONCE)
    paused: bool | None = Field(default=None, description="true pauses it, false lets it go on")
    paused_until: str | None = Field(
        default=None,
        description="With paused: when it goes on, as YYYY-MM-DD for the start of that day, or "
        "YYYY-MM-DDTHH:MM. Leave it out to pause until the person says otherwise.",
    )


class TaskId(BaseModel):
    task_id: str = Field(description="The task's id from list_scheduled_tasks")


class Nothing(BaseModel):
    pass


class SchedulePlugin(Plugin):
    """How the agent sets up and changes tasks when someone asks for it."""

    name = PLUGIN

    def __init__(self, service: ScheduleService) -> None:
        super().__init__({})
        self.service = service

    @tool(
        "schedule_task",
        "Set up something for the agent to do later or again and again, such as every morning at 6, when the "
        "person asks for that. Don't do the task itself now. If they didn't say when, ask first.",
    )
    async def create(self, context: ToolContext, args: NewTask) -> str:
        with _errors():
            timing = Timing(
                times=args.times, days=args.days or [], day_of_month=args.day_of_month, date=args.date
            )
        await _confirm(context)
        async with self.service.db.session() as session:
            conversation = await session.get(Conversation, context.conversation_id)
        with _errors():
            schedule = await self.service.add(
                context.user_id, args.title, args.prompt, timing, context.time_zone, conversation.model_id
            )
        return (
            f"Scheduled: {_describe(schedule)}\n"
            "Tell the person what it will do and when it runs next. If it needs something that you have no "
            "tool for now, such as their mail, say that too. They find the results under Scheduled."
        )

    @tool(
        "list_scheduled_tasks",
        "List the person's scheduled tasks, with their ids, when they run, and whether they are paused.",
    )
    async def show(self, context: ToolContext, args: Nothing) -> str:
        schedules = await self.service.list_for(context.user_id)
        return "\n".join(map(_describe, schedules)) or "There are no scheduled tasks."

    @tool(
        "change_scheduled_task",
        "Change, pause or resume one of the person's scheduled tasks. Give only what changes.",
    )
    async def change(self, context: ToolContext, args: TaskChange) -> str:
        schedule = await self._find(context, args.task_id)
        with _errors():
            timing = Timing.model_validate(schedule.timing)
            if args.days or args.day_of_month or args.date:
                timing = timing.model_copy(
                    update={"days": args.days or [], "day_of_month": args.day_of_month, "date": args.date}
                )
            if args.times:
                timing = timing.model_copy(update={"times": args.times})
            # The copies were not checked.
            timing = Timing.model_validate(timing.model_dump(warnings=False))
            same = timing.model_dump(mode="json") == schedule.timing
            change = Change(
                title=args.title,
                prompt=args.prompt,
                timing=None if same else timing,
                paused=True if args.paused_until else args.paused,
                paused_until=args.paused_until or None,
            )
        await _confirm(context)
        with _errors():
            return f"Changed: {_describe(await self.service.change(schedule, change))}"

    @tool(
        "delete_scheduled_task",
        "Delete one of the person's scheduled tasks for good. To stop it for a while, pause it instead.",
    )
    async def remove(self, context: ToolContext, args: TaskId) -> str:
        schedule = await self._find(context, args.task_id)
        await context.ask(
            f"This deletes “{schedule.title}” and all its results, with the files that they made."
        )
        await self.service.delete(schedule)
        return f"Deleted “{schedule.title}”."

    async def _find(self, context: ToolContext, schedule_id: str) -> Schedule:
        schedule = await self.service.get(context.user_id, schedule_id)
        if schedule is None:
            raise ToolError("There is no task with that id. Look it up with list_scheduled_tasks.")
        return schedule


async def _confirm(context: ToolContext) -> None:
    """A scheduled task goes on for a long time, so a web page or a mail must not be able to set one up."""
    if has_outside_text(context.history):
        await context.ask(
            "The agent has read text from the web or a connector in this chat. "
            "Allow this only if it is what you asked for."
        )


@contextlib.contextmanager
def _errors() -> Any:
    """Tells the model what was wrong."""
    try:
        yield
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ToolError(problems) from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def _describe(schedule: Schedule) -> str:
    timing = {k: v for k, v in schedule.timing.items() if v}
    if not is_paused(schedule):
        state = None
    elif schedule.paused_until:
        state = f"until {local_time(schedule.paused_until, schedule.time_zone)}"
    else:
        state = "until the person resumes it"
    parts = {
        "id": schedule.id,
        "title": schedule.title,
        "prompt": schedule.prompt,
        **timing,
        "paused": state,
        "next_run": local_time(schedule.next_run_at, schedule.time_zone) if schedule.next_run_at else None,
    }
    return json.dumps({k: v for k, v in parts.items() if v}, ensure_ascii=False)
