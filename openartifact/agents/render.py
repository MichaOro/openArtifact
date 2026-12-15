"""Prompts and their inputs: the one place that fills ``${input.NAME}`` (pure functions, no database).

An agent declares inputs; its prompts use them as ``${input.NAME}`` and may read a field of the card as ``${card.NAME}`` (ADR-064). A prompt
never reads nodes, variables or secrets of a run, so an agent does not depend on the nodes of a pipeline: ``prompt_problems`` REFUSES
``${node...}``, ``${var...}``, ``${(...)`` and ``${secret:...}`` in a prompt (``_FOREIGN``). The agent node maps each input to a text
that may hold the run context's references (``${node...}``, ``${var...}``, ``${card...}``), one ``name = value`` per line; that is where
anything else reaches the prompt. Secrets are no source there either: ``${secret:...}`` is refused in mappings, too.

Order of a run: the mapping is resolved against the run context, the values are checked against the
declared types, then the prompts are filled in one pass (a value that contains ``${input.x}`` stays
that text). The preview uses the same functions with example values.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from openartifact.agents.artifact_inputs import ARTIFACT_SAMPLES, NO_ARTIFACT
from openartifact.agents.schemas import InputState
from openartifact.engine.context import CANDIDATE as CONTEXT_REFERENCE
from openartifact.engine.context import TRUNCATED_MARK, ContextError, NotRunYetError, RunView
from openartifact.engine.long_values import SPILLED
from openartifact.validation import names

_NAME = names.pattern(names.DATA_NAME)
PLACEHOLDER = re.compile(rf"\$\{{input\.({_NAME})\}}")
_INPUT_LIKE = re.compile(r"\$\{input\.[^}\r\n]{0,80}\}?")
_FOREIGN = re.compile(r"\$\{(?:(?:node|var|loop)\.|now[.}]|\(|secret:)[^}\r\n]{0,80}\}?")
_PROMPT_REFERENCE = re.compile(rf"\$\{{input\.({_NAME})\}}|\$\{{card\.[^}}\r\n]{{0,80}}\}}")
_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
MAPPING_MAX_LINES = 30
SECRET_IN_MAPPING = (
    "${secret:NAME} cannot be an input of an agent: the value would be sent to the provider"
)


class MappingError(ValueError):
    """The input mapping of a node is not ``name = value`` per line (the message says which line)."""


class RenderError(ValueError):
    """A prompt cannot be filled (the message names the placeholder)."""


def placeholders(text: str) -> list[str]:
    """The input names a prompt uses, in order of first use."""
    return list(dict.fromkeys(PLACEHOLDER.findall(text)))


def prompt_problems(
    text: str, declared: Sequence[str] | None, what: str, graph_inputs: Sequence[str] = ()
) -> list[str]:
    """Why ``text`` cannot be a prompt of an agent that declares ``declared`` (empty: it can).

    ``declared`` ``None`` checks the form only (a node's own prompt: its agent says which inputs exist). ``graph_inputs`` are the inputs
    the Trigger of the graph the node sits in declares: a prompt of the node may use them too, the agent's own inputs come first.
    """
    found: list[str] = []
    for match in _FOREIGN.finditer(text):
        shown = match[0][:60]
        found.append(
            f"{what}: {shown} is not allowed, a prompt takes ${{input.NAME}} and "
            "${card.NAME} (a field of the card the run belongs to); for anything else declare an input and map it in the node"
        )
    for match in _INPUT_LIKE.finditer(text):
        name = PLACEHOLDER.fullmatch(match[0])
        if name is None:
            found.append(
                f"{what}: {match[0][:60]} is not a valid placeholder: an input name is "
                f"{names.DATA_NAME.rule}"
            )
        elif declared is not None and name[1] not in declared and name[1] not in graph_inputs:
            has = (
                f"it declares: {', '.join(declared)}"
                if declared
                else "this agent declares no inputs: declare one on the agent, then map it in the node"
            )
            if graph_inputs:
                has += f"; the Trigger of this graph declares: {', '.join(graph_inputs)}"
            found.append(f"{what}: ${{input.{name[1]}}} is not a declared input ({has})")
    return list(dict.fromkeys(found))


def unused_inputs(
    mapping: Mapping[str, str],
    prompts: Sequence[str],
    declared: Sequence[str],
    artifact: Sequence[str] = (),
) -> list[str]:
    """A calm warning per input that is mapped to something (or comes from the artifact) but that no prompt uses: the
    agent does not receive it (a prompt decides what the model sees, ADR-064; nothing is added to the request on the
    side). A mapping line for an input of the artifact is stale, not "unused"."""
    text = "\n".join(prompts)
    warnings = [
        f"Input {name} is mapped but no prompt uses it: the agent does not receive it"
        for name, value in mapping.items()
        if name in declared
        and name not in artifact
        and value.strip()
        and f"${{input.{name}}}" not in text
    ]
    warnings += [
        f"Input {name} comes from the artifact but no prompt uses it: the agent does not receive it"
        for name in artifact
        if f"${{input.{name}}}" not in text
    ]
    return warnings


def parse_mapping(text: str) -> dict[str, str]:
    """``name = value`` per line as ``{name: value}`` (empty lines are skipped); :class:`MappingError`."""
    mapping: dict[str, str] = {}
    lines = [(n, line) for n, line in enumerate(text.splitlines(), start=1) if line.strip()]
    if len(lines) > MAPPING_MAX_LINES:
        raise MappingError(f"At most {MAPPING_MAX_LINES} inputs")
    for number, line in lines:
        name, equals, value = line.partition("=")
        name = name.strip()
        if name.startswith("input."):
            name = name[len("input.") :]
        if not equals or names.validate(names.DATA_NAME, name):
            raise MappingError(f"Line {number} is not 'name = value'")
        if name in mapping:
            raise MappingError(f"Input '{name}' is mapped twice")
        if "${secret" in value:
            raise MappingError(SECRET_IN_MAPPING)
        mapping[name] = value.strip()
    return mapping


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _type_problem(kind: str, value: str) -> str | None:
    if kind == "number" and not _NUMBER.fullmatch(value.strip()):
        return "is not a number"
    if kind == "boolean" and value.strip().lower() not in ("true", "false"):
        return "is neither true nor false"
    return None


def resolve_inputs(
    specs: Sequence[Mapping[str, Any]],
    mapping: Mapping[str, str],
    view: RunView | None,
    *,
    samples: Mapping[str, str] | None = None,
    artifact: Mapping[str, str] | None = None,
) -> list[InputState]:
    """How every declared input gets its value, and what is wrong with the mapping.

    ``view`` is the run the mapping reads. Without one (a preview) a mapping that reads the run is
    ``pending``; ``samples`` are example values that stand in for it. An input of the artifact (ADR-064) is fixed
    by the agent: its value is in ``artifact`` (by name, read by the caller) or, in a preview, an example of its
    part; a mapping line for it is ``stale`` and ignored. A mapped name that is not declared comes back as an extra
    state with an error, so nothing is ignored silently.
    """
    samples = samples or {}
    states: list[InputState] = []
    declared = {str(spec["name"]) for spec in specs}
    from_artifact = {str(s["name"]) for s in specs if s.get("source") == "artifact"}
    for spec in specs:
        name, kind = str(spec["name"]), str(spec.get("type") or "string")
        if spec.get("source") == "artifact":
            part = str(spec.get("part") or "title_body")
            state = InputState(
                name=name,
                type=part,
                required=False,
                state="unset",
                value="",
                origin="artifact",
                part=part,
            )
            if name in samples and view is None:
                state.state, state.value = "sample", samples[name]
            elif artifact is not None and name in artifact:
                state.state, state.value = "artifact", artifact[name]
            elif view is None:
                state.state, state.value = "sample", ARTIFACT_SAMPLES.get(part, "")
            else:
                state.state, state.value, state.error = "error", None, NO_ARTIFACT
            states.append(state)
            continue
        required = bool(spec.get("required"))
        state = InputState(name=name, type=kind, required=required, state="unset", value="")
        template = mapping.get(name)
        if name in samples and view is None:
            state.state, state.value, state.source = "sample", samples[name], template
        elif template is not None:
            state.source = template
            if "${secret" in template:
                state.state, state.value, state.error = "error", None, SECRET_IN_MAPPING
            elif view is None and CONTEXT_REFERENCE.search(template):
                state.state, state.value = "pending", None
            else:
                try:
                    state.value = (view or RunView()).render(template)
                    state.state = "mapped"
                except NotRunYetError as error:
                    # a node that has not run yet (a loop, first round): an optional input takes its default, or is empty; a required one fails
                    if required:
                        state.state, state.value, state.error = "error", None, str(error)
                    elif spec.get("default") is not None:
                        state.state, state.value = "default", _text(spec["default"])
                    else:
                        state.state, state.value = "unset", ""
                except ContextError as error:
                    state.state, state.value, state.error = "error", None, str(error)
        elif spec.get("default") is not None:
            state.state, state.value = "default", _text(spec["default"])
        elif required:
            state.state, state.value = "error", None
            state.error = f"required input '{name}' is not mapped"
        if state.value is not None and state.state in ("mapped", "sample"):
            problem = _type_problem(kind, state.value)
            if problem:
                state.error = f"input '{name}' {problem}"
                state.state = "error"
            elif required and state.value == "":
                state.error = f"required input '{name}' is empty"
                state.state = "error"
        states.append(state)
    for name, template in mapping.items():
        if name in from_artifact:
            states.append(
                InputState(name=name, type="string", required=False, state="stale", source=template)
            )
        elif name not in declared:
            states.append(
                InputState(
                    name=name,
                    type="string",
                    required=False,
                    state="error",
                    source=template,
                    error=f"input '{name}' is not declared by the agent",
                )
            )
    return states


def cut_input_warnings(states: Sequence[InputState]) -> list[str]:
    """One hint for every mapped input that arrived cut (its value holds the mark of a cut output, ADR-174) or as the marker of a text left in a
    file (``spilled_to_file``, ADR-142): the step shows it beside the unresolved references, with the name of the input and the number of
    characters it got (ADR-175). A whole input has none."""
    hints: list[str] = []
    for state in states:
        value = state.value
        if state.state != "mapped" or not isinstance(value, str):
            continue
        if f"\n{TRUNCATED_MARK}" in value or value == TRUNCATED_MARK:
            hints.append(
                f"input `{state.name}` arrived cut at {len(value):,} characters (it holds the mark {TRUNCATED_MARK})"
            )
        elif value.startswith("{") and len(value) < 400 and f'"{SPILLED}"' in value:
            try:
                marker = json.loads(value)
            except ValueError:
                continue
            if isinstance(marker, dict) and set(marker) == {SPILLED, "characters"}:
                hints.append(
                    f"input `{state.name}` arrived as the marker of a text left in the file {marker[SPILLED]} "
                    f"({marker['characters']:,} characters), not as the text"
                )
    return hints


def input_problems(states: Sequence[InputState]) -> list[str]:
    return [s.error for s in states if s.state == "error" and s.error]


def fill(
    text: str,
    states: Sequence[InputState],
    *,
    preview: bool = False,
    view: RunView | None = None,
) -> str:
    """``text`` with every ``${input.NAME}`` and ``${card.NAME}`` replaced by its value, in one pass.

    ``${card.NAME}`` is a field of the card the run belongs to and takes the value that card has at run time (the
    same for every agent: no input has to be declared for it). A placeholder without a state, or with a failed
    one, raises :class:`RenderError`: nothing is ever replaced by an empty text silently. A ``preview`` keeps such
    a placeholder as it is written instead (its problem is reported with the inputs), and so does a ``pending``
    input and a card reference when the preview has no card (``view`` is ``None``).
    """
    by_name = {s.name: s for s in states if s.state != "stale"}

    def put(match: re.Match[str]) -> str:
        if match[1] is None:  # ${card.NAME}
            if view is None:
                if preview:
                    return match[0]
                raise RenderError(f"{match[0]} needs a card: this run has none")
            try:
                return view.render(match[0])
            except ContextError as error:
                if preview:
                    return match[0]
                raise RenderError(str(error)) from error
        state = by_name.get(match[1])
        if state is None and view is not None and match[1] in view.context.inputs:
            # not an input of the agent but one of the graph the node runs in (its Trigger): it stays reachable, the agent's own inputs win (ADR-089 add.)
            try:
                return view.render(match[0])
            except ContextError as error:
                raise RenderError(str(error)) from error
        if state is None or state.value is None or state.state == "error":
            if preview or (state is not None and state.state == "pending"):
                return match[0]
            if state is None:
                raise RenderError(f"{match[0]} is not a declared input")
            raise RenderError(state.error or f"{match[0]} has no value")
        return state.value

    return _PROMPT_REFERENCE.sub(put, text)
