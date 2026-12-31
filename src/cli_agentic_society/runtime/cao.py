"""CAO runtime adapter (Requirements 1.6, 1.10, 5.1, 5.6, 5.9).

Only capabilities that ``docs/integration-audit.md`` marks verified are implemented,
over HTTP through an injected transport (no base URL, endpoint or schema is assumed
beyond the audited paths):

* launch   ``POST /sessions`` (params ``agent_profile``, ``provider``, ``session_name``,
           ``working_directory``, ``allowed_tools``, ``model``, ``idempotency_key``)
* wait     ``GET /sessions/{name}/terminals`` then ``GET /terminals/{id}/output?mode=last``
* cancel   ``POST /terminals/{id}/exit`` then ``DELETE /sessions/{name}``, polled until gone
* reconcile ``GET /sessions/{name}/terminals`` (404 means the session is gone)
* input    ``POST /terminals/{id}/input?message=...`` delivers the task prompt in ``launch``
           and mailbox messages in ``send`` (audit entry ``cao.terminal_input``, from static
           inspection of upstream main, not exercised against a live CAO)

Not implemented, with explicit refusals (:class:`CapabilityRefused`): ``prepare_skill``
(profile schema must be read from CAO at runtime), enforced token limits and structured results
(audit: partial).

CAO returns terminal text only. The result is accepted only from a CAS-imposed JSON
envelope between ``CAS_RESULT_BEGIN <attempt_id>`` and ``CAS_RESULT_END <attempt_id>``
markers. A final answer is never inferred from other terminal text. CAO exposes no
per-call token usage, so usage is recorded as unavailable with a reason.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError

from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.runtime import (
    AgentError,
    AgentHandle,
    AgentMessage,
    AgentRequest,
    AgentResult,
    Capabilities,
    ExternalState,
    ModelRecord,
    ResultStatus,
    RunRequirements,
    SkillHandle,
)
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.domain.usage import USAGE_FIELDS, Usage, UsageProvenance
from cli_agentic_society.runtime.audit import AuditBackend, IntegrationAudit
from cli_agentic_society.telemetry.redaction import Redactor

CAO_BACKEND = "cao"
CAO_PROVENANCE = "cao:terminal_envelope"
RESULT_BEGIN = "CAS_RESULT_BEGIN"
RESULT_END = "CAS_RESULT_END"
# CAO messaging tools cannot be constrained to a CAS graph (audit row 6).
FORBIDDEN_TOOLS = frozenset({"handoff", "assign", "assign_elastic", "send_message"})
USAGE_MISSING_REASON = "not_exposed_by_runtime"
# The terminal input ``message`` travels in the URL query string (upstream contract), so its
# size is bounded by HTTP request-line limits of the server and any proxy. This is a
# conservative CAS limit on the percent-encoded length of the ``message`` value, not a
# measured CAO limit. Oversize messages are refused with CaoError, never truncated.
MAX_INPUT_MESSAGE_ENCODED_CHARS = 8000
# Attempts for a terminal input answered 409 (provider still starting or busy).
DEFAULT_DELIVERY_ATTEMPTS = 5
# Polls for the first terminal of a freshly created session.
DEFAULT_TERMINAL_POLL_ATTEMPTS = 10
_RAW_TAIL_CHARS = 2000


def build_task_prompt(request: AgentRequest) -> str:
    """Prompt for one attempt: the public task plus exact result-envelope instructions.

    Only ``request.public_task`` (the PublicTaskView whitelist) is rendered. The envelope
    format is the one ``extract_envelope`` and ``CaoRuntime._result_from_envelope`` accept.
    """
    attempt = request.attempt_id
    task = json.dumps(request.public_task, sort_keys=True, ensure_ascii=False)
    return (
        "Solve the following task.\n"
        f"TASK: {task}\n"
        "When finished, print your final result exactly once, on one line, as: "
        f"the word {RESULT_BEGIN}, a space, the attempt id {attempt}, "
        "one JSON object, then "
        f"the word {RESULT_END}, a space, the attempt id {attempt}. "
        "Nothing may sit between the JSON object and either marker.\n"
        f'The JSON object has "attempt_id": "{attempt}", "status": "completed" or "failed", '
        '"output": an object holding your answer, and "artifact_refs": a list (may be empty). '
        'For "failed" add "error": {"code": "...", "message": "..."}.\n'
        "Never print the marker words anywhere else."
    )


class CapabilityRefused(Exception):
    """An operation needs a capability the audit has not verified."""

    def __init__(self, capability: str, message: str) -> None:
        super().__init__(f"{capability}: {message}")
        self.capability = capability


class CaoError(Exception):
    """CAO answered with an error status or an unusable response."""


class CaoProtocolError(CaoError):
    """CAO response does not have the shape this adapter is able to rely on."""


@dataclass(frozen=True)
class CaoResponse:
    status: int
    body: Any = None


class CaoTransport(Protocol):
    async def request(
        self, method: str, path: str, params: Mapping[str, Any] | None = None
    ) -> CaoResponse: ...


class UrllibCaoTransport:
    """Minimal stdlib transport. ``base_url`` and the token come from operator config."""

    def __init__(self, base_url: str, token: str | None = None, timeout_s: float = 30.0) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout_s

    def _do(self, method: str, path: str, params: Mapping[str, Any] | None) -> CaoResponse:
        query = urllib.parse.urlencode(
            [(k, v) for k, val in (params or {}).items() if val is not None
             for v in (val if isinstance(val, list | tuple) else [val])]
        )
        url = f"{self._base}{path}" + (f"?{query}" if query else "")
        req = urllib.request.Request(url, method=method)  # noqa: S310
        if self._token:
            req.add_header("Authorization", f"Bearer {self._token}")
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise CaoError(f"connection error: {exc}") from exc
        try:
            body: Any = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", "replace")
        return CaoResponse(status, body)

    async def request(
        self, method: str, path: str, params: Mapping[str, Any] | None = None
    ) -> CaoResponse:
        return await asyncio.to_thread(self._do, method, path, params)


def _is_no_response_yet(body: Any) -> bool:
    """True for CAO's 500 body meaning the terminal has no agent response to extract yet."""
    detail = body.get("detail") if isinstance(body, dict) else body
    if not isinstance(detail, str):
        return False
    return re.search(r"\bno\b.*\bresponse found\b", detail, re.I) is not None


