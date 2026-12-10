"""The read-only routes of the dashboard (ADR-020): one function per page's data.

Every route only reads. The synchronous reads (MongoDB) run in a thread so the chat server's event
loop never waits on them. What leaves goes through ``sanitize`` (secrets masked, no vectors).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from brain import i18n
from brain.config import settings
from brain.core.persona import load_core
from brain.dashboard import activity as audit_panel
from brain.dashboard import beliefs as belief_rules
from brain.dashboard import dreams as dream_ledger
from brain.dashboard import occurrences, ops
from brain.dashboard.api import Api, ApiError, Query, first
from brain.dashboard.search import SEARCH_TYPES, run_search
from brain.dashboard.serialize import contains, number, paged, sanitize
from brain.dashboard.sources import Sources
from brain.dashboard.xlsx import MIME as XLSX_MIME
from brain.dashboard.xlsx import build_xlsx
from brain.memory.activity import MAX_OFFSET
from brain.memory.retrieval import estimate_tokens
from brain.memory.v2 import evolution
from brain.memory.v2.affect import AffectBook
from brain.memory.v2.beliefs import BeliefBook
from brain.memory.v2.confidence import distinct_sources
from brain.memory.v2.context import V2Context, state_lines
from brain.memory.v2.models import LAYERS, layer_of, utcnow
from brain.memory.v2.pad import octant_words
from brain.memory.v2.persona import PersonaBook, drift, persona_lines
from brain.memory.v2.tone import voice_lines
from brain.memory.v2.trace import trace_affect, trace_refs
from brain.memory.vector import Memory

T = TypeVar("T")

MAX_PROMPT_CHARS = 2000
MAX_QUERY_CHARS = 200
OFF_V1 = {"enabled": False, "reason": "a memória de longo prazo está desligada"}
OFF_V2 = {"enabled": False, "reason": "a Memória V2 está desligada"}
OFF_ACTIVITY = "a auditoria precisa do MongoDB (memory.session.store: mongo)"
OFF_LEAKS = "as ocorrências precisam do MongoDB (memory.session.store: mongo)"
MAX_OCCURRENCES = 500  # per source, in the list
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MAX_EXPORT_ACTIVITY = 5000  # records in the audit spreadsheet
MAX_EXPORTED = 200  # per source, in the spreadsheet: it holds every message of every occurrence


async def _blocking(fn: Callable[[], T]) -> T:
    return await asyncio.to_thread(fn)


def build_api(sources: Sources) -> Api:
    """The API over what the running server has open."""
    api = Api()
    data = sources.data
    memory = sources.memory

    def need_v2() -> Any:
        if data is None:
            raise ApiError(503, OFF_V2["reason"])
        return data

    def need_v1() -> Any:
        if memory is None or getattr(memory, "store", None) is None:
            raise ApiError(503, OFF_V1["reason"])
        return memory

    # --- session and overview -----------------------------------------------------------------

    async def session(query: Query) -> Any:
        return {"ok": True, "v1": memory is not None, "v2": data is not None}

    async def overview(query: Query) -> Any:
        return await _blocking(_overview)

    def _overview() -> dict[str, Any]:
        out: dict[str, Any] = {
            "v1": {"enabled": memory is not None},
            "v2": {"enabled": data is not None},
            "transcripts": sources.transcripts,
        }
        if memory is not None and getattr(memory, "store", None) is not None:
            rows = memory.store.list_memories(None, True)
            out["v1"].update(
                active=sum(1 for m in rows if m.status == "active"),
                superseded=sum(1 for m in rows if m.status == "superseded"),
                bruta=sum(1 for m in rows if m.status == "active" and m.status_reflexao == "bruta"),
                refinada=sum(
                    1 for m in rows if m.status == "active" and m.status_reflexao == "refinada"
                ),
            )
        if data is not None:
            out["v2"].update(
                beliefs=data.beliefs.count(),
                affects=data.affects.count(),
                journal=data.journal.count(),
                dreams=data.runs.count(),
            )
            out["affect"] = _affect_now()
            out["persona"] = _persona_summary()
            runs = data.runs.list({"dry_run": False}, [("started_at", -1)], 1)
            out["lastDream"] = _run(runs[0]) if runs else None
        return out

    def _affect_now() -> dict[str, Any]:
        book = AffectBook(data)
        state = book.state()

        def felt(f: Any) -> dict[str, Any]:
            return {
                "id": f.affect.id,
                "kind": f.affect.kind,
                "valence": f.affect.valence,
                "strength": round(f.strength, 3),
                "origin": f.affect.origin,
                "grievance": f.affect.persistence == "grievance",
            }

        return {
            "active": book.active,
            "mood": round(state.mood, 3),
            "lines": state_lines(state),
            "feelings": [felt(f) for f in state.feelings],
            "grievances": [felt(f) for f in state.grievances],
            "echoes": [felt(f) for f in state.echoes],
        }

    def _persona_summary() -> dict[str, Any] | None:
        state = PersonaBook(data).current()
        if state is None:
            return None
        return {
            "version": state.version,
            "drift": round(drift(state), 4),
            "traits": [
                {"name": n, "value": t.value, "baseline": t.baseline, "min": t.min, "max": t.max}
                for n, t in sorted(state.traits.items())
            ],
            "recent": state.recent,
        }

    # --- memories (v1, with the refinement) ---------------------------------------------------

    def _memory_row(m: Memory) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": m.id,
            "text": m.text,
            "type": m.type,
            "status": m.status,
            "status_reflexao": m.status_reflexao,
            "superseded_by": m.superseded_by,
            "source_kind": m.source_kind,
            "session_id": m.session_id,
            "turn": m.turn,
            "created_at": m.created_at,
            "updated_at": m.updated_at,
        }
        if m.status_reflexao == "refinada":
            row["lembranca"] = {
                "contexto": m.contexto,
                "sentimento": m.sentimento,
                "como_eu_era": m.como_eu_era,
                "ligacoes": m.ligacoes,
                "relevancia": m.relevancia,
                "refinada_em": m.refinada_em,
                "refinada_de": m.refinada_de,
            }
        return row

    async def memories(query: Query) -> Any:
        mem = need_v1()
        kind, reflexao = first(query, "type"), first(query, "reflexao")
        status, text = first(query, "status", "active"), first(query, "q")

        def read() -> dict[str, Any]:
            rows = mem.store.list_memories(None, True)
            keep = [
                m
                for m in rows
                if (status == "all" or m.status == status)
                and (not kind or m.type == kind)
                and (not reflexao or m.status_reflexao == reflexao)
                and contains(m.text, text)
            ]
            return paged([_memory_row(m) for m in keep], query)

        return await _blocking(read)

    async def memory_detail(query: Query) -> Any:
        mem = need_v1()
        memory_id = query["_id"][0]

        def read() -> dict[str, Any]:
            found = mem.store.get(memory_id)
            if found is None:
                raise ApiError(404, "memória não encontrada")
            row = _memory_row(found)
            row["from"] = _short(mem.store.get(found.refinada_de)) if found.refinada_de else None
            row["into"] = (
                _short(mem.store.get(found.superseded_by)) if found.superseded_by else None
            )
            links = found.ligacoes or {}
            row["linked"] = {
                "memorias": [_short(mem.store.get(i)) for i in links.get("memorias", [])],
                "crencas": [
                    {"id": b.id, "statement": b.statement}
                    for b in (data.beliefs.get(i) for i in links.get("crencas", []))
                    if b is not None
                ]
                if data is not None
                else [],
            }
            return row

        return await _blocking(read)

    def _short(m: Memory | None) -> dict[str, Any] | None:
        if m is None:
            return None
        return {
            "id": m.id,
            "text": m.text,
            "status": m.status,
            "status_reflexao": m.status_reflexao,
            "created_at": m.created_at,
        }

    # --- search -------------------------------------------------------------------------------

    async def search(query: Query) -> Any:
        text = (first(query, "q") or "").strip()[:MAX_QUERY_CHARS]
        if not text:
            raise ApiError(400, "escreva o que procurar")
        limit = number(query, "limit", 8, 1, 20)
        wanted = set(query.get("type", [])) or set(SEARCH_TYPES)
        return await _blocking(lambda: run_search(sources, text, limit, wanted))

    # --- the prompt simulator -----------------------------------------------------------------

    async def prompt(query: Query) -> Any:
        store = need_v2()
        message = (first(query, "message") or "").strip()[:MAX_PROMPT_CHARS]
        if not message:
            raise ApiError(400, "escreva a mensagem")
        previous = (first(query, "previous") or "").strip()[:MAX_PROMPT_CHARS] or None
        # A context of its own: the simulation must not touch the live chat's in-memory state
        # (the interest gap, the verification question), nor the database.
        found = await V2Context(store, sources.embedder).preview(message, previous)
        blocks = [
            {"name": name, "text": text, "tokens": estimate_tokens(text)} for name, text in found
        ]
        return {"message": message, "sections": blocks, "tokens": sum(b["tokens"] for b in blocks)}

    # --- beliefs ------------------------------------------------------------------------------

    def _belief_row(book: BeliefBook, b: Any, detail: bool = False) -> dict[str, Any]:
        evidence = [*b.evidence_for, *b.evidence_against]
        row = {
            "id": b.id,
            "statement": b.statement,
            "topic": b.topic,
            "about": b.about,
            "status": b.status,
            "confidence": round(book.confidence_of(b), 3),
            "words": book.words(b),
            # the certainty the bar draws and the words say come from the same number
            "certainty": {"fraction": round(book.confidence_of(b), 3), "label": book.words(b)},
            "category": b.category,
            "valence": b.valence,
            "intensity": round(book.intensity_of(b), 3),
            "depth": b.depth,
            "volatility": b.volatility,
            "superseded_by": b.superseded_by,
            "n": round(b.n, 2),
            "sources": distinct_sources(b.evidence_for),
            "evidence_for": len(b.evidence_for),
            "evidence_against": len(b.evidence_against),
            "user_confirmed": b.user_confirmed,
            "layer": layer_of(b.about),
            "superficial": belief_rules.is_superficial(b, book.intensity_of(b)),
            "created_at": b.created_at,
            "updated_at": b.updated_at,
        }
        if detail:
            row["evidence"] = [
                {**e.to_doc(), "side": "for" if e in b.evidence_for else "against"}
                for e in sorted(evidence, key=lambda e: e.at, reverse=True)
            ]
        return row

    async def beliefs(query: Query) -> Any:
        store = need_v2()
        status, topic, text = first(query, "status"), first(query, "topic"), first(query, "q")
        about, layer = first(query, "about"), first(query, "layer")
        category = first(query, "category")
        only_superficial = first(query, "superficial") in ("1", "true")
        order = first(query, "order")
        if layer and layer not in LAYERS:
            raise ApiError(400, "layer deve ser user, self ou world")
        if order and order not in belief_rules.ORDERS:
            raise ApiError(400, "order deve ser updated, intensity ou confidence")

        def read() -> dict[str, Any]:
            book = BeliefBook(store, sources.embedder, settings.memory.v2.beliefs)
            items = [
                b
                for b in store.beliefs.list(sort=[("updated_at", -1)])
                if belief_rules.matches(
                    b, status=status, about=about, layer=layer, topic=topic, category=category
                )
                and contains(b.statement, text)
            ]
            rows = [_belief_row(book, b) for b in items]
            if only_superficial:
                rows = [r for r in rows if r["superficial"]]
            return paged(belief_rules.sort_rows(rows, order), query)

        return await _blocking(read)

    async def belief_summary(query: Query) -> Any:
        store = need_v2()
        return await _blocking(
            lambda: belief_rules.summary(
                store, BeliefBook(store, sources.embedder, settings.memory.v2.beliefs)
            )
        )

    async def belief_detail(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            found = store.beliefs.get(query["_id"][0])
            if found is None:
                raise ApiError(404, "crença não encontrada")
            book = BeliefBook(store, sources.embedder, settings.memory.v2.beliefs)
            row = _belief_row(book, found, detail=True)
            # the curve of her confidence (ADR-030) and the sites that said it
            row["history"] = [
                {
                    "at": p.at,
                    "confidence": p.confidence,
                    "n": p.n,
                    "status": p.status,
                    "cause": p.cause,
                }
                for p in book.history(found.id)
            ]
            row["domains"] = sorted({e.domain for e in found.evidence_for if e.domain})
            return row

        return await _blocking(read)

    # --- affects ------------------------------------------------------------------------------

    def _affect_row(book: AffectBook, a: Any) -> dict[str, Any]:
        return {
            "id": a.id,
            "kind": a.kind,
            "valence": a.valence,
            "intensity": a.intensity,
            "strength": round(book.strength(a), 3),
            "origin": a.origin,
            "about": a.about,
            "grievance": a.persistence == "grievance",
            "resolved": a.resolved_at is not None,
            "cause": a.cause,
            "occurred_at": a.occurred_at,
        }

    async def affects(query: Query) -> Any:
        store = need_v2()
        origin, kind = first(query, "origin"), first(query, "kind")

        def read() -> dict[str, Any]:
            book = AffectBook(store)
            items = sorted(store.affects.list(), key=lambda a: a.occurred_at, reverse=True)
            rows = [
                _affect_row(book, a)
                for a in items
                if (not origin or a.origin == origin) and (not kind or a.kind == kind)
            ]
            return {**paged(rows, query), "active": book.active, "now": _affect_now()}

        return await _blocking(read)

    async def affect_detail(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            found = store.affects.get(query["_id"][0])
            if found is None:
                raise ApiError(404, "sentimento não encontrado")
            return {
                **_affect_row(AffectBook(store), found),
                "trace": trace_affect(store, found, transcripts=sources.transcripts),
            }

        return await _blocking(read)

    async def mood(query: Query) -> Any:
        store = need_v2()
        days = number(query, "days", 14, 1, 90)

        def read() -> dict[str, Any]:
            book = AffectBook(store)
            now = utcnow()
            temper = book.temper
            points = []
            for step in range(days * 4, -1, -1):
                moment = now - timedelta(hours=6 * step)
                shift = book.shift(moment, temper)
                point = (temper.rest + shift).clamped()
                points.append(
                    {
                        "at": moment,
                        "mood": round(shift.p, 3),  # the pleasure of the shift, as before
                        "p": round(point.p, 3),
                        "a": round(point.a, 3),
                        "d": round(point.d, 3),
                        "octant": octant_words(shift),
                    }
                )
            return {"days": days, "points": points, "rest": temper.rest.rounded().as_list()}

        return await _blocking(read)

    async def voice(query: Query) -> Any:
        """How she sounds now: the octant of her mood and the orders of tone (a preview of
        ``<voz>``, ADR-030)."""
        store = need_v2()

        def read() -> dict[str, Any]:
            book = AffectBook(store)
            state = book.state()
            forced = book.forced()
            return {
                "active": book.active,
                "mood": octant_words(state.shift),
                "point": state.point.rounded().as_list(),
                "rest": book.temper.rest.rounded().as_list(),
                "lines": voice_lines(state, store.persona.current()) if book.active else [],
                "forced_until": forced.resolved_at if forced is not None else None,
            }

        return await _blocking(read)

    # --- persona, concerns, core --------------------------------------------------------------

    async def persona(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            book = PersonaBook(store)
            state = book.current()
            if state is None:
                return {"enabled": True, "state": None, "history": []}
            history = [
                {
                    "version": v.state.version,
                    "at": v.at,
                    "reason": v.reason,
                    "traits": {n: t.value for n, t in v.state.traits.items()},
                    "baselines": {n: t.baseline for n, t in v.state.traits.items()},
                    "changed_by": v.state.changed_by,
                }
                for v in book.history()
            ]
            history.append(
                {
                    "version": state.version,
                    "at": state.updated_at,
                    "reason": "versão atual",
                    "traits": {n: t.value for n, t in state.traits.items()},
                    "baselines": {n: t.baseline for n, t in state.traits.items()},
                    "changed_by": state.changed_by,
                }
            )
            return {
                "enabled": True,
                "state": _persona_summary(),
                "words": persona_lines(state, settings.memory.v2.persona.always_describe),
                "drift_warning": book.drift_warning(state),
                "changed_by": state.changed_by,
                "history": history,
            }

        return await _blocking(read)

    async def why(query: Query) -> Any:
        """ "Por que mudei": the conversations behind a personality version (ADR-030)."""
        store = need_v2()
        number_ = number(query, "version", 0, 0, 10**6)

        def read() -> dict[str, Any]:
            book = PersonaBook(store)
            versions = {v.state.version: v.state for v in book.history()}
            current = book.current()
            if current is not None:
                versions[current.version] = current
            state = versions.get(number_)
            if state is None:
                raise ApiError(404, "versão não encontrada")
            return {
                "version": state.version,
                "at": state.updated_at,
                "recent": state.recent,
                "trace": trace_refs(store, state.changed_by, transcripts=sources.transcripts),
            }

        return await _blocking(read)

    # --- Memória V4 (ADR-039, section 12) ------------------------------------------------------

    async def evo_categories(query: Query) -> Any:
        store = need_v2()
        return await _blocking(
            lambda: evolution.categories_overview(
                store, BeliefBook(store, sources.embedder, settings.memory.v2.beliefs)
            )
        )

    async def evo_portraits(query: Query) -> Any:
        store = need_v2()
        layer = first(query, "layer") or "user"
        if layer not in ("user", "self"):
            raise ApiError(400, "camada inválida (user ou self)")
        return await _blocking(lambda: {"layer": layer, "items": evolution.portraits(store, layer)})

    async def evo_ladder(query: Query) -> Any:
        store = need_v2()
        return await _blocking(
            lambda: evolution.ladder(
                store, BeliefBook(store, sources.embedder, settings.memory.v2.beliefs)
            )
        )

    async def evo_week(query: Query) -> Any:
        store = need_v2()
        days = number(query, "days", evolution.WEEK_DAYS, 1, 90)
        return await _blocking(lambda: evolution.week(store, datetime.now(UTC), days))

    async def concerns(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            items = sorted(store.concerns.list(), key=lambda c: -c.weight)
            return {
                "items": [
                    {
                        "id": c.id,
                        "name": c.name,
                        "weight": c.weight,
                        "baseline": c.baseline_weight,
                        "description": c.description,
                        "updated_at": c.updated_at,
                    }
                    for c in items
                ]
            }

        return await _blocking(read)

    async def core(query: Query) -> Any:
        profile = None
        if memory is not None:
            found = await memory.get_profile()
            if found is not None:
                profile = {
                    "text": found.text,
                    "fields": found.fields,
                    "updated_at": found.updated_at,
                }
        return {"core": await _blocking(load_core), "profile": profile}

    # --- dreams and journal -------------------------------------------------------------------

    def _run(r: Any) -> dict[str, Any]:
        seconds = (r.finished_at - r.started_at).total_seconds() if r.finished_at else None
        return {
            "id": r.id,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "seconds": seconds,
            "dry_run": r.dry_run,
            "status": r.status,
            "tokens_used": r.tokens_used,
            "sessions_read": r.sessions_read,
            "error": r.error,
            "phases": r.phases,
        }

    def _memory_store() -> Any | None:
        return getattr(memory, "store", None)

    async def dreams(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            runs = store.runs.list(sort=[("started_at", -1)])
            page = paged([_run(r) for r in runs], query)
            shown = [r for r in runs if r.id in {row["id"] for row in page["items"]}]
            if shown:  # one reading of the data for the whole page, then a cut per dream
                ledger = dream_ledger.load(store, _memory_store(), dream_ledger.widest(shown))
                by_id = {r.id: r for r in shown}
                for row in page["items"]:
                    account = dream_ledger.changes_of(by_id[row["id"]], ledger, store)
                    row["available"] = account["available"]
                    row["summary"] = dream_ledger.summary(account)
            return page

        return await _blocking(read)

    async def dream_detail(query: Query) -> Any:
        store = need_v2()

        def read() -> dict[str, Any]:
            run = store.runs.get(query["_id"][0])
            if run is None:
                raise ApiError(404, "sonho não encontrado")
            ledger = dream_ledger.load(store, _memory_store(), dream_ledger.window_of(run))
            account = dream_ledger.changes_of(run, ledger, store)
            return {
                **_run(run),
                "changes": account,
                "summary": dream_ledger.summary(account),
            }

        return await _blocking(read)

    async def journal(query: Query) -> Any:
        store = need_v2()
        days = number(query, "days", 30, 1, 3650)
        kind = first(query, "kind")

        def read() -> dict[str, Any]:
            since = (utcnow() - timedelta(days=days)).isoformat()
            items = store.journal.list(
                {"at": {"$gte": utcnow() - timedelta(days=days)}}, [("at", -1)]
            )
            rows = [
                {"id": j.id, "kind": j.kind, "day": j.day, "text": j.text, "at": j.at}
                for j in items
                if not kind or j.kind == kind
            ]
            return {**paged(rows, query), "since": since}

        return await _blocking(read)

    # --- conversations ------------------------------------------------------------------------

    def need_transcripts() -> Any:
        if not sources.transcripts:
            raise ApiError(404, "as conversas estão desligadas (dashboard.transcripts)")
        return need_v2()

    def titles() -> dict[str, Any]:
        """``{session id: SessionInfo}`` of the saved conversations (their title and first
        message); empty when the store is out of reach: the page then shows ids, as before."""
        if sources.sessions is None:
            return {}
        try:
            return {i.id: i for i in sources.sessions.list_sessions()}
        except Exception:  # noqa: BLE001  (a title is never worth the page)
            return {}

    def session_title(session_id: Any) -> str:
        """The title of one conversation ("" when it has none or is not saved)."""
        info = titles().get(str(session_id or ""))
        return getattr(info, "title", "") or getattr(info, "preview", "") or ""

    async def sessions(query: Query) -> Any:
        store = need_transcripts()

        def read() -> dict[str, Any]:
            marks = sorted(
                store.watermarks.list(),
                key=lambda m: m.last_turn_at or m.updated_at,
                reverse=True,
            )
            known = titles()
            return paged(
                [
                    {
                        "session_id": m.session_id,
                        "turns": m.turns_total,
                        "read_by_dream": m.turns_read,
                        "last_turn_at": m.last_turn_at,
                        "title": getattr(known.get(m.session_id), "title", "") or "",
                        "title_source": getattr(known.get(m.session_id), "title_source", "") or "",
                        "preview": getattr(known.get(m.session_id), "preview", "") or "",
                    }
                    for m in marks
                ],
                query,
            )

        return await _blocking(read)

    async def session_turns(query: Query) -> Any:
        store = need_transcripts()
        session_id = query["_id"][0]

        def read() -> dict[str, Any]:
            turns = store.transcripts.list({"session_id": session_id}, [("index", 1)])
            if not turns:
                raise ApiError(404, "conversa não encontrada")
            rows = [
                {
                    "index": t.index,
                    "user": t.user,
                    # her reply may carry tool output: it stays out, as in the dream
                    "assistant": None if t.used_tools else t.assistant,
                    "used_tools": t.used_tools,
                    "leaked": t.leaked,
                    "at": t.at,
                }
                for t in turns
            ]
            info = titles().get(session_id)
            return {
                "session_id": session_id,
                "title": getattr(info, "title", "") or "",
                "title_source": getattr(info, "title_source", "") or "",
                "preview": getattr(info, "preview", "") or "",
                **paged(rows, query),
            }

        return await _blocking(read)

    # --- occurrences: the leaks the user reported and the audit found (T-168) ---------------------

    def pick_kind(query: Query) -> str:
        kind = first(query, "kind", "todos") or "todos"
        if kind not in (*occurrences.KINDS, "todos"):
            raise ApiError(400, "kind deve ser relato, automatico, registro ou todos")
        return kind

    def collect(query: Query, limit: int = MAX_OCCURRENCES) -> list[tuple[str, dict[str, Any]]]:
        """The occurrences of the filter, newest first: reports and audit records together."""
        if sources.reports is None and sources.audit is None and sources.issues is None:
            raise ApiError(503, OFF_LEAKS)
        kind = pick_kind(query)
        days = number(query, "days", 30, 1, 365)
        pairs: list[tuple[str, dict[str, Any]]] = []
        if kind in ("todos", "relato") and sources.reports is not None:
            pairs += [("relato", d) for d in sources.reports.recent(limit=limit)]
        if kind in ("todos", "automatico") and sources.audit is not None:
            pairs += [("automatico", d) for d in sources.audit.recent(days=days, limit=limit)]
        if kind in ("todos", "registro") and sources.issues is not None:
            pairs += [
                ("registro", d)
                for d in sources.issues.recent(
                    limit=limit, state=first(query, "state"), type=first(query, "type")
                )
            ]
        pairs.sort(key=lambda pair: pair[1].get("at") or _EPOCH, reverse=True)
        return pairs

    def find(occurrence_id: str) -> tuple[str, dict[str, Any]]:
        if sources.reports is None and sources.audit is None and sources.issues is None:
            raise ApiError(503, OFF_LEAKS)
        wanted = occurrence_id.strip().lower()
        if sources.reports is not None and (found := sources.reports.get(wanted)) is not None:
            return "relato", found
        if sources.audit is not None and (found := sources.audit.get(wanted)) is not None:
            return "automatico", found
        if sources.issues is not None and (found := sources.issues.get(wanted)) is not None:
            return "registro", found
        raise ApiError(404, "ocorrência não encontrada")

    async def occurrence_list(query: Query) -> Any:
        def read() -> dict[str, Any]:
            rows = [occurrences.item(kind, doc) for kind, doc in collect(query)]
            return {"kinds": list(occurrences.KINDS), **paged(rows, query)}

        return await _blocking(read)

    async def occurrence_detail(query: Query) -> Any:
        def read() -> dict[str, Any]:
            kind, doc = find(query["_id"][0])
            out = occurrences.detail(kind, doc)
            out["session_title"] = session_title(doc.get("session"))
            return out

        return await _blocking(read)

    async def occurrence_export(query: Query) -> tuple[str, str, bytes]:
        def read() -> tuple[str, str, bytes]:
            wanted = first(query, "id")
            pairs = [find(wanted)] if wanted else collect(query, MAX_EXPORTED)
            sheets = occurrences.workbook(pairs)
            for sheet in sheets:  # the same masking as every other answer of the dashboard
                sheet.rows = [[sanitize(cell) for cell in row] for row in sheet.rows]
            stamp = utcnow().astimezone().strftime("%Y%m%d-%H%M")
            return f"ocorrencias-juniper-{stamp}.xlsx", XLSX_MIME, build_xlsx(sheets)

        return await _blocking(read)

    api.file_route("/occurrences/export.xlsx", occurrence_export)

    # --- activity: what Juniper did, in sentences (Observabilidade V2) ---------------------------

    def need_activity() -> Any:
        if sources.activity is None:
            raise ApiError(503, OFF_ACTIVITY)
        return sources.activity

    async def activity_list(query: Query) -> Any:
        def read() -> dict[str, Any]:
            store = need_activity()
            filters = audit_panel.filters_from(query)
            locale = audit_panel.language(query)
            limit = number(query, "limit", 50, 1, 200)
            offset = number(query, "offset", 0, 0, MAX_OFFSET)
            rows, total = store.search(filters, limit=limit, offset=offset)
            out: dict[str, Any] = {
                "total": total,
                "offset": offset,
                "limit": limit,
                "lang": locale,
                "languages": i18n.available(),
                "utc": audit_panel.offset_label(),
                "items": [audit_panel.item(r, locale) for r in rows],
            }
            if first(query, "facets", "1") != "0":
                out["facets"] = {k: [list(p) for p in v] for k, v in store.facets(filters).items()}
            return out

        return await _blocking(read)

    async def activity_summary(query: Query) -> Any:
        def read() -> dict[str, Any]:
            store = need_activity()
            filters = audit_panel.filters_from(query)
            from brain.activity.recorder import recorder

            health = {"dropped": recorder.dropped, "failed": recorder.failed}
            return {**store.summary(filters), "utc": audit_panel.offset_label(), "recorder": health}

        return await _blocking(read)

    async def activity_detail(query: Query) -> Any:
        def read() -> dict[str, Any]:
            store = need_activity()
            record = store.get(query["_id"][0].strip().lower())
            if record is None:
                raise ApiError(404, "registro não encontrado")
            steps = store.turn(record.get("turn") or "") if record.get("turn") else []
            out = audit_panel.detail(record, audit_panel.language(query), steps)
            out["session_title"] = session_title(record.get("session"))
            return out

        return await _blocking(read)

    async def activity_export(query: Query) -> tuple[str, str, bytes]:
        def read() -> tuple[str, str, bytes]:
            store = need_activity()
            filters = audit_panel.filters_from(query)
            rows, _ = store.search(filters, limit=MAX_EXPORT_ACTIVITY, oldest_first=True)
            sheets = audit_panel.workbook(rows, audit_panel.language(query))
            for sheet in sheets:  # the same masking as every other answer of the dashboard
                sheet.rows = [[sanitize(cell) for cell in row] for row in sheet.rows]
            stamp = utcnow().astimezone().strftime("%Y%m%d-%H%M")
            return f"atividade-juniper-{stamp}.xlsx", XLSX_MIME, build_xlsx(sheets)

        return await _blocking(read)

    api.file_route("/activity/export.xlsx", activity_export)

    # --- logs, costs and health (ADR-028) ---------------------------------------------------------

    def log_dir() -> Any:
        from pathlib import Path

        from brain.eventlog import event_log

        return Path(sources.log_dir) if sources.log_dir else event_log.directory

    async def logs(query: Query) -> Any:
        return await _blocking(
            lambda: ops.log_rows(
                log_dir(),
                days=number(query, "days", 1, 1, 7),
                events=ops.split(first(query, "event")),
                errors_only=ops.flag(query, "errors"),
                session=first(query, "session"),
                text=first(query, "q"),
                limit=number(query, "limit", 200, 1, ops.MAX_LOG_ROWS),
            )
        )

    async def costs(query: Query) -> Any:
        return await _blocking(lambda: ops.costs(sources, log_dir()))

    async def jobs(query: Query) -> Any:
        if sources.jobs is None:
            raise ApiError(503, "as tarefas não estão disponíveis neste servidor")
        return sources.jobs.snapshot()

    async def health(query: Query) -> Any:
        return await _blocking(lambda: ops.health(sources, sources.started, ops.tool_rows()))

    for path, handler in {
        "/session": session,
        "/logs": logs,
        "/costs": costs,
        "/health": health,
        "/jobs": jobs,
        "/overview": overview,
        "/memories": memories,
        "/memories/": memory_detail,
        "/search": search,
        "/prompt": prompt,
        "/beliefs": beliefs,
        "/beliefs/summary": belief_summary,
        "/beliefs/": belief_detail,
        "/affects": affects,
        "/affects/": affect_detail,
        "/mood": mood,
        "/persona": persona,
        "/voice": voice,
        "/evolution/why": why,
        "/evolution/categories": evo_categories,
        "/evolution/portraits": evo_portraits,
        "/evolution/ladder": evo_ladder,
        "/evolution/week": evo_week,
        "/concerns": concerns,
        "/core": core,
        "/dreams": dreams,
        "/dreams/": dream_detail,
        "/journal": journal,
        "/sessions": sessions,
        "/sessions/": session_turns,
        "/activity": activity_list,
        "/activity/summary": activity_summary,
        "/activity/": activity_detail,
        "/occurrences": occurrence_list,
        "/occurrences/": occurrence_detail,
    }.items():
        api.route(path, handler)
    return api
