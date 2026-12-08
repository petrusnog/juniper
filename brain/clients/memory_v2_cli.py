"""``juniper memory beliefs`` and ``journal``: seeing and deleting what she concluded.

Administrative commands like ``memory reindex``: they read the database of the process where they
run (on the VPS, through the container shortcut) and change nothing in the protocol. Without the
Memória V2 they say so instead of failing (ADR-017, principle 7: everything she concludes is
visible, reversible and deletable).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Optional
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table

from brain.clients import voice
from brain.config import settings
from brain.memory.errors import MemoryUnavailableError
from brain.memory.v2 import evolution, migrate, open_v2_data, require_v2
from brain.memory.v2.affect import FORCE_DEGREES, AffectBook
from brain.memory.v2.beliefs import HELD, BeliefBook
from brain.memory.v2.concerns import ConcernBook, ConcernError
from brain.memory.v2.context import state_lines
from brain.memory.v2.export import export_study
from brain.memory.v2.models import LAYERS, Belief, JournalEntry, utcnow
from brain.memory.v2.pad import OCTANTS, octant_words
from brain.memory.v2.persona import PersonaBook, PersonaError, drift, persona_lines
from brain.memory.v2.store import V2Data
from brain.memory.v2.tone import voice_lines

MOODS = ", ".join(OCTANTS.values())
HYPOTHESIS_NOTE = "Lembre: são hipóteses minhas, não fatos. Posso estar errada."


def _local(moment: datetime) -> str:
    return f"{moment.astimezone(ZoneInfo(settings.agent.timezone)):%d/%m/%Y %H:%M}"


def _open(console: Console) -> V2Data:
    """The V2 data, or exit 1 saying why it cannot be used (off, or no MongoDB)."""
    try:
        require_v2()
        return open_v2_data()
    except MemoryUnavailableError as exc:
        voice.say(console, str(exc), "red")
        raise typer.Exit(1) from None


def _provenance(belief: Belief) -> str:
    sessions = {e.session_id for e in belief.evidence_for if e.session_id}
    return (
        f"{len(belief.evidence_for)} a favor em {len(sessions)} conversa(s), "
        f"{len(belief.evidence_against)} contra"
    )


TRACE_CHARS = 600


def _cut(text: str) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= TRACE_CHARS else clean[: TRACE_CHARS - 1].rstrip() + "…"


def _trace(data: V2Data, ref: str) -> str:
    """One cause reference as readable lines (the user's line, what she answered, what mattered)."""
    kind, _, rest = ref.partition(":")
    if kind == "turn":
        session, _, index = rest.rpartition(":")
        try:
            number = int(index)
        except ValueError:
            return f"Causa: {ref}"
        turns = data.transcripts.list({"session_id": session, "index": number})
        if not turns:
            return f"Causa: a fala {ref} (a transcrição dela não está mais guardada)"
        turn = turns[0]
        out = f"Causa, o que o Petrus escreveu ({session}, turno {number}):\n  {_cut(turn.user)}"
        if turn.assistant.strip() and not turn.used_tools:
            out += f"\n  Ela respondeu: {_cut(turn.assistant)}"
        return out
    if kind == "concern":
        concern = data.concerns.get(rest)
        if concern is None:
            return f"Atingiu a preocupação {rest} (não existe mais)"
        return f"Atingiu o que importa para ela: {concern.name} (peso {concern.weight:.2f})"
    if kind == "belief":
        belief = data.beliefs.get(rest)
        return f"Ligado à crença: {belief.statement}" if belief else f"Crença {rest} (apagada)"
    return f"Causa: {ref}"


def install(app: typer.Typer, memory_app: typer.Typer, console: Console) -> None:
    """Register the commands on ``juniper memory`` and ``juniper persona``."""
    beliefs_app = typer.Typer(
        help="O que eu acho de você (hipóteses, não fatos).", invoke_without_command=True
    )
    memory_app.add_typer(beliefs_app, name="beliefs")

    @beliefs_app.callback()
    def beliefs(
        ctx: typer.Context,
        include_all: Annotated[
            bool,
            typer.Option("--all", "-a", help="Inclui candidatas e aposentadas (auditoria)."),
        ] = False,
        min_confidence: Annotated[
            Optional[float],  # noqa: UP045
            typer.Option("--min-confidence", min=0.0, max=1.0, help="Só com esta confiança."),
        ] = None,
    ) -> None:
        """Lista as crenças com a faixa em palavras, o número por baixo, a firmeza e a origem."""
        if ctx.invoked_subcommand is not None:
            return
        data = _open(console)
        try:
            book = BeliefBook(data)
            rows = data.beliefs.list(None if include_all else {"status": {"$in": list(HELD)}})
        finally:
            data.close()
        if min_confidence is not None:
            rows = [b for b in rows if book.confidence_of(b) >= min_confidence]
        rows.sort(key=lambda b: -book.confidence_of(b))
        if not rows:
            voice.say(console, "Ainda não formei nenhuma opinião sobre você.")
            return
        table = Table(header_style="bold")
        for column in ("Id", "Faixa", "Conf.", "Firmeza", "Status", "Origem", "Crença"):
            table.add_column(column, overflow="fold")
        for b in rows:
            table.add_row(
                b.id,
                book.words(b),
                f"{book.confidence_of(b):.2f}",
                f"{b.n:.1f}",
                b.status,
                _provenance(b),
                b.statement,
            )
        console.print(table)
        voice.say(
            console,
            f"{len(rows)} crença(s). {HYPOTHESIS_NOTE} Para ver as evidências: "
            "juniper memory beliefs show <id>. Para apagar: juniper memory beliefs forget <id>",
        )

    @beliefs_app.command("show")
    def beliefs_show(
        belief_id: Annotated[str, typer.Argument(help="Id da crença (veja `memory beliefs`).")],
    ) -> None:
        """Mostra uma crença com as evidências a favor e contra (só referências, não o texto)."""
        data = _open(console)
        try:
            belief = data.beliefs.get(belief_id.strip())
            if belief is None:
                voice.say(console, f"Não achei a crença {belief_id}.", "red")
                raise typer.Exit(1)
            book = BeliefBook(data)
            words, number = book.words(belief), book.confidence_of(belief)
        finally:
            data.close()
        voice.say(console, f"{words.capitalize()}: {belief.statement}")
        console.print(
            f"[dim]confiança {number:.2f} · firmeza {belief.n:.1f} · tema {belief.topic} · "
            f"status {belief.status} · criada em {_local(belief.created_at)}[/dim]"
        )
        if belief.user_confirmed:
            console.print(f"[dim]Você {_confirmation(belief.user_confirmed)}.[/dim]")
        for title, items in (
            ("A favor", belief.evidence_for),
            ("Contra", belief.evidence_against),
        ):
            console.print(f"[bold]{title}[/bold] ({len(items)})")
            for e in items:
                where = f"conversa {e.session_id}" if e.session_id else "sem conversa"
                turn = f", turno {e.turn}" if e.turn is not None else ""
                console.print(f"  - {e.kind} (peso {e.weight:g}) · {where}{turn} · {_local(e.at)}")
        voice.say(console, HYPOTHESIS_NOTE)

    @beliefs_app.command("forget")
    def beliefs_forget(
        belief_id: Annotated[str, typer.Argument(help="Id da crença (veja `memory beliefs`).")],
        yes: Annotated[
            bool, typer.Option("--yes", "-y", help="Não pergunta antes de apagar.")
        ] = False,
    ) -> None:
        """Apaga uma crença para sempre. Os fatos que a sustentaram não são tocados."""
        data = _open(console)
        try:
            belief = data.beliefs.get(belief_id.strip())
            if belief is None:
                voice.say(console, f"Não achei a crença {belief_id}.", "red")
                raise typer.Exit(1)
            voice.say(console, f"Vou apagar para sempre esta opinião minha: «{belief.statement}»")
            if not yes and not typer.confirm("Pode apagar?", default=False):
                voice.say(console, "Ok, não apaguei nada.")
                return
            BeliefBook(data).forget(belief.id)
        finally:
            data.close()
        voice.say(console, "Esqueci essa opinião. Os fatos que você me contou continuam guardados.")

    concerns_app = typer.Typer(
        help="O que importa para mim (a régua dos meus sentimentos).", invoke_without_command=True
    )
    memory_app.add_typer(concerns_app, name="concerns")

    @concerns_app.callback()
    def concerns(ctx: typer.Context) -> None:
        """Lista as preocupações e os pesos (de 0 a 1). Subcomandos: show, set."""
        if ctx.invoked_subcommand is not None:
            return
        data = _open(console)
        try:
            rows = ConcernBook(data).ensure_defaults()
        finally:
            data.close()
        table = Table(header_style="bold")
        for column in ("Id", "Peso", "Ponto de partida", "O que é"):
            table.add_column(column, overflow="fold")
        for c in rows:
            table.add_row(c.id, f"{c.weight:.2f}", f"{c.baseline_weight:.2f}", c.name)
        console.print(table)
        voice.say(
            console,
            "Isso é o que importa para mim, uma escolha e não uma estimativa. Você muda um peso "
            "com `juniper memory concerns set <id> <0 a 1>`; sozinha eu só mexo muito devagar.",
        )

    @concerns_app.command("show")
    def concerns_show(
        concern_id: Annotated[str, typer.Argument(help="Id da preocupação.")],
    ) -> None:
        """Mostra uma preocupação e o histórico de mudanças, com o evento de cada uma."""
        data = _open(console)
        try:
            book = ConcernBook(data)
            book.ensure_defaults()
            concern = book.get(concern_id.strip())
        finally:
            data.close()
        if concern is None:
            voice.say(console, f"Não conheço a preocupação {concern_id}.", "red")
            raise typer.Exit(1)
        voice.say(console, f"{concern.name}: peso {concern.weight:.2f}")
        console.print(f"[dim]{concern.description}[/dim]")
        console.print(f"[dim]ponto de partida {concern.baseline_weight:.2f}[/dim]")
        if not concern.history:
            console.print("Nunca mudou.")
        for c in concern.history:
            who = "você" if c.source == "petrus" else "algoritmo de sonho"
            event = f" · evento {c.event_ref}" if c.event_ref else ""
            console.print(f"  - {_local(c.at)} · {c.delta:+.2f} · {who} · {c.reason}{event}")

    @concerns_app.command("set")
    def concerns_set(
        concern_id: Annotated[str, typer.Argument(help="Id da preocupação.")],
        weight: Annotated[float, typer.Argument(help="Novo peso, de 0 a 1.")],
        reason: Annotated[
            str, typer.Option("--reason", "-r", help="Por que mudou (fica no histórico).")
        ] = "",
    ) -> None:
        """Muda o peso de uma preocupação. Você pode mexer livremente; fica registrado."""
        data = _open(console)
        try:
            book = ConcernBook(data)
            book.ensure_defaults()
            try:
                concern = book.set_weight(concern_id.strip(), weight, reason)
            except ConcernError as exc:
                voice.say(console, str(exc), "red")
                raise typer.Exit(1) from None
        finally:
            data.close()
        voice.say(console, f"Anotado: {concern.name} agora pesa {concern.weight:.2f}.")

    affect_app = typer.Typer(
        help="Como eu estou: humor, sentimentos e mágoas.", invoke_without_command=True
    )
    memory_app.add_typer(affect_app, name="affect")

    @affect_app.callback()
    def affect(ctx: typer.Context) -> None:
        """Mostra o estado afetivo de agora e os sentimentos recentes. Subcomandos: show, clear."""
        if ctx.invoked_subcommand is not None:
            return
        data = _open(console)
        try:
            book = AffectBook(data)
            state = book.state()
            rows = sorted(data.affects.list(), key=lambda a: a.occurred_at, reverse=True)
            strengths = {a.id: book.strength(a) for a in rows}
            active = book.active
        finally:
            data.close()
        if not active:
            voice.say(
                console, "Os sentimentos estão desligados (memory.v2.affect.enabled / intensity)."
            )
            return
        voice.say(console, "Agora: " + (" ".join(state_lines(state)) or "tudo calmo."))
        if not rows:
            return
        table = Table(header_style="bold")
        for column in (
            "Id",
            "Quando",
            "Sentimento",
            "Origem",
            "Valência",
            "Registrada",
            "Agora",
            "Sobre",
            "Causa",
        ):
            table.add_column(column, overflow="fold")
        for a in rows[:20]:
            now = "desfeita" if a.resolved_at else f"{strengths[a.id]:.2f}"
            kind = f"{a.kind} (mágoa)" if a.persistence == "grievance" else a.kind
            table.add_row(
                a.id,
                _local(a.occurred_at),
                kind,
                a.origin,
                f"{a.valence:+.2f}",
                f"{a.intensity:.2f}",
                now,
                a.about,
                ", ".join(a.cause),
            )
        console.print(table)

    @affect_app.command("show")
    def affect_show(
        affect_id: Annotated[str, typer.Argument(help="Id do sentimento (coluna Id).")],
    ) -> None:
        """Rastreia a origem de um sentimento: a fala que o causou e o que ele atingiu."""
        data = _open(console)
        try:
            found = data.affects.get(affect_id.strip())
            if found is None:
                voice.say(console, f"Não achei o sentimento {affect_id}.", "red")
                raise typer.Exit(1)
            book = AffectBook(data)
            how = "reação na conversa" if found.origin == "conversa" else "nasceu no sonho"
            lines = [
                f"Sentimento: {found.kind}"
                + (" (mágoa)" if found.persistence == "grievance" else ""),
                f"Origem: {found.origin} ({how})",
                f"Quando: {_local(found.occurred_at)}",
                f"Valência {found.valence:+.2f}, registrada com intensidade {found.intensity:.2f},"
                f" agora {book.strength(found):.2f}" + (" (desfeita)" if found.resolved_at else ""),
                f"Sobre: {found.about}",
            ]
            lines += [_trace(data, ref) for ref in found.cause]
        finally:
            data.close()
        for line in lines:
            console.print(line, highlight=False, markup=False)

    @affect_app.command("clear")
    def affect_clear(
        yes: Annotated[
            bool, typer.Option("--yes", "-y", help="Não pergunta antes de apagar.")
        ] = False,
    ) -> None:
        """Apaga todos os sentimentos guardados (o humor volta ao neutro)."""
        if not yes and not typer.confirm(
            "Apagar todos os meus sentimentos guardados?", default=False
        ):
            voice.say(console, "Ok, não apaguei nada.")
            return
        data = _open(console)
        try:
            removed = AffectBook(data).forget_all()
        finally:
            data.close()
        voice.say(console, f"Pronto, esqueci {removed} sentimento(s).")

    mood_app = typer.Typer(
        help="O meu humor agora (ADR-030): ver, ou forçar por um tempo para sentir a diferença.",
        no_args_is_help=True,
    )
    app.add_typer(mood_app, name="mood")

    @mood_app.command("show")
    def mood_show() -> None:
        """Mostra o humor no espaço PAD, de onde ele parte e como ele soa agora."""
        data = _open(console)
        try:
            book = AffectBook(data)
            state = book.state()
            forced = book.forced()
            persona = data.persona.current()
        finally:
            data.close()
        point, shift, rest = state.point, state.shift, book.temper.rest
        console.print(
            f"Agora: prazer {point.p:+.2f} · ativação {point.a:+.2f} · dominância {point.d:+.2f}"
        )
        console.print(
            f"[dim]repouso {rest.p:+.2f} {rest.a:+.2f} {rest.d:+.2f} · deslocamento "
            f"{shift.p:+.2f} {shift.a:+.2f} {shift.d:+.2f}[/dim]"
        )
        if forced is not None and forced.resolved_at is not None:
            console.print(f"[yellow]Forçado até {_local(forced.resolved_at)}.[/yellow]")
        said = octant_words(shift) or "no meu normal"
        voice.say(console, f"Estou {said}.")
        for line in voice_lines(state, persona):
            console.print(f"  - {line}", highlight=False, markup=False)

    @mood_app.command("set")
    def mood_set(
        where: Annotated[str, typer.Argument(help="O humor: exuberante, relaxada, ansiosa...")],
        degree: Annotated[str, typer.Option("--grau", help="leve, medio ou forte.")] = "medio",
        hours: Annotated[
            float, typer.Option("--por", help="Por quantas horas (até 72).", min=0.1, max=72)
        ] = 2.0,
    ) -> None:
        """Força o meu humor por um tempo: um teste para você sentir como ele muda a minha fala.
        Fica registrado como um sentimento de origem "manual" e acaba sozinho."""
        name = where.strip().lower()
        if name not in OCTANTS.values():
            voice.say(console, f"Não conheço esse humor. Use um destes: {MOODS}.", "red")
            raise typer.Exit(1)
        if degree not in FORCE_DEGREES:
            voice.say(console, "O grau é leve, medio ou forte.", "red")
            raise typer.Exit(1)
        data = _open(console)
        try:
            affect = AffectBook(data).force(name, degree, hours)
            data.journal.save(
                JournalEntry(
                    "note",
                    f"O Petrus forçou o meu humor: {name} ({degree}) por {hours:g} h.",
                    data={"affect": affect.id},
                )
            )
        finally:
            data.close()
        voice.say(console, f"Pronto: estou {name} ({degree}) pelas próximas {hours:g} h.")

    @mood_app.command("clear")
    def mood_clear() -> None:
        """Encerra agora o humor forçado (o meu humor volta a ser o que eu sinto)."""
        data = _open(console)
        try:
            ended = AffectBook(data).release()
        finally:
            data.close()
        voice.say(
            console, "Voltei ao meu humor de verdade." if ended else "Não havia humor forçado."
        )

    persona_app = typer.Typer(
        help="A minha personalidade viva: ver, conferir o histórico e voltar atrás.",
        no_args_is_help=True,
    )
    app.add_typer(persona_app, name="persona")

    @persona_app.command("show")
    def persona_show() -> None:
        """Mostra os traços, o que me marcou ultimamente, a versão e a deriva."""
        data = _open(console)
        try:
            book = PersonaBook(data)
            state = book.ensure()
            warning = book.drift_warning(state)
        finally:
            data.close()
        table = Table(header_style="bold")
        for column in ("Traço", "Agora", "Ponto de partida", "Faixa"):
            table.add_column(column)
        for name, t in sorted(state.traits.items()):
            table.add_row(name, f"{t.value:.2f}", f"{t.baseline:.2f}", f"{t.min:.2f} a {t.max:.2f}")
        console.print(table)
        console.print(
            f"[dim]versão {state.version} · atualizada em {_local(state.updated_at)}[/dim]"
        )
        console.print(f"[dim]deriva (distância média ao jeito de sempre): {drift(state):.2f}[/dim]")
        for line in state.recent:
            console.print(f"  - {line}")
        if warning is not None:
            voice.say(
                console,
                f"Atenção: a deriva ({warning:.2f}) passou do limite. Se não for o que você "
                "quer, `juniper persona revert` volta a uma versão anterior.",
                "yellow",
            )
        said = " ".join(persona_lines(state)) or "o meu jeito de sempre."
        voice.say(console, f"Do jeito que eu me descrevo agora: {said}")

    @persona_app.command("history")
    def persona_history() -> None:
        """Lista as versões da personalidade e o evento que causou cada mudança."""
        data = _open(console)
        try:
            book = PersonaBook(data)
            current = book.ensure()
            versions = book.history()
        finally:
            data.close()
        table = Table(header_style="bold")
        for column in ("Versão", "Quando", "Trocada por", "Eventos que a causaram"):
            table.add_column(column, overflow="fold")
        table.add_row(
            f"{current.version} (atual)",
            _local(current.updated_at),
            "",
            ", ".join(current.changed_by),
        )
        for v in reversed(versions):
            table.add_row(
                str(v.state.version), _local(v.at), v.reason, ", ".join(v.state.changed_by)
            )
        console.print(table)
        voice.say(console, "Para voltar a uma versão: juniper persona revert --to <versão>.")

    @persona_app.command("revert")
    def persona_revert(
        to: Annotated[
            Optional[int],  # noqa: UP045
            typer.Option("--to", min=1, help="Versão para onde voltar (padrão: a anterior)."),
        ] = None,
        yes: Annotated[bool, typer.Option("--yes", "-y", help="Não pergunta antes.")] = False,
    ) -> None:
        """Volta a uma versão anterior como uma versão nova (o histórico não é apagado)."""
        data = _open(console)
        try:
            book = PersonaBook(data)
            current = book.ensure()
            target = current.version - 1 if to is None else to
            if not yes and not typer.confirm(
                f"Voltar a personalidade da versão {current.version} para a {target}?",
                default=False,
            ):
                voice.say(console, "Ok, não mudei nada.")
                return
            try:
                new = book.revert(to)
            except PersonaError as exc:
                voice.say(console, str(exc), "red")
                raise typer.Exit(1) from None
        finally:
            data.close()
        voice.say(
            console, f"Voltei ao jeito da versão {target}. Agora estou na versão {new.version}."
        )

    @memory_app.command("study-export")
    def study_export(
        output: Annotated[
            Optional[Path],  # noqa: UP045
            typer.Option("--output", "-o", help="Grava neste arquivo em vez de imprimir."),
        ] = None,
        vectors: Annotated[
            bool, typer.Option("--vectors", help="Inclui os vetores de embedding.")
        ] = False,
    ) -> None:
        """Exporta os temas de estudo e as notas em JSON (só leitura, não altera o banco)."""
        data = _open(console)
        try:
            payload = export_study(data, vectors)
        finally:
            data.close()
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if output is None:
            typer.echo(text)
            return
        output.write_text(text + "\n", encoding="utf-8")
        voice.say(
            console,
            f"{len(payload['interests'])} tema(s) e {len(payload['study_notes'])} nota(s) "
            f"exportados para {output}.",
        )

    @memory_app.command("v4-migrate")
    def v4_migrate(
        apply: Annotated[
            bool, typer.Option("--apply", help="Grava. Sem isto só mostra o que faria.")
        ] = False,
        drop_study: Annotated[
            bool,
            typer.Option(
                "--drop-study", help="Apaga temas e notas do estudo, depois de exportá-los."
            ),
        ] = False,
        export: Annotated[
            Path,
            typer.Option("--export-file", help="Onde a exportação do estudo é gravada e relida."),
        ] = Path("study-export.json"),
        yes: Annotated[bool, typer.Option("--yes", "-y", help="Não pergunta.")] = False,
    ) -> None:
        """Migra a memória para a V4 (categorias, gabarito aposentado). Sem --apply, só planeja."""
        data = _open(console)
        try:
            migration = migrate.plan(data)
            for line in migration.text():
                console.print(line)
            if drop_study and not apply:
                voice.say(console, "--drop-study só vale junto com --apply.", "red")
                raise typer.Exit(1)
            if not apply:
                voice.say(console, "Isto foi só o plano: nada foi gravado. Use --apply.")
                return
            if not yes and not typer.confirm("Gravar a migração?", default=False):
                voice.say(console, "Ok, não mudei nada.")
                return
            done = migrate.apply(data, migration, utcnow())
            voice.say(
                console,
                f"{done['categories']} categoria(s), {done['beliefs']} crença(s) categorizada(s), "
                f"{done['retired']} aposentada(s), {done['volatility']} com volatilidade.",
            )
            if drop_study:
                if not yes and not typer.confirm(
                    "Apagar os temas e as notas do estudo (a exportação fica no arquivo)?",
                    default=False,
                ):
                    voice.say(console, "Ok, o estudo ficou onde estava.")
                    return
                try:
                    gone = migrate.drop_study(data, export)
                except migrate.MigrationError as exc:
                    voice.say(console, str(exc), "red")
                    raise typer.Exit(1) from None
                voice.say(
                    console,
                    f"{gone['interests']} tema(s) e {gone['notes']} nota(s) apagados "
                    f"(exportação em {export}).",
                )
        finally:
            data.close()

    @memory_app.command("categories")
    def categories(
        layer: Annotated[
            Optional[str],  # noqa: UP045
            typer.Option("--camada", "-c", help="user, self ou world (padrão: as três)."),
        ] = None,
    ) -> None:
        """Mostra as categorias de cada camada: quantas crenças, valência e intensidade médias."""
        if layer is not None and layer not in LAYERS:
            voice.say(console, f"Camada inválida: {layer}. Use user, self ou world.", "red")
            raise typer.Exit(1)
        data = _open(console)
        try:
            overview = evolution.categories_overview(data)
        finally:
            data.close()
        shown = [layer] if layer else list(LAYERS)
        if not any(overview[name]["categories"] for name in shown):
            voice.say(console, "Ainda não há categorias: elas nascem quando o sonho forma crenças.")
            return
        for name in shown:
            info = overview[name]
            table = Table(title=f"{name} · {info['count']} de {info['cap']}", header_style="bold")
            for column in ("Categoria", "Crenças", "Valência", "Intensidade", "Estado"):
                table.add_column(column, overflow="fold")
            for row in info["categories"]:
                state = ", ".join(
                    x
                    for x in (
                        "provisória" if row["provisional"] else "",
                        "grande" if row["large"] else "",
                    )
                    if x
                )
                table.add_row(
                    row["name"],
                    str(row["beliefs"]),
                    f"{row['valence']:+.2f}",
                    f"{row['intensity']:.2f}",
                    state or "-",
                )
            console.print(table)
            if info["uncategorised"]:
                console.print(f"  {info['uncategorised']} crença(s) ainda sem categoria.")

    @memory_app.command("portrait")
    def portrait(
        layer: Annotated[
            str, typer.Argument(help="De quem: user (o Petrus) ou self (ela).")
        ] = "user",
        history: Annotated[
            bool, typer.Option("--historico", "-h", help="Mostra todas as versões.")
        ] = False,
    ) -> None:
        """Mostra o retrato atual (e, com --historico, as versões e o que mudou em cada uma)."""
        if layer not in ("user", "self"):
            voice.say(console, "Use user (o Petrus) ou self (ela).", "red")
            raise typer.Exit(1)
        data = _open(console)
        try:
            versions = evolution.portraits(data, layer, limit=0 if history else 1)
        finally:
            data.close()
        if not versions:
            voice.say(console, "Ainda não escrevi esse retrato: preciso de mais crenças.")
            return
        for item in versions:
            console.print(f"[bold]Versão {item['version']}[/bold] · {_local(item['at'])}")
            console.print(item["text"], markup=False, highlight=False)
            if item["changed"]:
                console.print(f"  O que mudou: {item['changed']}", markup=False, highlight=False)
            console.print()

    @memory_app.command("prompt")
    def prompt(
        words: Annotated[list[str], typer.Argument(help="A mensagem, como você a escreveria.")],
        previous: Annotated[
            Optional[str],  # noqa: UP045
            typer.Option("--anterior", help="A mensagem anterior (para respostas curtas)."),
        ] = None,
    ) -> None:
        """Mostra, bloco a bloco, o que a Memória V2 acrescenta ao prompt para uma mensagem.

        É o jeito de ver como os dados guardados (crenças, sentimentos, personalidade, interesses)
        viram texto que a Juniper lê. Não grava nada. Os fatos da memória v1 não entram aqui.
        """
        message = " ".join(words).strip()
        if not message:
            voice.say(console, 'Escreva a mensagem: juniper memory prompt "bom dia"', "red")
            raise typer.Exit(1)
        data = _open(console)
        try:
            from brain.memory.embeddings import open_embedding_provider
            from brain.memory.retrieval import estimate_tokens
            from brain.memory.v2.context import V2Context

            context = V2Context(data, open_embedding_provider())
            sections = asyncio.run(context.preview(message, previous))
        finally:
            data.close()
        if not sections:
            voice.say(
                console,
                "Nenhum bloco: para essa mensagem a V2 não acrescenta nada ao prompt "
                "(sem opinião que toque o assunto, personalidade ou estado a dizer).",
            )
            return
        total = 0
        for name, text in sections:
            tokens = estimate_tokens(text)
            total += tokens
            console.print(f"[bold]── {name} (~{tokens} tokens) ──[/bold]")
            console.print(text, markup=False, highlight=False)
            console.print()
        voice.say(
            console,
            f"A V2 acrescentaria {len(sections)} bloco(s), ~{total} tokens, antes da sua mensagem. "
            "Isso vem depois do núcleo da persona, do perfil e das memórias (v1).",
        )

    @memory_app.command("journal")
    def journal(
        days: Annotated[
            int, typer.Option("--days", "-d", min=1, max=365, help="Quantos dias mostrar.")
        ] = 7,
    ) -> None:
        """Mostra o diário da Juniper: o que mudou nas noites e o que ela estudou."""
        data = _open(console)
        try:
            since = (datetime.now(UTC) - timedelta(days=days)).astimezone(
                ZoneInfo(settings.agent.timezone)
            )
            entries = [
                e for e in data.journal.list(sort=[("at", 1)]) if e.day >= f"{since:%Y-%m-%d}"
            ]
        finally:
            data.close()
        if not entries:
            voice.say(console, f"O diário está vazio nos últimos {days} dia(s).")
            return
        current = ""
        for entry in entries:
            if entry.day != current:
                current = entry.day
                console.print(f"[bold]{current}[/bold]")
            console.print(f"  - [{entry.kind}] {entry.text}")
        voice.say(console, f"{len(entries)} anotação(ões) em {days} dia(s).")


def _confirmation(value: str) -> str:
    return {"confirmed": "confirmou isto", "denied": "negou isto"}.get(value, value)