def _unavailable_usage() -> Usage:
    return Usage(
        usage_provenance=UsageProvenance.UNAVAILABLE,
        missing_reasons=dict.fromkeys(USAGE_FIELDS, USAGE_MISSING_REASON),
    )


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_WRAP_RE = re.compile(r"[ \t]*\n[ \t]*")


def _marker_pattern(marker: str, attempt_id: str) -> re.Pattern[str]:
    """Marker regex tolerant of terminal hard-wrapping.

    CAO returns text rendered from a terminal pane, so a long envelope line can be wrapped
    anywhere, including inside a marker or the attempt id (whitespace and newlines inserted).
    Whitespace is therefore allowed between any two characters of ``<marker> <attempt_id>``.
    """
    chars = [c for c in f"{marker} {attempt_id}" if not c.isspace()]
    return re.compile(r"\s*".join(re.escape(c) for c in chars))


def _load_body(body: str) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        # A wrap may also have split the JSON inside a string value: drop wrap breaks.
        return json.loads(_WRAP_RE.sub("", body))


def extract_envelope(text: str, attempt_id: str) -> tuple[dict[str, Any] | None, bool]:
    """Return the last valid envelope for ``attempt_id`` and whether a malformed one was seen.

    Terminal artifacts (ANSI sequences, carriage returns) are removed and hard-wrapping of
    the envelope line by the terminal is tolerated.
    """
    text = _ANSI_RE.sub("", text).replace("\r", "")
    begin_re = _marker_pattern(RESULT_BEGIN, attempt_id)
    end_re = _marker_pattern(RESULT_END, attempt_id)
    found: dict[str, Any] | None = None
    malformed = False
    pos = 0
    while (b := begin_re.search(text, pos)) is not None:
        e = end_re.search(text, b.end())
        if e is None:
            break
        pos = e.end()
        try:
            data = _load_body(text[b.end():e.start()])
        except ValueError:
            malformed = True
            continue
        if (
            isinstance(data, dict)
            and data.get("attempt_id") == attempt_id
            and data.get("status") in ("completed", "failed")
        ):
            found = data
        else:
            malformed = True
    return found, malformed


