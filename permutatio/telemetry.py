"""Optional OpenTelemetry tracing for the simulator.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Tracing is off unless :func:`enable` is called. It is a read-only side effect:
the wrappers record spans and metrics after the engine has already decided, and
they never write the event store. A telemetry failure cannot change a payment,
a release, a gate or a reconciliation.

Span start and end times are the simulated clock (the ``now`` the engine was
given, or the message lab's clock), not the wall clock. Wall-clock duration is
the attribute ``permutatio.wall_ns`` and is never an input to a decision.

When the OpenTelemetry packages are not installed, :func:`enable` does nothing
and returns ``False``. Importing this module does not import those packages.

The engine modules are not edited. :func:`enable` wraps the functions it
observes, and :func:`reset` puts the originals back.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from datetime import time as dt_time
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from permutatio import SIMULATOR_MARKER

Attr = str | bool | int | float
_NOW: ContextVar[datetime | None] = ContextVar("permutatio_sim_now", default=None)

# The message lab's opening instant. Kept equal to MessageLab.START by a test,
# so a span that has not been given a clock still lands on the simulated day
# rather than on the wall clock.
_FALLBACK_NOW = datetime(2027, 3, 3, 14, 0, tzinfo=UTC)


@dataclass(frozen=True)
class SpanView:
    """One finished span, copied out of the exporter so tests can read it."""

    name: str
    trace_id: str
    span_id: str
    parent_id: str | None
    start_ns: int
    end_ns: int
    status: str
    attributes: tuple[tuple[str, Attr], ...]
    events: tuple[tuple[str, tuple[tuple[str, Attr], ...]], ...]

    def get(self, key: str) -> Attr | None:
        for name, value in self.attributes:
            if name == key:
                return value
        return None


@dataclass(frozen=True)
class Observation:
    """One metric observation kept beside the SDK, so a script can print the value."""

    name: str
    value: float
    attributes: tuple[tuple[str, str], ...] = ()


@dataclass
class _Root:
    span: Any
    trace_id: int
    triggered_at: datetime
    wall_start_ns: int
    uetr: str | None = None
    order_id: str | None = None
    ended: bool = False
    spendable_recorded: bool = False


@dataclass
class _State:
    enabled: bool = False
    missing_sdk: bool = False
    otlp: str = "not requested"
    provider: Any = None
    meter_provider: Any = None
    exporter: Any = None
    reader: Any = None
    tracer: Any = None
    instruments: dict[str, Any] = field(default_factory=dict)
    roots_by_uetr: dict[str, _Root] = field(default_factory=dict)
    roots_by_order: dict[str, _Root] = field(default_factory=dict)
    open_roots: list[_Root] = field(default_factory=list)
    patches: list[tuple[Any, str, Any]] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    holds: set[str] = field(default_factory=set)
    headroom_cents: int | None = None


_STATE = _State()


class _Handle:
    """The bit of a span a wrapper is allowed to touch. A no-op when tracing failed to start."""

    def __init__(self, span: Any) -> None:
        self._span = span

    def set_attribute(self, key: str, value: Attr) -> None:
        if self._span is None:
            return
        self._span.set_attribute(key, value)

    def add_event(self, name: str, attributes: Mapping[str, Attr] | None = None) -> None:
        if self._span is None:
            return
        self._span.add_event(name, dict(attributes or {}))


_NOOP = _Handle(None)


def active() -> bool:
    """True only after :func:`enable` has installed the SDK and the wrappers."""
    return _STATE.enabled and _STATE.tracer is not None


def missing_sdk() -> bool:
    """True when :func:`enable` was asked and the packages were not installed."""
    return _STATE.missing_sdk


def otlp_status() -> str:
    return _STATE.otlp


def holds() -> frozenset[str]:
    """Order ids (and correspondent message ids) whose latest traced answer was HOLD."""
    return frozenset(_STATE.holds)


def headroom_cents() -> int | None:
    """Latest intraday headroom before the 15:00 redemption, in cents. Negative is a shortfall."""
    return _STATE.headroom_cents


def observations() -> tuple[Observation, ...]:
    return tuple(_STATE.observations)


def to_ns(moment: datetime) -> int:
    """Simulated time as nanoseconds since the Unix epoch, for span timestamps."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return int(aware.timestamp() * 1_000_000_000)


