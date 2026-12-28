"""Settings users change at run time: ``/api/settings/run-limits`` for the browser and the same under
``/api/v1`` (ADR-039). A change publishes ``settings.changed`` and takes effect for executions that start
afterwards."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact import identity, personal_settings
from openartifact.agents import runtimes as agent_runtimes
from openartifact.agents.external.management import BusyError, RuntimeStatus
from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep, SessionDep
from openartifact.api.status_cache import (
    cached_storage,
    cached_tools,
    invalidate_runtimes,
    invalidate_storage,
)
from openartifact.cache import Rendered
from openartifact.engine import history as history_module
from openartifact.engine import limits as run_limits
from openartifact.engine import quota, retention
from openartifact.engine.history import Changes
from openartifact.engine.limits import RunLimitsRead, RunLimitsWrite, load_limits, save_limits
from openartifact.engine.stop_switch import StopState
from openartifact.engine.storage import (
    RUN_OUTPUT_CHARS,
    STEP_OUTPUT_CHARS,
    load_policy,
    output_kib_most,
)
from openartifact.security import require_operator

#: The dependency of the routes only the operator may use (SA-02): a managed token gets 403.
OPERATOR = [Depends(require_operator)]

DESCRIPTION = (
    "``max_steps`` (10 to 100000, default 1000): steps one execution may take, the actions and the nodes of "
    "their definitions together; a pipeline that loops fails at it. ``time_limit_minutes`` (0 to 10080, "
    "default 0 = none): how long one execution may run; the node that runs then is stopped and the "
    "execution fails. ``list_max_items`` (1 to 1000, default 200): the most items of a list the Split List and Join List nodes take in, "
    "more fails with the error kind ``limit_reached``. ``loop_max_rounds`` (1 to 1000, default 100): the most rounds a Repeat node "
    "runs, whatever its own setting says; the smaller of the two counts, and a Repeat that reaches it leaves by its output Limit reached. "
    "``workbench_max_files`` (1 to 1000, default 50), ``workbench_max_file_kib`` (1 to 10240, default 1024) and ``workbench_max_total_kib`` "
    "(1 to 102400, default 5120): the most files an execution may keep in the Workbench of its card, the most KiB of one file and of all its files; "
    "a Workbench node that would pass one fails with the error kind ``limit_reached``. "
    "``content_max_chars`` (100000 to 250000, default 100000), ``value_max_kib`` (960 to 2048, default 960) and ``context_default_kib`` "
    "(1 to ``value_max_kib``, default 960) are the sizes (ADR-178): the length of a content text, the size of a value a run keeps whole and the "
    "default size of a Build Context package. They are stored and frozen with an execution like the others; a request reads the sizes stored now. "
    "``long_texts`` gives the lengths of the saved texts longer than 100000 characters (``cards``, ``comments``, ``agent_prompts``), longest first: "
    "a lower ``content_max_chars`` leaves them as they are, whole and readable, and the form counts them before it is saved. "
    "A change that breaks a rule between them and the operator's limits is refused with ``422`` and one sentence that names the value it needs "
    "(``value_max_kib``, ``OPENARTIFACT_MAX_REQUEST_BYTES``, ``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``); ``notes`` say what is worth knowing and refuse nothing. "
    "An execution keeps the limits it started with. ``max_concurrent_runs`` is the "
    "operator's ``OPENARTIFACT_MAX_CONCURRENT_RUNS``, ``max_request_bytes`` and ``run_inputs_max_bytes`` are ``OPENARTIFACT_MAX_REQUEST_BYTES`` and "
    "``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``, all read-only."
)

PERSONAL = (
    "Personal preferences of the user (a single-user system): ``mark_resolved_references`` (default off) marks the text "
    "a ``${card.x}`` reference stands for, in the artifact dialog and on the board's cards; ``show_stop_switch`` (default off) "
    "offers the emergency stop (``/settings/stop``), and cannot be switched off while the emergency stop is on; ``max_parallel_executions`` "
    "(1 to 999, default ``null`` = no limit) is the most executions at the same time, a real start above it is queued with ``202`` (ADR-129, ADR-100); a dry run is never held back. "
    '``decimal_separator`` (``"."`` default or ``","``, cannot be cleared) is the decimal mark of the numbers in conditions; a run freezes it at its start (card #454). Which settings exist and '
    "their defaults are declared in the form manifest ``ui/forms/personal.yaml``. A change takes effect at once. ``execution_quota`` "
    "(default ``null`` = none, up to 999) and ``quota_weight_claude_code`` / ``quota_weight_opencode`` / ``quota_weight_internal`` "
    "(defaults 1.0, 0.9, 0.2, up to 100, cannot be cleared) are the weighted quota in session points, the quota a number more than 0, a weight a number from 0 (0 takes no place: that kind is never held back and counts for nothing) "
    "with at most two decimals; they are only stored for now and start nothing, wait for nothing and refuse nothing (ADR-128). The ``storage_*`` "
    "settings are the *Data storage* limits (ADR-084): all default to ``null`` (the operator's default, the size a stored output follows, or off), "
    "and ``null`` clears one; ``storage_step_output_kib`` and ``storage_run_output_kib`` count KiB of characters (1024 characters each) and are at "
    "most what a stored output follows: a step the size of a value kept whole, an execution that and 64 KiB, at least 1024 (``value_max_kib`` of the run limits, card #632). ``notification_duration_success`` / ``_info`` / ``_warning`` / ``_error`` (2 to 60 seconds, defaults 5, 5, 8, 8) and "
    "``notification_max_visible`` (1 to 10, default 4) are the display of the temporary notifications; ``null`` (the default) is the default number."
)


#: The *Data storage* settings with their bounds and what they are called in an error (ADR-084); ``None`` clears one. The most of the two
#: limits of a stored output is the size a stored output follows (card #632, WP5): here at the default size of a value, :func:`storage_bounds`
#: at the size stored now. They count KiB of characters (1024 characters each), not bytes.
STORAGE_BOUNDS: dict[str, tuple[int, int, str]] = {
    "storage_keep_executions": (0, 100000, "Executions kept per artifact (0 keeps all)"),
    "storage_step_data_days": (1, 36500, "Empty step outputs after (days)"),
    "storage_workbench_days": (1, 36500, "Delete the Workbench of an archived card after (days)"),
    "storage_run_data_mib": (1, 1000000, "Limit for the data of all executions (MiB)"),
    "storage_step_output_kib": (
        1,
        STEP_OUTPUT_CHARS // 1024,
        "Longest stored output of a step (Ki characters)",
    ),
    "storage_run_output_kib": (
        1,
        RUN_OUTPUT_CHARS // 1024,
        "Longest stored output of an execution (Ki characters)",
    ),
    "storage_clean_interval_hours": (1, 8760, "Clean automatically every (hours)"),
    "storage_warn_mib": (1, 10000000, "Warn when the database is larger than (MiB)"),
}


def storage_bounds() -> dict[str, tuple[int, int, str]]:
    """:data:`STORAGE_BOUNDS` with the most of the two limits of a stored output at the size of a value in effect (in a request: stored now)."""
    bounds = dict(STORAGE_BOUNDS)
    for key, most in output_kib_most().items():
        low, _, what = bounds[key]
        bounds[key] = (low, most, what)
    return bounds


#: The notification settings (how long a type stays, how many stand at once) with their bounds and what they are called in an error; ``None``
#: is the default (the page's own numbers: 5, 5, 8 and 8 seconds, 4 notifications).
NOTIFICATION_BOUNDS: dict[str, tuple[int, int, str]] = {
    "notification_duration_success": (2, 60, "Success notifications stay for (seconds)"),
    "notification_duration_info": (2, 60, "Information notifications stay for (seconds)"),
    "notification_duration_warning": (2, 60, "Warning notifications stay for (seconds)"),
    "notification_duration_error": (2, 60, "Error notifications stay for (seconds)"),
    "notification_max_visible": (1, 10, "Notifications shown at once"),
}


#: The limit of executions at the same time (ADR-100) with its bounds; ``None`` is no limit.
PARALLEL_BOUNDS: dict[str, tuple[int, int, str]] = {
    "max_parallel_executions": (1, 999, "Limit parallel executions"),
}


#: The weighted quota (ADR-128): the highest number and what it is called in an error; the quota may be empty (``None``), a weight may not.
QUOTA_BOUNDS: dict[str, tuple[int, str]] = {
    "execution_quota": (999, "Execution quota"),
    "quota_weight_claude_code": (100, "Weight of Claude Code"),
    "quota_weight_opencode": (100, "Weight of OpenCode"),
    "quota_weight_internal": (100, "Weight of the internal runner"),
}


def _default(name: str) -> Any:
    """The default of a personal setting: the form manifest is the one place that declares it."""
    return personal_settings.defaults()[name]


async def read_personal(session: AsyncSession) -> PersonalSettingsRead:
    """The personal settings as ``GET /api/settings/personal`` answers them (the route and the first HTML of a page read them here)."""
    return PersonalSettingsRead(**await personal_settings.load(session))


class PersonalSettingsRead(BaseModel):
    """The personal settings; what was never set has the default of the manifest."""

    mark_resolved_references: bool = _default("mark_resolved_references")
    show_stop_switch: bool = _default("show_stop_switch")
    board_view: Literal["classic", "grouped"] = _default("board_view")
    board_groups_open: Literal["closed", "open"] = _default("board_groups_open")
    board_progress: Literal["both", "bar", "number"] = _default("board_progress")
    max_parallel_executions: int | None = _default("max_parallel_executions")
    decimal_separator: Literal[".", ","] = _default("decimal_separator")
    execution_quota: float | None = _default("execution_quota")
    quota_weight_claude_code: float = _default("quota_weight_claude_code")
    quota_weight_opencode: float = _default("quota_weight_opencode")
    quota_weight_internal: float = _default("quota_weight_internal")
    storage_keep_executions: int | None = _default("storage_keep_executions")
    storage_step_data_days: int | None = _default("storage_step_data_days")
    storage_workbench_days: int | None = _default("storage_workbench_days")
    storage_run_data_mib: int | None = _default("storage_run_data_mib")
    storage_step_output_kib: int | None = _default("storage_step_output_kib")
    storage_run_output_kib: int | None = _default("storage_run_output_kib")
    storage_clean_interval_hours: int | None = _default("storage_clean_interval_hours")
    storage_warn_mib: int | None = _default("storage_warn_mib")
    notification_duration_success: int | None = _default("notification_duration_success")
    notification_duration_info: int | None = _default("notification_duration_info")
    notification_duration_warning: int | None = _default("notification_duration_warning")
    notification_duration_error: int | None = _default("notification_duration_error")
    notification_max_visible: int | None = _default("notification_max_visible")


class PersonalSettingsWrite(BaseModel):
    """A change of personal settings; a field that is left out keeps its value, a name nobody declared is refused."""

    model_config = ConfigDict(extra="forbid", strict=True)

    mark_resolved_references: bool | None = None
    show_stop_switch: bool | None = None
    board_view: Literal["classic", "grouped"] | None = None
    board_groups_open: Literal["closed", "open"] | None = None
    board_progress: Literal["both", "bar", "number"] | None = None
    max_parallel_executions: int | None = None
    decimal_separator: Literal[".", ","] | None = None
    execution_quota: float | None = None
    quota_weight_claude_code: float | None = None
    quota_weight_opencode: float | None = None
    quota_weight_internal: float | None = None
    storage_keep_executions: int | None = None
    storage_step_data_days: int | None = None
    storage_workbench_days: int | None = None
    storage_run_data_mib: int | None = None
    storage_step_output_kib: int | None = None
    storage_run_output_kib: int | None = None
    storage_clean_interval_hours: int | None = None
    storage_warn_mib: int | None = None
    notification_duration_success: int | None = None
    notification_duration_info: int | None = None
    notification_duration_warning: int | None = None
    notification_duration_error: int | None = None
    notification_max_visible: int | None = None

    @model_validator(mode="after")
    def _bounds(self) -> PersonalSettingsWrite:
        """The limits of the *Data storage* settings, in plain words (``None`` clears a setting)."""
        if "board_view" in self.model_fields_set and self.board_view is None:
            raise ValueError("Board view: choose classic or grouped")
        if "board_groups_open" in self.model_fields_set and self.board_groups_open is None:
            raise ValueError("Accordions: choose closed or open")
        if "board_progress" in self.model_fields_set and self.board_progress is None:
            raise ValueError("Parent progress: choose both, bar or number")
        if "decimal_separator" in self.model_fields_set and self.decimal_separator is None:
            raise ValueError("Decimal separator: choose a point or a comma")
        self._check_quota()
        for name, (low, high, what) in {
            **storage_bounds(),
            **PARALLEL_BOUNDS,
            **NOTIFICATION_BOUNDS,
        }.items():
            value = getattr(self, name)
            if value is not None and not low <= value <= high:
                raise ValueError(f"{what}: use a number from {low} to {high}, or leave it empty")
        return self

    def _check_quota(self) -> None:
        """The weighted quota (ADR-128): the quota is empty or a number more than 0 with at most two decimals up to 999; a weight is a number
        from 0 (card #435: it takes no place) with at most two decimals up to 100 and cannot be cleared (it has a default, ``null`` is no way to reset it)."""
        for name, (high, what) in QUOTA_BOUNDS.items():
            if name not in self.model_fields_set:
                continue
            value = getattr(self, name)
            if value is None and name == "execution_quota":
                continue
            is_quota = name == "execution_quota"
            try:
                if (
                    value is None
                    or (quota.check_quota if is_quota else quota.check_weight)(value) > high
                ):
                    raise ValueError("out of bounds")
            except ValueError:
                allowed = "more than 0" if is_quota else "of at least 0"
                empty = ", or leave it empty" if is_quota else "; 0 takes no place"
                raise ValueError(
                    f"{what}: use a number {allowed} with at most two decimals, up to {high}{empty}"
                ) from None


class RuntimeRead(BaseModel):
    """One external runtime: what is installed, what is wanted, and whether an install can be ordered now."""

    runtime: Literal["claude_code", "opencode"]
    label: str
    cli: str
    installed: str | None
    previous: str | None
    pinned: str
    state: Literal["not_installed", "up_to_date", "update_available"]
    can_install: bool
    reason: str | None
    #: ``not_sandbox``, ``network_off``, ``runner_unreachable`` or ``tools_unreadable`` while ``reason`` is set.
    reason_code: (
        Literal["not_sandbox", "network_off", "runner_unreachable", "tools_unreadable"] | None
    )
    can_rollback: bool
    installing: bool


class RuntimeOrderRead(BaseModel):
    """How an install or a rollback ended; ``error`` is a safe text (never a key or a path of the host)."""

    ok: bool
    error: str | None
    runtime: RuntimeRead


def _runtime_read(status: RuntimeStatus) -> RuntimeRead:
    return RuntimeRead(**status.__dict__)


class StopWrite(BaseModel):
    """Switch the emergency stop on (``true``) or off (``false``)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    active: bool


class StorageCategoryRead(BaseModel):
    """What one kind of limit would delete or empty: how many entries and how many bytes."""

    key: str
    label: str
    entries: int
    bytes: int


class StoragePlanRead(BaseModel):
    """What a cleaning pass does now (the preview is exactly this)."""

    categories: list[StorageCategoryRead]
    entries: int
    bytes: int


class StorageTableRead(BaseModel):
    name: str
    bytes: int | None
    rows: int | None


class StorageInfoRead(BaseModel):
    """The database file: its size and the log's, the pages, the biggest tables."""

    file_bytes: int
    wal_bytes: int
    page_size: int
    pages: int
    free_pages: int
    free_bytes: int
    tables: list[StorageTableRead]
    tables_by: str
    warn_bytes: int | None
    over_warning: bool


class StorageStatusRead(BaseModel):
    db: StorageInfoRead
    run_data_bytes: int
    last_clean: dict[str, Any] | None
    interval_hours: int | None
    #: When the background cleaner runs next (``None`` while it is off).
    next_clean_at: str | None = None
    #: What a field the user has not set stands for (the settings key to a number): the engine's own value.
    defaults: dict[str, int] = {}
    #: The most a field may hold when it depends on another setting (the settings key to a number): the two limits of a stored output follow
    #: the size of a value kept whole (card #632, WP5).
    maxima: dict[str, int] = {}
    #: The number a switch of a limit that is off gives when it is switched on.
    on_values: dict[str, int] = {}


class StorageReportRead(BaseModel):
    """What a pass did: the plan it carried out, the file before and after, and whether the write-ahead log is empty now."""

    plan: StoragePlanRead
    wal: dict[str, Any]
    before: dict[str, int]
    after: dict[str, int]
    at: str


class ShrinkRead(BaseModel):
    before: dict[str, int]
    after: dict[str, int]
    wal: dict[str, Any]


RUNTIMES = (
    "The external coding-agent CLIs an agent may run in (ADR-116, addendum 2: ``claude_code`` and ``opencode``), installed into the tools "
    "volume by a job of the runner. Operator only. ``installed`` is the version in use, ``previous`` the one a rollback goes back to, "
    "``pinned`` the version the operator wants (``OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION`` / ``..._OPENCODE_VERSION``); ``state`` is "
    "``not_installed``, ``up_to_date`` or ``update_available``. ``can_install`` is false while an install is not possible and ``reason`` says "
    "why, naming the setting. An install always installs the pinned version: the request names none. One order runs at a time (``409`` "
    "``busy``). Publishes ``settings.changed`` with ``runtimes``."
)

STORAGE = (
    "Data storage (ADR-084). Limits are the personal settings ``storage_*``; all are empty by default and then change nothing. "
    "What a user can see or fetch is removed only by those limits and the retention rules; cards, comments and activity never. "
    "A running execution is never touched."
)


STOP = (
    "The emergency stop (ADR-076): while ``active`` no execution starts from any source (browser, API, MCP) and every execution "
    "that runs is aborted when the switch goes on (``aborted`` counts them). A refused start is ``409`` with ``code`` "
    "``stopped``. The state is kept across restarts; a new system has it off. Switching on needs the personal setting "
    "``show_stop_switch`` (``available``), else ``409`` ``stop_unavailable``; switching off is always allowed. A run whose stop failed "
    "is named in ``not_stopped`` (the field is left out when none is). Cards, pipelines, "
    "actions, guards and the history keep working."
)


RETENTION = (
    "What happens to finished executions, for all artifacts: a list of rules, each ``when`` a tree of groups "
    "(``mode`` ``all`` or ``any``) holding conditions on ``status`` (done, failed, stopped), ``started_by``, "
    "``pipeline`` (name, ignoring case), ``age`` (``older_than`` seconds) and ``position`` (``beyond`` the newest "
    "N of the artifact), ``then`` an ``action`` (``delete``: for good, with the steps) or ``actions`` (``delete`` and ``notify``: when the rule deleted "
    "something, one success notification names it and leads to the executions, whatever the number deleted; ``notify`` needs ``delete``; a rule "
    "with one action is written as ``action`` alone). A running execution is "
    "never touched and a rule without conditions does nothing. The rules are checked whenever an execution is "
    "added or finishes."
)


def build_settings_router(
    prefix: str, tags: Sequence[str], dependencies: Sequence[Any] = ()
) -> APIRouter:
    router = APIRouter(
        prefix=f"{prefix}/settings",
        tags=list(tags),
        dependencies=list(dependencies),
        responses=GATED,
    )
    tag = "v1_" if "v1" in prefix else ""

    async def instance(request: Request, session: SessionDep) -> run_limits.Instance:
        """What the sizes are checked against: the operator's limits and the user's longest stored output of a step."""
        settings = request.app.state.settings
        policy = await load_policy(session)
        return run_limits.Instance(
            max_request_bytes=settings.max_request_bytes,
            run_inputs_max_bytes=settings.run_inputs_max_bytes,
            step_output_chars=policy.step_output_chars,
            run_output_chars=policy.run_output_chars,
        )

    async def read(request: Request, session: SessionDep) -> RunLimitsRead:
        limits, changed = await load_limits(session)
        facts = await instance(request, session)
        return RunLimitsRead(
            max_steps=limits.max_steps,
            time_limit_minutes=limits.time_limit_minutes,
            list_max_items=limits.list_max_items,
            loop_max_rounds=limits.loop_max_rounds,
            workbench_max_files=limits.workbench_max_files,
            workbench_max_file_kib=limits.workbench_max_file_kib,
            workbench_max_total_kib=limits.workbench_max_total_kib,
            content_max_chars=limits.content_max_chars,
            value_max_kib=limits.value_max_kib,
            context_default_kib=limits.context_default_kib,
            context_default_kib_bounds=(run_limits.CONTEXT_DEFAULT_KIB_MIN, limits.value_max_kib),
            max_concurrent_runs=request.app.state.settings.max_concurrent_runs,
            max_request_bytes=facts.max_request_bytes,
            run_inputs_max_bytes=facts.run_inputs_max_bytes,
            notes=run_limits.check(limits, facts).notes,
            long_texts=await run_limits.long_texts(session),
            updated_at=changed,
        )

    @router.get(
        "/run-limits",
        response_model=RunLimitsRead,
        name=f"{tag}get_run_limits",
        summary="Get the run limits",
        description=DESCRIPTION,
    )
    async def get_run_limits(request: Request, session: SessionDep) -> RunLimitsRead:
        return await read(request, session)

    @router.put(
        "/run-limits",
        response_model=RunLimitsRead,
        name=f"{tag}put_run_limits",
        summary="Change the run limits",
        description=DESCRIPTION
        + " A field that is left out keeps its value. Publishes ``settings.changed``.",
        responses=errors(422, write=True, body=True),
        dependencies=OPERATOR,
    )
    async def put_run_limits(
        payload: RunLimitsWrite, request: Request, session: SessionDep
    ) -> RunLimitsRead:
        stored, _ = await load_limits(session)
        checked = run_limits.check(
            stored.merged(payload), await instance(request, session), payload.model_fields_set
        )
        if checked.errors:  # one sentence: the first rule the change breaks, nothing stored
            raise HTTPException(422, checked.errors[0])
        await save_limits(session, payload)
        await session.commit()
        source = getattr(request.app.state, "size_limits", None)
        if isinstance(source, run_limits.LimitsSource):
            await source.refresh(
                session
            )  # the requests and the background read the new values from now on (ADR-178)
        # The status shows the most of a stored output, which follows these limits. Dropped after
        # the refresh: a read that starts while the refresh awaits would keep the old maxima.
        invalidate_storage(request.app.state.cache)
        result = await read(request, session)
        request.app.state.event_bus.publish(
            "settings.changed", {"run_limits": result.model_dump(mode="json")}
        )
        return result

    class RulesRead(retention.Rules):
        """The retention rules as stored."""

    class RulesSaved(retention.Rules):
        """The rules and how many executions saving them deleted."""

        deleted: int

    class RulesPreview(BaseModel):
        matching: int
        per_rule: list[int]

    @router.get(
        "/retention",
        response_model=RulesRead,
        name=f"{tag}get_retention",
        summary="Get the retention rules",
        description=RETENTION,
    )
    async def get_retention(session: SessionDep) -> retention.Rules:
        return await retention.load_rules(session)

    @router.put(
        "/retention",
        response_model=RulesSaved,
        name=f"{tag}put_retention",
        summary="Change the retention rules",
        description=RETENTION
        + " Saving applies them to the executions that exist: the finished ones the rules match are deleted at once.",
        responses=errors(422, write=True, body=True),
        dependencies=OPERATOR,
    )
    async def put_retention(
        payload: retention.Rules, request: Request, session: SessionDep
    ) -> dict[str, Any]:
        await retention.save_rules(session, payload)
        changes = Changes()
        history = request.app.state.engine.history
        deleted = await history.apply_rules(session, changes)
        await session.commit()
        invalidate_storage(
            request.app.state.cache
        )  # the rules deleted executions: the status counts their data
        history.publish(changes)
        request.app.state.event_bus.publish(
            "settings.changed", {"retention": payload.model_dump(mode="json")}
        )
        return {**payload.model_dump(mode="json"), "deleted": deleted}

    @router.post(
        "/retention/preview",
        response_model=RulesPreview,
        name=f"{tag}preview_retention",
        summary="How many executions rules would delete",
        description="Counts the finished executions these rules match now; nothing is stored or deleted.",
        responses=errors(422, write=True, body=True),
    )
    async def preview_retention(payload: retention.Rules, session: SessionDep) -> RulesPreview:
        now = history_module.utcnow()
        found = await retention.matching_ids(session, payload, now)
        return RulesPreview(
            matching=len(found), per_rule=await retention.count_per_rule(session, payload, now)
        )

    # ── The emergency stop ──────────────────────────────────────────────────

    @router.get(
        "/stop",
        response_model=StopState,
        name=f"{tag}get_stop",
        summary="Get the emergency stop",
        description=STOP,
    )
    async def get_stop(service: ServiceDep) -> StopState:
        return await service.stop_switch_state()

    @router.put(
        "/stop",
        response_model=StopState,
        name=f"{tag}put_stop",
        summary="Switch the emergency stop on or off",
        description=STOP + " Publishes ``settings.changed`` with ``stop``.",
        responses=errors(409, 422, write=True, body=True),
    )
    async def put_stop(payload: StopWrite, service: ServiceDep) -> StopState:
        return await service.set_stop_switch(payload.active)

    # ── Personal settings ────────────────────────────────────────────────

    @router.get(
        "/personal",
        response_model=PersonalSettingsRead,
        name=f"{tag}get_personal",
        summary="Get personal settings",
        description=PERSONAL,
    )
    async def get_personal(session: SessionDep) -> PersonalSettingsRead:
        return await read_personal(session)

    @router.put(
        "/personal",
        response_model=PersonalSettingsRead,
        name=f"{tag}put_personal",
        summary="Change personal settings",
        description=PERSONAL
        + " A field that is left out keeps its value. Publishes ``settings.changed``.",
        responses=errors(409, 422, write=True, body=True),
        dependencies=OPERATOR,
    )
    async def put_personal(
        payload: PersonalSettingsWrite, request: Request, session: SessionDep, service: ServiceDep
    ) -> PersonalSettingsRead:
        person = identity.current()
        if (
            person is None
        ):  # the gate let the request in, but nobody acts as a person: there is nobody whose settings these would be
            raise HTTPException(
                403, "No person acts for this request: personal settings cannot be changed"
            )
        if payload.show_stop_switch is False:
            await service.refuse_hiding_active_stop()
        await personal_settings.save(session, payload.model_dump(exclude_unset=True), person)
        await session.commit()
        if any(key.startswith("storage_") for key in payload.model_fields_set):
            invalidate_storage(
                request.app.state.cache
            )  # the status shows the cleaner's interval and limits
        result = PersonalSettingsRead(**await personal_settings.load(session, person))
        bus = request.app.state.event_bus
        # the engine's limits are the operator's settings (the engine reads them as his): another person's do not move them
        engine_is_hers = person.id == identity.OPERATOR.id
        if engine_is_hers and "max_parallel_executions" in payload.model_fields_set:
            # the engine decides at the start, before any await: it remembers the number
            request.app.state.engine.set_parallel_limit(result.max_parallel_executions)
        if engine_is_hers and payload.model_fields_set & {
            "execution_quota",
            *quota.SETTING_WEIGHT.values(),
        }:
            # likewise: the engine checks what waits against the new numbers at once (ADR-128)
            request.app.state.engine.set_quota(result.model_dump())
        bus.publish("settings.changed", {"personal": result.model_dump(mode="json")})
        if payload.show_stop_switch is not None:
            # whether the emergency stop is offered changed with the setting: the pages that show it hear it
            state = await service.stop_switch_state()
            bus.publish("settings.changed", {"stop": state.model_dump(mode="json")})
        return result

    # ── External runtimes ────────────────────────────────────────────────

    async def runtime_states(request: Request) -> list[RuntimeRead]:
        manager = request.app.state.runtimes
        # the volume is read by an agent job: kept 30 s and read once for all who ask at once; what an order does now is read live
        read = cached_tools(request.app.state.cache, manager.read_tools)
        return [_runtime_read(found) for found in await manager.status(read)]

    @router.get(
        "/runtimes",
        response_model=list[RuntimeRead],
        name=f"{tag}get_runtimes",
        summary="Get the external runtimes and what is installed",
        description=RUNTIMES,
        responses=errors(403),
        dependencies=OPERATOR,
    )
    async def get_runtimes(request: Request) -> list[RuntimeRead]:
        return await runtime_states(request)

    async def order(runtime: str, request: Request, *, install: bool) -> RuntimeOrderRead:
        if runtime not in agent_runtimes.EXTERNAL_RUNTIMES:
            raise HTTPException(404, "Unknown runtime")
        manager = request.app.state.runtimes
        cache = request.app.state.cache
        invalidate_runtimes(cache)  # a load that began before the order must not outlive it
        try:
            report = await (manager.install(runtime) if install else manager.rollback(runtime))
        except BusyError as busy:
            raise HTTPException(409, {"code": "busy", "message": str(busy)}) from None
        finally:
            invalidate_runtimes(cache)
        states = await runtime_states(request)
        request.app.state.event_bus.publish(
            "settings.changed", {"runtimes": [s.model_dump(mode="json") for s in states]}
        )
        return RuntimeOrderRead(
            ok=report.ok,
            error=report.error,
            runtime=next(s for s in states if s.runtime == runtime),
        )

    @router.post(
        "/runtimes/{runtime}/install",
        response_model=RuntimeOrderRead,
        name=f"{tag}install_runtime",
        summary="Install the pinned version of an external runtime",
        description=RUNTIMES
        + " Takes no body: the version is the operator's setting. A failed install answers ``200`` with ``ok`` false and the reason.",
        responses=errors(404, 409, 422, write=True),
        dependencies=OPERATOR,
    )
    async def install_runtime(runtime: str, request: Request) -> RuntimeOrderRead:
        return await order(runtime, request, install=True)

    @router.post(
        "/runtimes/{runtime}/rollback",
        response_model=RuntimeOrderRead,
        name=f"{tag}rollback_runtime",
        summary="Go back to the previous version of an external runtime",
        description=RUNTIMES + " Takes no body.",
        responses=errors(404, 409, 422, write=True),
        dependencies=OPERATOR,
    )
    async def rollback_runtime(runtime: str, request: Request) -> RuntimeOrderRead:
        return await order(runtime, request, install=False)

    # ── Data storage ─────────────────────────────────────────────────────

    @router.get(
        "/storage",
        response_model=StorageStatusRead,
        name=f"{tag}get_storage",
        summary="Get the size of the database and the state of the cleaner",
        description=STORAGE
        + " The size of the file and of its write-ahead log, the free pages, the biggest tables, the data of all executions, the "
        "last pass and the interval of the background cleaner.",
    )
    async def get_storage(request: Request) -> Response:
        storage = request.app.state.storage

        async def load() -> Rendered:
            status = StorageStatusRead(**await storage.status())
            return Rendered(status.model_dump_json().encode())

        # the same for everyone who may ask (the cleaner's policy is the operator's): kept 30 s, scanned once for all who ask at once
        found = await cached_storage(request.app.state.cache, load)
        return Response(found.body, media_type=found.media_type)

    @router.post(
        "/storage/preview",
        response_model=StoragePlanRead,
        name=f"{tag}preview_storage",
        summary="Preview a cleaning pass",
        description=STORAGE
        + " What a pass would delete or empty now, per kind, in entries and bytes; nothing is changed.",
        responses=errors(write=True),
    )
    async def preview_storage(request: Request) -> StoragePlanRead:
        return StoragePlanRead(**(await request.app.state.storage.preview()).to_data())

    @router.post(
        "/storage/clean",
        response_model=StorageReportRead,
        name=f"{tag}clean_storage",
        summary="Clean now",
        description=STORAGE
        + " Carries out exactly what the preview shows, then truncates the write-ahead log. ``409`` ``busy`` while a pass runs.",
        responses=errors(409, write=True),
        dependencies=OPERATOR,
    )
    async def clean_storage(request: Request) -> StorageReportRead:
        report = await request.app.state.storage.clean()
        return StorageReportRead(
            plan=StoragePlanRead(**report.plan),
            wal=report.wal,
            before=report.before,
            after=report.after,
            at=report.at,
        )

    @router.post(
        "/storage/shrink",
        response_model=ShrinkRead,
        name=f"{tag}shrink_storage",
        summary="Shrink the database",
        description=STORAGE
        + " Rewrites the file (VACUUM): it needs about as much free disk space as the file and its log take and holds the database "
        "for a moment; take a backup first. ``409`` ``not_enough_space`` when the disk has less free, ``409`` ``busy`` while a pass runs.",
        responses=errors(409, write=True),
        dependencies=OPERATOR,
    )
    async def shrink_storage(request: Request) -> ShrinkRead:
        return ShrinkRead(**await request.app.state.storage.shrink())

    return router