@dataclass
class _Session:
    request: AgentRequest
    name: str
    terminal_ids: list[str]
    events: list[CASEvent]
    result: AgentResult | None = None
    status: str = "running"


class CaoRuntime:
    """RuntimeAdapter over CAO, restricted to audit-verified behavior."""

    def __init__(
        self,
        transport: CaoTransport,
        audit: IntegrationAudit,
        *,
        provider: str,
        profiles: Mapping[str, str],
        working_directory: str | None = None,
        models: Mapping[str, str] | None = None,
        redactor: Redactor | None = None,
        poll_interval_s: float = 1.0,
        cancel_poll_attempts: int = 10,
        delivery_attempts: int = DEFAULT_DELIVERY_ATTEMPTS,
        terminal_poll_attempts: int = DEFAULT_TERMINAL_POLL_ATTEMPTS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._t = transport
        self._audit = audit
        self._provider = provider
        self._profiles = dict(profiles)  # skill_name -> pre-registered CAO profile
        self._cwd = working_directory
        # model_ref (architecture catalog key) -> backend model name from the config.
        self._models = dict(models or {})
        self._redactor = redactor or Redactor()
        self._poll = poll_interval_s
        self._cancel_attempts = cancel_poll_attempts
        self._delivery_attempts = max(1, delivery_attempts)
        self._terminal_attempts = max(1, terminal_poll_attempts)
        self._sleep = sleep
        self._clock = clock
        self._now = now
        self._sessions: dict[str, _Session] = {}
        self._by_key: dict[str, str] = {}

    # -- helpers -----------------------------------------------------------
    def _require(self, key: str, capability: str) -> None:
        if not self._audit.verified(key):
            raise CapabilityRefused(capability, f"audit entry {key!r} is not verified")

    def _model_name(self, request: AgentRequest) -> str:
        """Backend model name for ``model_ref`` (e.g. ``baseline-model`` -> ``auto``)."""
        return self._models.get(request.model_ref, request.model_ref)

    def _session(self, handle: AgentHandle) -> _Session:
        try:
            return self._sessions[handle.external_session_id]
        except KeyError:
            raise KeyError(f"unknown CAO session {handle.external_session_id!r}") from None

    def _emit(self, s: _Session, name: str, payload: dict[str, Any] | None = None) -> None:
        r = s.request
        s.events.append(
            CASEvent(
                event_id=f"{s.name}:{len(s.events)}",
                event_type=name,
                timestamp=self._now(),
                experiment_id=r.experiment_id,
                run_id=r.run_id,
                agent_id=r.agent_id,
                node_id=r.node_id,
                external_session_id=s.name,
                attempt_id=r.attempt_id,
                source=CAO_BACKEND,
                payload=self._redactor.redact(payload or {}),
            )
        )

    async def _terminals(self, name: str) -> list[str] | None:
        """Terminal ids of a session, or None when CAO reports the session gone (404)."""
        quoted = urllib.parse.quote(name, safe="")
        resp = await self._t.request("GET", f"/sessions/{quoted}/terminals")
        if resp.status == 404:
            return None
        if not 200 <= resp.status < 300:
            raise CaoError(f"GET /sessions/{{name}}/terminals returned {resp.status}")
        body = resp.body
        if isinstance(body, list) and all(
            isinstance(t, dict) and isinstance(t.get("id"), str) for t in body
        ):
            return [t["id"] for t in body]
        raise CaoProtocolError("unexpected terminals response shape; refusing to guess")

    async def _deliver(self, terminal_id: str, text: str) -> None:
        """Paste ``text`` into a terminal: ``POST /terminals/{id}/input?message=...``.

        The caller redacts ``text``. A message whose encoded form exceeds
        ``MAX_INPUT_MESSAGE_ENCODED_CHARS`` is refused, never truncated. A 409 (input blocked,
        e.g. provider still starting) is retried with ``self._poll`` pauses, then fails.
        """
        self._require("cao.terminal_input", "terminal_input")
        encoded = len(urllib.parse.quote_plus(text))
        if encoded > MAX_INPUT_MESSAGE_ENCODED_CHARS:
            raise CaoError(
                f"terminal input message is {encoded} characters once URL-encoded, above the "
                f"limit of {MAX_INPUT_MESSAGE_ENCODED_CHARS}; refusing to truncate"
            )
        path = f"/terminals/{urllib.parse.quote(terminal_id, safe='')}/input"
        for attempt in range(self._delivery_attempts):
            resp = await self._t.request("POST", path, {"message": text})
            if resp.status == 409:
                if attempt + 1 < self._delivery_attempts:
                    await self._sleep(self._poll)
                continue
            if not 200 <= resp.status < 300:
                raise CaoError(f"POST /terminals/{{id}}/input returned {resp.status}")
            body = resp.body
            if isinstance(body, dict) and body.get("success") is True:
                return
            raise CaoProtocolError(
                "terminal input response lacks success=true; refusing to guess"
            )
        raise CaoError(
            f"terminal input still blocked (409) after {self._delivery_attempts} attempts"
        )

    async def _output(self, terminal_id: str) -> str:
        quoted = urllib.parse.quote(terminal_id, safe="")
        resp = await self._t.request("GET", f"/terminals/{quoted}/output", {"mode": "last"})
        if resp.status == 500 and _is_no_response_yet(resp.body):
            # CAO answers 500 "No <provider> response found" while the agent has not produced
            # a reply yet (observed with kiro_cli right after the task is delivered). It is
            # transient, so report empty output and let ``wait`` keep polling until its deadline.
            return ""
        if not 200 <= resp.status < 300:
            raise CaoError(f"GET /terminals/{{id}}/output returned {resp.status}")
        body = resp.body
        if isinstance(body, str):
            return body
        if isinstance(body, dict) and isinstance(body.get("output"), str):
            return str(body["output"])
        raise CaoProtocolError("unexpected output response shape; refusing to guess")

    def _finish(self, s: _Session, result: AgentResult) -> AgentResult:
        s.result = result
        s.status = result.status.value
        self._emit(s, f"agent.{result.status.value}")
        return result

    def _result_from_envelope(self, s: _Session, env: dict[str, Any]) -> AgentResult:
        err = env.get("error")
        output = env.get("output")
        refs = env.get("artifact_refs", [])
        try:
            return AgentResult(
                status=ResultStatus(env["status"]),
                output=output if isinstance(output, dict) else None,
                artifact_refs=[str(r) for r in refs] if isinstance(refs, list) else [],
                external_session_id=s.name,
                usage=_unavailable_usage(),
                provenance=CAO_PROVENANCE,
                error=AgentError(
                    code=str(err.get("code", "agent_error")),
                    message=self._redactor.redact_text(str(err.get("message", ""))),
                    retryable=bool(err.get("retryable", False)),
                ) if isinstance(err, dict) else None,
            )
        except (ValidationError, ValueError):
            return self._failed(s, "invalid_envelope", "envelope fields are invalid")

    def _failed(self, s: _Session, code: str, message: str) -> AgentResult:
        return AgentResult(
            status=ResultStatus.FAILED,
            external_session_id=s.name,
            usage=_unavailable_usage(),
            provenance=CAO_PROVENANCE,
            error=AgentError(code=code, message=self._redactor.redact_text(message)),
        )

    # -- RuntimeAdapter ----------------------------------------------------
    async def preflight(self, requirements: RunRequirements) -> Capabilities:
        grants = self._audit.verified_grants(AuditBackend.CAO)
        caps = Capabilities(backend=CAO_BACKEND, **{g: True for g in grants})
        missing = caps.missing(requirements.required_capabilities)
        if missing and requirements.strict:
            raise CapabilityRefused(
                ",".join(missing), "required capabilities are not verified for CAO"
            )
        return caps

    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle:
        profile = self._profiles.get(skill.name)
        if profile is None:
            raise CapabilityRefused(
                "prepare_skill",
                "installing profiles needs the schema read from CAO at runtime "
                "(GET /agents/profiles/schema); register a pre-installed profile instead",
            )
        return SkillHandle(
            skill_name=skill.name,
            skill_version=skill.version,
            skill_hash=skill.content_hash,
            profile_name=profile,
        )

    async def launch(self, request: AgentRequest) -> AgentHandle:
        self._require("cao.launch", "launch")
        existing = self._by_key.get(request.idempotency_key)
        if existing is not None:
            return AgentHandle(external_session_id=existing, cas_agent_id=request.agent_id)
        profile = self._profiles.get(request.skill_name)
        if profile is None:
            raise CapabilityRefused(
                "launch", f"no registered CAO profile for skill {request.skill_name!r}"
            )
        banned = sorted(FORBIDDEN_TOOLS & set(request.tool_policy.allowed_tools))
        if banned:
            raise CapabilityRefused(
                "controlled_messaging",
                f"CAO messaging tools cannot be constrained to the CAS graph: {banned}",
            )
        # Fail fast, before any session exists, when the task cannot be delivered.
        self._require("cao.terminal_input", "terminal_input")
        digest = hashlib.sha256(
            "\x1f".join((request.run_id, request.agent_id, request.idempotency_key)).encode()
        ).hexdigest()
        name = "cas-" + digest[:16]
        params: dict[str, Any] = {
            "agent_profile": profile,
            "provider": self._provider,
            "session_name": name,
            "allowed_tools": list(request.tool_policy.allowed_tools),
            "model": self._model_name(request),
            "idempotency_key": request.idempotency_key,
        }
        if self._cwd:
            params["working_directory"] = self._cwd
        resp = await self._t.request("POST", "/sessions", params)
        if not 200 <= resp.status < 300:
            raise CaoError(f"POST /sessions returned {resp.status}")
        # CAO may rename the session (e.g. prefix "cao-"); address it by the name it reports.
        body = resp.body
        reported = body.get("session_name") if isinstance(body, dict) else None
        if isinstance(body, dict) and isinstance(reported, str) and reported:
            name = body["session_name"]
        s = _Session(request=request, name=name, terminal_ids=[], events=[])
        self._sessions[name] = s
        self._by_key[request.idempotency_key] = name
        self._emit(
            s,
            "agent.launched",
            {"provider": self._provider, "model": self._model_name(request)},
        )
        handle = AgentHandle(external_session_id=name, cas_agent_id=request.agent_id)
        try:
            terminal_id = await self._first_terminal(s)
            prompt = self._redactor.redact_text(build_task_prompt(request))
            await self._deliver(terminal_id, prompt)
        except BaseException:
            # Do not leak a session that never received its task; a retry may relaunch.
            try:
                await self.cancel(handle, "task delivery failed")
            except Exception:  # noqa: BLE001 - best effort, the original error is re-raised
                pass
            self._sessions.pop(name, None)
            self._by_key.pop(request.idempotency_key, None)
            raise
        self._emit(
            s,
            "agent.task_sent",
            {
                "prompt_chars": len(prompt),
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            },
        )
        return handle

    async def _first_terminal(self, s: _Session) -> str:
        """First terminal of a new session, polling a bounded number of times."""
        for attempt in range(self._terminal_attempts):
            ids = await self._terminals(s.name)
            if ids:
                s.terminal_ids = ids
                return ids[0]
            if attempt + 1 < self._terminal_attempts:
                await self._sleep(self._poll)
        raise CaoError(
            f"session {s.name} has no terminal after {self._terminal_attempts} attempts"
        )

    async def send(self, handle: AgentHandle, message: AgentMessage) -> None:
        """Paste the redacted message payload into the session's first terminal.

        Only ``message.payload`` is delivered (no sender, edge or hash fields). The CAS engine
        enforces the topology; CAO messaging tools stay forbidden.
        """
        s = self._session(handle)
        if s.terminal_ids:
            terminal_id = s.terminal_ids[0]
        else:
            ids = await self._terminals(s.name)
            if not ids:
                raise CaoError(f"session {s.name} has no terminal to receive the message")
            s.terminal_ids = ids
            terminal_id = ids[0]
        text = self._redactor.redact_text(
            json.dumps(message.payload, sort_keys=True, ensure_ascii=False, default=str)
        )
        await self._deliver(terminal_id, text)
        self._emit(
            s,
            "agent.message_sent",
            {"chars": len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()},
        )

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
        s = self._session(handle)
        if s.result is not None:
            return s.result
        attempt = s.request.attempt_id
        deadline = self._clock() + timeout_ms / 1000
        malformed_seen = False
        tail = ""
        while True:
            ids = await self._terminals(s.name)
            if ids is None:
                return self._finish(
                    s, self._failed(s, "session_gone", "CAO session disappeared before a result")
                )
            s.terminal_ids = ids
            for tid in ids:
                text = await self._output(tid)
                tail = text[-_RAW_TAIL_CHARS:]
                env, bad = extract_envelope(text, attempt)
                malformed_seen = malformed_seen or bad
                if env is not None:
                    return self._finish(s, self._result_from_envelope(s, env))
            if self._clock() >= deadline:
                break
            await self._sleep(self._poll)
        if malformed_seen:
            return self._finish(
                s, self._failed(s, "malformed_envelope", f"unparseable result envelope: {tail}")
            )
        err = AgentError(code="timeout", message=f"no result envelope within {timeout_ms} ms")
        return self._finish(
            s,
            AgentResult(
                status=ResultStatus.TIMED_OUT,
                external_session_id=s.name,
                usage=_unavailable_usage(),
                provenance=CAO_PROVENANCE,
                error=err,
            ),
        )

    async def cancel(self, handle: AgentHandle, reason: str) -> None:
        self._require("cao.cancel", "cancel")
        s = self._session(handle)
        if s.result is not None and s.result.status is not ResultStatus.CANCELLED:
            return
        quoted = urllib.parse.quote(s.name, safe="")
        ids = await self._terminals(s.name)
        for tid in ids or []:
            await self._t.request("POST", f"/terminals/{urllib.parse.quote(tid, safe='')}/exit")
        resp = await self._t.request("DELETE", f"/sessions/{quoted}")
        if resp.status != 404 and not 200 <= resp.status < 300:
            raise CaoError(f"DELETE /sessions/{{name}} returned {resp.status}")
        for _ in range(self._cancel_attempts):
            # CAO answers a deleted session with 404 or with an empty terminal list.
            if not await self._terminals(s.name):
                break
            await self._sleep(self._poll)
        else:
            raise CaoError(f"session {s.name} still present after DELETE")
        s.status = "cancelled"
        s.result = AgentResult(
            status=ResultStatus.CANCELLED,
            external_session_id=s.name,
            usage=_unavailable_usage(),
            provenance=CAO_PROVENANCE,
            error=AgentError(code="cancelled", message=self._redactor.redact_text(reason)),
        )
        self._emit(s, "agent.cancelled", {"reason": reason})

    async def reconcile(self, handle: AgentHandle) -> ExternalState:
        ids = await self._terminals(handle.external_session_id)
        s = self._sessions.get(handle.external_session_id)
        if ids is None:
            return ExternalState(
                external_session_id=None if s is None else s.name,
                exists=False,
                status="cancelled" if s and s.status == "cancelled" else "unknown",
                result=s.result if s else None,
            )
        # CAO exposes no audited session status field: a live session is "running".
        return ExternalState(
            external_session_id=handle.external_session_id,
            exists=True,
            status="running",
            result=s.result if s else None,
        )

    def events(self, handle: AgentHandle) -> AsyncIterator[CASEvent]:
        s = self._session(handle)

        async def gen() -> AsyncIterator[CASEvent]:
            for e in list(s.events):
                yield e

        return gen()

    def model_record(self, request: AgentRequest) -> ModelRecord:
        return ModelRecord.create(
            CAO_BACKEND,
            self._model_name(request),
            {
                "provider": self._provider,
                "model_honored": "unverified",
                "sampling_parameters": "not_controlled",
            },
            seed_guaranteed=False,
        )