def set_now(moment: datetime) -> None:
    """Set the simulated clock the next span will use. Does not touch the lab clock."""
    _NOW.set(moment)


def current_now() -> datetime:
    moment = _NOW.get()
    return moment if moment is not None else _FALLBACK_NOW


def _load() -> bool:
    """Import the SDK. Patched by tests to prove the missing-package path."""
    try:
        import opentelemetry.sdk.metrics  # noqa: F401
        import opentelemetry.sdk.trace  # noqa: F401
    except ImportError:
        return False
    return True


def _quiet(fn: Callable[[], Any]) -> None:
    try:
        fn()
    except Exception:
        return


def enable(*, console: bool = False) -> bool:
    """Start tracing. Returns False when the SDK is missing or setup fails.

    Safe to call more than once. Does nothing to payments until it returns True.
    """
    if _STATE.enabled and _STATE.tracer is not None:
        return True
    if not _load():
        _STATE.missing_sdk = True
        _STATE.enabled = False
        return False
    try:
        _build(console=console)
        _install()
    except Exception:
        reset()
        return False
    _STATE.enabled = True
    _STATE.missing_sdk = False
    return True


def reset() -> None:
    """Remove the wrappers and drop spans. The engine functions are the originals again."""
    _unpatch()
    provider, meter = _STATE.provider, _STATE.meter_provider
    _STATE.enabled = False
    _STATE.missing_sdk = False
    _STATE.otlp = "not requested"
    _STATE.provider = None
    _STATE.meter_provider = None
    _STATE.exporter = None
    _STATE.reader = None
    _STATE.tracer = None
    _STATE.instruments.clear()
    _STATE.roots_by_uetr.clear()
    _STATE.roots_by_order.clear()
    _STATE.open_roots.clear()
    _STATE.observations.clear()
    _STATE.holds.clear()
    _STATE.headroom_cents = None
    _NOW.set(None)
    _quiet(lambda: provider.shutdown() if provider is not None else None)
    _quiet(lambda: meter.shutdown() if meter is not None else None)


def finish(now: datetime | None = None) -> None:
    """End payment traces that are still open, at the simulated time given."""
    if now is not None:
        set_now(now)
    end_ns = to_ns(current_now())
    for root in _STATE.open_roots:
        _end_root(root, end_ns)


def finished_spans() -> tuple[SpanView, ...]:
    if _STATE.exporter is None:
        return ()
    try:
        raw = _STATE.exporter.get_finished_spans()
    except Exception:
        return ()
    return tuple(_view(span) for span in raw)


def metric_names() -> tuple[str, ...]:
    """Instrument names the SDK has actually collected. Empty when tracing is off."""
    if _STATE.reader is None:
        return ()
    try:
        data = _STATE.reader.get_metrics_data()
    except Exception:
        return ()
    if data is None:
        return ()
    names: list[str] = []
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            names.extend(metric.name for metric in scope_metrics.metrics)
    return tuple(names)


def format_tree(spans: tuple[SpanView, ...] | None = None) -> str:
    """A text tree of finished spans. Carries the simulator marker."""
    chosen = finished_spans() if spans is None else spans
    by_parent: dict[str | None, list[SpanView]] = {}
    ids = {span.span_id for span in chosen}
    for span in chosen:
        parent = span.parent_id if span.parent_id in ids else None
        by_parent.setdefault(parent, []).append(span)
    lines = [SIMULATOR_MARKER, "trace tree (simulated clock, not wall clock)"]

    def walk(parent: str | None, indent: int) -> None:
        for span in by_parent.get(parent, []):
            lines.append(f"{'  ' * indent}{span.name}{_brief(span)}")
            for name, attrs in span.events:
                detail = " ".join(f"{key}={value}" for key, value in attrs)
                suffix = f" {detail}" if detail else ""
                lines.append(f"{'  ' * (indent + 1)}event {name}{suffix}")
            walk(span.span_id, indent + 1)

    walk(None, 0)
    if len(lines) == 2:
        lines.append("(no spans)")
    return "\n".join(lines)


# ---- SDK setup -----------------------------------------------------------------------------------


def _build(*, console: bool) -> None:
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    resource = Resource.create({"service.name": "permutatio", "service.namespace": "simulator"})
    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=resource, shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    if console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    _STATE.otlp = _attach_otlp(provider)
    screening_buckets = (1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1, 1.0, 10.0)
    trigger_buckets = (0.0, 1.0, 60.0, 300.0, 900.0, 1800.0, 3600.0, 7200.0, 14400.0, 86400.0)
    reader = InMemoryMetricReader()
    meter_provider = MeterProvider(
        metric_readers=(reader,),
        resource=resource,
        shutdown_on_exit=False,
        views=(
            View(
                instrument_name="permutatio.screening.latency",
                aggregation=ExplicitBucketHistogramAggregation(screening_buckets),
            ),
            View(
                instrument_name="permutatio.screening.reread_latency",
                aggregation=ExplicitBucketHistogramAggregation(screening_buckets),
            ),
            View(
                instrument_name="permutatio.trigger_to_spendable",
                aggregation=ExplicitBucketHistogramAggregation(trigger_buckets),
            ),
        ),
    )
    meter = meter_provider.get_meter("permutatio", "0.1.0")
    _STATE.provider = provider
    _STATE.meter_provider = meter_provider
    _STATE.exporter = exporter
    _STATE.reader = reader
    _STATE.tracer = provider.get_tracer("permutatio.telemetry", "0.1.0")
    _STATE.instruments = {
        "permutatio.screening.latency": meter.create_histogram(
            "permutatio.screening.latency",
            unit="s",
            description="Wall-clock seconds of one watchlist match. Not an input to any decision.",
        ),
        "permutatio.screening.reread_latency": meter.create_histogram(
            "permutatio.screening.reread_latency",
            unit="s",
            description="Wall-clock seconds of the release engine re-reading screening evidence.",
        ),
        "permutatio.trigger_to_spendable": meter.create_histogram(
            "permutatio.trigger_to_spendable",
            unit="s",
            description="Simulated seconds from instruction to beneficiary credited.",
        ),
        "permutatio.holds.outstanding": meter.create_gauge(
            "permutatio.holds.outstanding",
            unit="{hold}",
            description="Traced orders whose latest answer was HOLD.",
        ),
        "permutatio.intraday.headroom_before_cutoff": meter.create_gauge(
            "permutatio.intraday.headroom_before_cutoff",
            unit="cents",
            description="Minimum low path before the 15:00 redemption credit, in cents.",
        ),
    }


def _attach_otlp(provider: Any) -> str:
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.environ.get(
        "OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    if not endpoint:
        return "in memory only; set OTEL_EXPORTER_OTLP_ENDPOINT to export"
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        return "endpoint set, but the OTLP HTTP exporter is not installed"
    try:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    except Exception:
        return "OTLP exporter failed to start; spans stay in memory"
    return "OTLP HTTP exporter attached from the environment"


def _record_hist(name: str, value: float, attributes: Mapping[str, str]) -> None:
    stored = value if value >= 0 else 0.0
    _STATE.observations.append(Observation(name, stored, tuple(sorted(attributes.items()))))
    instrument = _STATE.instruments.get(name)
    if instrument is None:
        return
    try:
        instrument.record(stored, dict(attributes))
    except Exception:
        return


def _record_gauge(name: str, value: int, attributes: Mapping[str, str]) -> None:
    _STATE.observations.append(Observation(name, float(value), tuple(sorted(attributes.items()))))
    instrument = _STATE.instruments.get(name)
    if instrument is None:
        return
    try:
        instrument.set(value, dict(attributes))
    except Exception:
        return


def _record_holds() -> None:
    _record_gauge("permutatio.holds.outstanding", len(_STATE.holds), {})


def _note_hold(key: str, holding: bool) -> None:
    if holding:
        _STATE.holds.add(key)
    else:
        _STATE.holds.discard(key)
    _record_holds()


# ---- spans ---------------------------------------------------------------------------------------


class _Span:
    """One child span. A failed setup yields a no-op, and the wrapped call still runs once."""

    def __init__(
        self,
        name: str,
        *,
        uetr: str | None = None,
        order_id: str | None = None,
        attributes: Mapping[str, Attr] | None = None,
    ) -> None:
        self.name = name
        self.uetr = uetr
        self.order_id = order_id
        self.attributes = dict(attributes or {})
        self.handle = _NOOP
        self._started: Any = None
        self._tokens: list[Any] = []
        self._wall0 = 0
        self._walled = False
        self._closed = False

    def __enter__(self) -> _Handle:
        if not active():
            return _NOOP
        try:
            self._open()
        except Exception:
            self._detach()
            self._started = None
            self.handle = _NOOP
            return _NOOP
        return self.handle

    def mark_body_done(self) -> None:
        if self._started is None or self._walled:
            return
        try:
            self._started.set_attribute("permutatio.wall_ns", time.perf_counter_ns() - self._wall0)
            self._walled = True
        except Exception:
            return

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: Any,
    ) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._started is not None and exc_type is not None:
                self._mark_error()
            if not self._walled:
                self.mark_body_done()
            if self._started is not None:
                self._started.end(end_time=to_ns(current_now()))
        except Exception:
            pass
        self._detach()

    def _open(self) -> None:
        from opentelemetry import context as otel_context
        from opentelemetry import trace as trace_api

        root = _lookup(self.uetr, self.order_id)
        if root is not None:
            current = trace_api.get_current_span().get_span_context()
            # Order ids repeat across labs (each lab starts its counter at the same place).
            # A lookup must not pull a span out of the trace it is already inside.
            same_trace = current.is_valid and current.trace_id == root.trace_id
            if not current.is_valid:
                self._tokens.append(otel_context.attach(trace_api.set_span_in_context(root.span)))
            if (
                root.uetr
                and "permutatio.uetr" not in self.attributes
                and (not current.is_valid or same_trace)
            ):
                self.attributes["permutatio.uetr"] = root.uetr
        started = _STATE.tracer.start_span(
            self.name, start_time=to_ns(current_now()), attributes=self.attributes
        )
        self._tokens.append(otel_context.attach(trace_api.set_span_in_context(started)))
        self._started = started
        self.handle = _Handle(started)
        self._wall0 = time.perf_counter_ns()

    def _mark_error(self) -> None:
        from opentelemetry.trace import Status, StatusCode

        self._started.set_status(Status(StatusCode.ERROR))

    def _detach(self) -> None:
        from opentelemetry import context as otel_context

        while self._tokens:
            token = self._tokens.pop()
            try:
                otel_context.detach(token)
            except Exception:
                continue


def _exc() -> tuple[type[BaseException] | None, BaseException | None, Any]:
    import sys

    info = sys.exc_info()
    return info[0], info[1], info[2]


# The control flow above is too easy to get wrong (a second return, a double end).
# Replace it with a straight-line version. The function below is the one wrappers call.
def _once(
    original: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    name: str,
    *,
    uetr: str | None = None,
    order_id: str | None = None,
    attributes: Mapping[str, Attr] | None = None,
    after: Callable[[_Handle, Any], None] | None = None,
    metric: str | None = None,
    metric_attrs: Callable[[Any], dict[str, str]] | None = None,
) -> Any:
    """Call ``original`` exactly once inside a span."""
    if not active():
        return original(*args, **kwargs)
    span = _Span(name, uetr=uetr, order_id=order_id, attributes=attributes)
    handle = span.__enter__()
    try:
        started = time.perf_counter_ns()
        result = original(*args, **kwargs)
    except Exception:
        span.__exit__(*_exc())
        raise
    elapsed = (time.perf_counter_ns() - started) / 1_000_000_000
    if metric is not None:
        labels: dict[str, str] = {}
        try:
            if metric_attrs is not None:
                labels = metric_attrs(result)
        except Exception:
            labels = {}
        _record_hist(metric, elapsed, labels)
    span.mark_body_done()
    if after is not None:
        _quiet(lambda: after(handle, result))
    span.__exit__(None, None, None)
    return result


@contextmanager
def _isolated_trace() -> Iterator[None]:
    """A blank context, so a correspondent, recon or intraday span is not a child of a payment."""
    if not active():
        yield
        return
    token: Any = None
    try:
        from opentelemetry import context as otel_context
        from opentelemetry.context import Context

        token = otel_context.attach(Context())
    except Exception:
        token = None
    try:
        yield
    finally:
        if token is not None:
            _quiet(_detach(token))


def _detach(token: Any) -> Callable[[], None]:
    def run() -> None:
        from opentelemetry import context as otel_context

        otel_context.detach(token)

    return run


def _lookup(uetr: str | None, order_id: str | None) -> _Root | None:
    if uetr is not None and uetr in _STATE.roots_by_uetr:
        return _STATE.roots_by_uetr[uetr]
    if order_id is not None and order_id in _STATE.roots_by_order:
        return _STATE.roots_by_order[order_id]
    return None


def _start_root(name: str) -> _Root | None:
    if not active():
        return None
    try:
        from opentelemetry import context as otel_context
        from opentelemetry.context import Context

        blank = otel_context.attach(Context())
        try:
            span = _STATE.tracer.start_span(name, start_time=to_ns(current_now()))
        finally:
            otel_context.detach(blank)
        context = span.get_span_context()
        root = _Root(
            span=span,
            trace_id=context.trace_id,
            triggered_at=current_now(),
            wall_start_ns=time.perf_counter_ns(),
        )
    except Exception:
        return None
    _STATE.open_roots.append(root)
    return root


def _attach_root(root: _Root) -> Any:
    from opentelemetry import context as otel_context
    from opentelemetry import trace as trace_api

    return otel_context.attach(trace_api.set_span_in_context(root.span))


def _end_root(root: _Root, end_ns: int | None = None) -> None:
    if root.ended or root.span is None:
        return
    when = to_ns(current_now()) if end_ns is None else end_ns
    try:
        root.span.set_attribute("permutatio.wall_ns", time.perf_counter_ns() - root.wall_start_ns)
        root.span.end(end_time=when)
    except Exception:
        root.ended = True
        return
    root.ended = True


def _register_payment(root: _Root | None, result: Any) -> None:
    if root is None:
        return
    uetr = getattr(result, "uetr", None)
    end_to_end = getattr(result, "end_to_end_id", None)
    if not isinstance(uetr, str) or not isinstance(end_to_end, str):
        _end_root(root)
        return
    root.uetr = uetr
    order_id = getattr(result, "payment_id", None)
    root.order_id = order_id if isinstance(order_id, str) else None
    root.span.set_attribute("permutatio.uetr", uetr)
    root.span.set_attribute("permutatio.end_to_end_id", end_to_end)
    outcome = getattr(result, "outcome", None)
    if isinstance(outcome, str):
        root.span.set_attribute("permutatio.outcome", outcome)
    _STATE.roots_by_uetr[uetr] = root
    if root.order_id is not None:
        _STATE.roots_by_order[root.order_id] = root


# ---- wrappers ------------------------------------------------------------------------------------


def _wrap_instruct(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not active():
            return original(self, *args, **kwargs)
        _quiet(lambda: set_now(self.clock.now))
        root = _start_root("payment")
        token: Any = None
        if root is not None:
            try:
                token = _attach_root(root)
            except Exception:
                token = None
        try:
            try:
                result = _once(original, (self, *args), kwargs, "instruct_and_reserve")
            except Exception:
                if root is not None and root.uetr is None:
                    _end_root(root)
                raise
            _quiet(lambda: _register_payment(root, result))
            return result
        finally:
            if token is not None:
                _quiet(_detach(token))

    return inner


def _wrap_send(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(self: Any, pay: Any) -> Any:
        if not active():
            return original(self, pay)
        _quiet(lambda: set_now(self.clock.now))

        def after(handle: _Handle, result: Any) -> None:
            handle.add_event("SENT", {"permutatio.hop": "SENT"})
            root = _STATE.roots_by_uetr.get(getattr(pay, "uetr", ""))
            if root is not None and result is not None:
                root.span.set_attribute("permutatio.sent", True)

        return _once(
            original, (self, pay), {}, "send", uetr=getattr(pay, "uetr", None), after=after
        )

    return inner


def _wrap_release(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(
        self: Any, actor: str, order_id: str, mandate_id: str, position: Any, now: datetime
    ) -> Any:
        if not active():
            return original(self, actor, order_id, mandate_id, position, now)
        _quiet(lambda: set_now(now))

        def after(handle: _Handle, result: Any) -> None:
            for name, detail in result.checks:
                handle.add_event(
                    "check",
                    {"permutatio.check.name": str(name), "permutatio.check.detail": str(detail)},
                )
            handle.set_attribute("permutatio.release.code", str(result.code))
            handle.set_attribute("permutatio.disposition", str(result.disposition.value))
            if result.rail:
                handle.set_attribute("permutatio.rail", str(result.rail))
            fresh = any(
                name == "commit" and str(detail).startswith("intent ")
                for name, detail in result.checks
            )
            if fresh and result.intent_seq is not None:
                handle.add_event(
                    "RELEASE_INTENT",
                    {
                        "permutatio.irrevocable": True,
                        "permutatio.intent_seq": int(result.intent_seq),
                    },
                )
            _note_hold(order_id, result.disposition.value == "HOLD")
            root = _STATE.roots_by_order.get(order_id)
            if root is not None:
                if result.rail:
                    root.span.set_attribute("permutatio.rail", str(result.rail))
                root.span.set_attribute("permutatio.release.code", str(result.code))

        return _once(
            original,
            (self, actor, order_id, mandate_id, position, now),
            {},
            "release.decide",
            order_id=order_id,
            after=after,
        )

    return inner


def _wrap_screening(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(self: Any, order: Any, digest: str) -> Any:
        if not active():
            return original(self, order, digest)

        def after(handle: _Handle, result: Any) -> None:
            disposition, reason = result
            handle.set_attribute("permutatio.disposition", str(disposition.value))
            handle.set_attribute("permutatio.screening.reason", str(reason))

        return _once(
            original,
            (self, order, digest),
            {},
            "release.screening_check",
            metric="permutatio.screening.reread_latency",
            after=after,
        )

    return inner


def _wrap_screen(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(
        self: Any,
        actor: str,
        order_id: str,
        digest: str,
        party: str,
        result: str,
        note: str = "",
    ) -> Any:
        if not active():
            return original(self, actor, order_id, digest, party, result, note)
        return _once(
            original,
            (self, actor, order_id, digest, party, result, note),
            {},
            "screening.record",
            order_id=order_id,
            attributes={"permutatio.party": party, "permutatio.screening.result": result},
        )

    return inner


def _wrap_check(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(self: Any, party: str, name: str | None = None) -> Any:
        if not active():
            return original(self, party, name)
        return _once(
            original,
            (self, party, name),
            {},
            "screening.check",
            attributes={"permutatio.party": party},
            metric="permutatio.screening.latency",
            metric_attrs=lambda result: {"permutatio.screening.result": str(result[0])},
        )

    return inner


def _wrap_screen_order(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(engine: Any, order: Any, digest: str, watchlist: Any) -> Any:
        if not active():
            return original(engine, order, digest, watchlist)

        def after(handle: _Handle, result: Any) -> None:
            summary = ",".join(f"{party}={outcome}" for party, outcome in sorted(result.items()))
            handle.set_attribute("permutatio.screening.summary", summary)

        return _once(original, (engine, order, digest, watchlist), {}, "screening", after=after)

    return inner


def _wrap_hop(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(self: Any, uetr: str, hop: str, **values: Any) -> Any:
        if not active():
            return original(self, uetr, hop, **values)
        _quiet(lambda: set_now(self.clock.now))
        replayed = False
        try:
            replayed = any(
                event.payload.get("uetr") == uetr and event.payload.get("hop") == hop
                for event in self.store.events("HOP")
            )
        except Exception:
            replayed = False

        def after(handle: _Handle, _result: Any) -> None:
            if hop == "BENEFICIARY_CREDITED" and not replayed:
                _record_trigger(uetr)

        return _once(
            original,
            (self, uetr, hop),
            values,
            "rail.hop",
            uetr=uetr,
            attributes={"permutatio.hop": hop, "permutatio.replayed": replayed},
            after=after,
        )

    return inner


def _record_trigger(uetr: str) -> None:
    root = _STATE.roots_by_uetr.get(uetr)
    if root is None or root.spendable_recorded:
        return
    delta = (current_now() - root.triggered_at).total_seconds()
    root.spendable_recorded = True
    _record_hist("permutatio.trigger_to_spendable", delta, {})


def _wrap_admit(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(payment: Any, register: Any, vostro_balance: Any, today: Any) -> Any:
        if not active():
            return original(payment, register, vostro_balance, today)
        noon = datetime.combine(today, dt_time(12), tzinfo=UTC)
        _quiet(lambda: set_now(noon))

        def after(handle: _Handle, result: Any) -> None:
            handle.set_attribute("permutatio.disposition", str(result.disposition.value))
            handle.set_attribute("permutatio.sender", str(payment.sender_bic))
            for check in result.checks:
                handle.add_event("check", {"permutatio.check.detail": str(check)})
            _note_hold(f"correspondent:{payment.msg_id}", result.disposition.value == "HOLD")

        with _isolated_trace():
            return _once(
                original,
                (payment, register, vostro_balance, today),
                {},
                "correspondent.admit",
                after=after,
            )

    return inner


def _wrap_reconcile_all(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(*args: Any, **kwargs: Any) -> Any:
        if not active():
            return original(*args, **kwargs)

        def after(handle: _Handle, result: Any) -> None:
            handle.set_attribute("permutatio.accounts", len(result))
            handle.set_attribute("permutatio.breaks", sum(len(item.eod.breaks) for item in result))
            for item in result:
                handle.add_event(
                    "account",
                    {
                        "permutatio.account": item.account.account,
                        "permutatio.breaks": len(item.eod.breaks),
                        "permutatio.owner": item.account.owner,
                    },
                )

        with _isolated_trace():
            return _once(original, args, kwargs, "recon.reconcile_all", after=after)

    return inner


def _wrap_run_day(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(day: Any, owner: str = "P-ORV-OPS") -> Any:
        if not active():
            return original(day, owner)

        def after(handle: _Handle, result: Any) -> None:
            _noon, end_of_day = result
            handle.set_attribute("permutatio.breaks", len(end_of_day.breaks))
            handle.set_attribute("permutatio.owner", owner)

        return _once(
            original,
            (day, owner),
            {},
            "recon.account",
            attributes={"permutatio.account": str(day.account)},
            after=after,
        )

    return inner


def _wrap_plan(original: Callable[..., Any]) -> Callable[..., Any]:
    def inner(*args: Any, **kwargs: Any) -> Any:
        if not active():
            return original(*args, **kwargs)

        def after(handle: _Handle, result: Any) -> None:
            from permutatio.intraday import REDEMPTION_HOUR

            before = [hour.low for hour in result.hours if hour.hour < REDEMPTION_HOUR]
            headroom = min(before) if before else Decimal(0)
            cents = int((headroom * 100).to_integral_value(rounding=ROUND_HALF_EVEN))
            handle.set_attribute("permutatio.intraday.action", str(result.action))
            handle.set_attribute("permutatio.intraday.headroom_before_cutoff_cents", cents)
            handle.set_attribute("permutatio.cutoff_hour", REDEMPTION_HOUR)
            if result.first_negative is not None:
                handle.set_attribute(
                    "permutatio.intraday.first_negative_hour", int(result.first_negative)
                )
            _STATE.headroom_cents = cents
            _record_gauge(
                "permutatio.intraday.headroom_before_cutoff",
                cents,
                {"permutatio.action": str(result.action)},
            )

        with _isolated_trace():
            return _once(original, args, kwargs, "intraday.plan", after=after)

    return inner


def _install() -> None:
    import permutatio.correspondent as correspondent
    import permutatio.intraday as intraday
    import permutatio.messages.lab as lab
    import permutatio.recon as recon
    import permutatio.release as release
    import permutatio.screening as screening
    import permutatio.sweeps as sweeps

    _patch(lab.MessageLab, "instruct_and_reserve", _wrap_instruct)
    _patch(lab.MessageLab, "send", _wrap_send)
    _patch(lab.MessageLab, "_hop", _wrap_hop)
    _patch(release.ReleaseEngine, "release", _wrap_release)
    _patch(release.ReleaseEngine, "_screening", _wrap_screening)
    _patch(release.ReleaseEngine, "screen", _wrap_screen)
    _patch(screening.Watchlist, "check", _wrap_check)
    # screen_order is imported by name into the lab and the sweep engine. Patch each
    # binding, or those modules keep calling the unwrapped function.
    _patch(screening, "screen_order", _wrap_screen_order)
    _patch(lab, "screen_order", _wrap_screen_order)
    _patch(sweeps, "screen_order", _wrap_screen_order)
    _patch(correspondent, "admit", _wrap_admit)
    _patch(recon, "reconcile_all", _wrap_reconcile_all)
    _patch(recon, "run_day", _wrap_run_day)
    _patch(intraday, "plan", _wrap_plan)


def _patch(
    obj: Any, name: str, factory: Callable[[Callable[..., Any]], Callable[..., Any]]
) -> None:
    original = getattr(obj, name)
    if getattr(original, "__permutatio_traced__", False):
        return
    wrapped = factory(original)
    wrapped.__permutatio_traced__ = True  # type: ignore[attr-defined]
    setattr(obj, name, wrapped)
    _STATE.patches.append((obj, name, original))


def _unpatch() -> None:
    while _STATE.patches:
        obj, name, original = _STATE.patches.pop()
        setattr(obj, name, original)


# ---- presentation --------------------------------------------------------------------------------


def _view(span: Any) -> SpanView:
    context = span.context
    parent = span.parent
    return SpanView(
        name=str(span.name),
        trace_id=f"{context.trace_id:032x}",
        span_id=f"{context.span_id:016x}",
        parent_id=None if parent is None else f"{parent.span_id:016x}",
        start_ns=int(span.start_time),
        end_ns=int(span.end_time),
        status=str(span.status.status_code.name),
        attributes=_pairs(span.attributes),
        events=tuple((str(event.name), _pairs(event.attributes)) for event in (span.events or ())),
    )


def _pairs(mapping: Mapping[str, Any] | None) -> tuple[tuple[str, Attr], ...]:
    if not mapping:
        return ()
    items: list[tuple[str, Attr]] = []
    for key, value in mapping.items():
        items.append((str(key), _plain(value)))
    return tuple(items)


def _plain(value: Any) -> Attr:
    if isinstance(value, bool | str | int | float):
        return value
    return str(value)


def _brief(span: SpanView) -> str:
    keys = (
        "permutatio.uetr",
        "permutatio.end_to_end_id",
        "permutatio.hop",
        "permutatio.replayed",
        "permutatio.release.code",
        "permutatio.rail",
        "permutatio.disposition",
        "permutatio.party",
        "permutatio.screening.result",
        "permutatio.sender",
        "permutatio.account",
        "permutatio.intraday.action",
        "permutatio.intraday.headroom_before_cutoff_cents",
    )
    parts: list[str] = []
    if span.status not in ("UNSET", "OK"):
        parts.append(f"status={span.status}")
    for key in keys:
        value = span.get(key)
        if value is None:
            continue
        if value is False and key != "permutatio.replayed":
            continue
        short = key.removeprefix("permutatio.").removeprefix("intraday.").removeprefix("screening.")
        parts.append(f"{short}={value}")
    when = _fmt_time(span.start_ns)
    if span.end_ns != span.start_ns:
        when = f"{when} -> {_fmt_time(span.end_ns)}"
    text = " ".join(parts)
    return f"  {text}  {when}" if text else f"  {when}"


def _fmt_time(ns: int) -> str:
    moment = datetime.fromtimestamp(ns / 1_000_000_000, tz=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
