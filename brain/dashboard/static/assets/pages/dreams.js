import { api } from "/assets/api.js";
import { ago, append, badge, bar, card, clear, empty, h, signedBar, when } from "/assets/ui.js";

// What she evolved in each dream (T-245), in plain words; the technical side (phases, tokens,
// errors) is folded away in the detail. The account is rebuilt from the dream's time window, so
// what was deleted or refused is not in it (the exact journal is T-246).

const PER_PAGE = 10;
const view = { offset: 0 };
const journal = { days: 30, kind: "" };
const KIND = { dream: "sonho", study: "estudo", persona: "personalidade", note: "nota" };
const STATUS = { done: ["ok", ""], partial: ["parcial", "warn"], running: ["sonhando", "live"], failed: ["falhou", "warn"] };
const PHASE = { done: ["ok", ""], skipped: ["pulada", ""], error: ["erro", "warn"], budget: ["orçamento", "warn"] };
const TONE = { good: "", warn: "warn", info: "live" };
const VALENCE = { "-1": "muito negativa", "-0.5": "negativa", "0": "neutra", "0.5": "positiva", "1": "muito positiva" };
const TYPE = { fact: "fato", preference: "preferência", project: "projeto" };
const LAYER = { user: "sobre você", self: "sobre ela", world: "sobre o mundo" };
const DIRECTION = { "reforçada": ["reforçada", ""], enfraquecida: ["enfraquecida", "warn"], "aposentada": ["aposentada", "warn"], "substituída": ["substituída", "live"], revisada: ["revisada", "live"] };

function chip(label, active, onclick) {
  return h("button", { type: "button", class: `chip ${active ? "on" : ""}`.trim(), "aria-pressed": active ? "true" : "false", onclick, text: label });
}

function minutes(seconds) {
  if (seconds == null) return "—";
  return seconds < 90 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`;
}

function chips(summary) {
  return h("div", { class: "chips" }, ...summary.map((s) => badge(s.text, TONE[s.tone] ?? "")));
}

function statusBadges(r) {
  const [label, kind] = STATUS[r.status] || [r.status, ""];
  return [badge(label, kind), r.dry_run ? badge("ensaio", "live") : null];
}

// --- the list -------------------------------------------------------------------------------

function dreamCard(r) {
  let body;
  if (r.dry_run) body = h("p", { class: "muted", text: "Ensaio: nada foi gravado." });
  else if (r.status === "running") body = h("p", { class: "muted", text: "Sonhando agora…" });
  else if (r.summary?.length) body = chips(r.summary);
  else if (r.status === "failed") body = h("p", { class: "muted", text: "O sonho falhou antes de mudar alguma coisa." });
  else body = h("p", { class: "muted", text: "Nada de novo neste sonho." });
  return h("section", { class: "card run" },
    h("h2", {}, when(r.started_at), " ", ...statusBadges(r)),
    h("p", { class: "muted small", text: `${ago(r.started_at)} · ${minutes(r.seconds)} · ${r.sessions_read} conversa(s) lida(s)` }),
    body,
    r.error ? h("p", { class: "error small", text: r.error }) : null,
    h("p", {}, h("a", { class: "button", href: `#/sonhos/${encodeURIComponent(r.id)}`, text: "Ver detalhes ›" })),
  );
}

function diary() {
  const entries = h("div", {});
  const filters = h("div", {});
  const box = h("details", { class: "fold" }, h("summary", { text: "Diário das noites" }), filters, entries);

  async function draw() {
    const data = await api("/journal", { days: journal.days, kind: journal.kind, limit: 100 });
    const pick = (key, value) => async () => { journal[key] = value; await draw(); };
    append(clear(filters), [
      h("div", { class: "chips", role: "group", "aria-label": "Período" },
        ...[[7, "7 dias"], [30, "30 dias"], [90, "90 dias"]].map(([v, l]) => chip(l, journal.days === v, pick("days", v)))),
      h("div", { class: "chips", role: "group", "aria-label": "Tipo" },
        ...[["", "Tudo"], ["dream", "Sonhos"], ["persona", "Personalidade"]].map(([v, l]) => chip(l, journal.kind === v, pick("kind", v)))),
    ]);
    clear(entries);
    if (!data.items.length) entries.append(empty("Nada no diário nesse período."));
    for (const j of data.items) {
      entries.append(h("article", { class: "entry" },
        h("p", { class: "muted small" }, `${when(j.at)} `, badge(KIND[j.kind] || j.kind)),
        h("p", { class: "pre-line", text: j.text })));
    }
  }
  let loaded = false;
  box.addEventListener("toggle", () => { if (box.open && !loaded) { loaded = true; draw(); } });
  return box;
}

async function list() {
  const data = await api("/dreams", { limit: PER_PAGE, offset: view.offset });
  if (!data.items.length && view.offset > 0) {
    view.offset = 0;
    return list();
  }
  const cards = h("div", {});
  if (!data.items.length) cards.append(card("", empty("Ela ainda não sonhou. O primeiro sonho roda às 03:00, ou à mão com `juniper memory dream`.")));
  for (const r of data.items) cards.append(dreamCard(r));
  const go = (offset) => async () => { view.offset = Math.max(0, offset); window.dispatchEvent(new HashChangeEvent("hashchange")); };
  const pager = data.total > PER_PAGE
    ? h("div", { class: "pager" },
        h("button", { type: "button", class: "ghost", disabled: view.offset === 0, onclick: go(view.offset - PER_PAGE), text: "‹ Mais novos" }),
        h("span", { class: "muted small", text: `${view.offset + 1}–${Math.min(view.offset + PER_PAGE, data.total)} de ${data.total}` }),
        h("button", { type: "button", class: "ghost", disabled: view.offset + PER_PAGE >= data.total, onclick: go(view.offset + PER_PAGE), text: "Mais antigos ›" }))
    : null;
  return h("div", {}, h("h1", { text: "Sonhos" }),
    h("p", { class: "muted", text: "O que ela evoluiu em cada sonho. Abra um para ver exatamente o que mudou." }),
    cards, pager, h("h2", { class: "section-title", text: "Diário" }), diary());
}

// --- the detail -----------------------------------------------------------------------------

function section(title, block, render, note) {
  if (!block || !block.total) return null;
  const more = block.total > block.items.length ? h("p", { class: "muted small", text: `Mostrando ${block.items.length} de ${block.total}.` }) : null;
  return card(`${title} (${block.total})`, note ? h("p", { class: "muted small", text: note }) : null, h("ul", { class: "plain stack" }, ...block.items.map(render)), more);
}

const link = (href, text) => h("a", { href, text });

function factItem(f) {
  return h("li", {}, link(`#/memorias/${encodeURIComponent(f.id)}`, f.text), " ", badge(TYPE[f.type] || f.type));
}

function refinedItem(m) {
  const feelings = (m.sentimento || []).map((s) => `${s.kind} (${VALENCE[String(s.valence)] || s.valence})`).join(", ");
  return h("li", { class: "block-item" },
    h("p", {}, link(`#/memorias/${encodeURIComponent(m.id)}`, m.text), " ", badge(TYPE[m.type] || m.type)),
    m.from ? h("p", { class: "muted small" }, "Antes (bruta): ", link(`#/memorias/${encodeURIComponent(m.from.id)}`, m.from.text)) : null,
    m.contexto ? h("p", { class: "small" }, h("span", { class: "label", text: "Contexto: " }), m.contexto) : null,
    feelings ? h("p", { class: "small" }, h("span", { class: "label", text: "O que ela sentiu: " }), feelings) : null,
    m.como_eu_era?.jeito ? h("p", { class: "small" }, h("span", { class: "label", text: "Como ela era: " }), `${m.como_eu_era.jeito}${m.como_eu_era.versao ? ` (personalidade v${m.como_eu_era.versao})` : ""}`) : null,
    h("p", { class: "muted small", text: `relevância ${m.relevancia != null ? Number(m.relevancia).toFixed(2) : "—"}${Object.keys(m.links || {}).length ? ` · ligações: ${Object.entries(m.links).map(([k, n]) => `${n} ${k}`).join(", ")}` : ""}` }),
  );
}

function beliefAttrs(b) {
  return [
    badge(LAYER[b.layer] || b.layer, "live"),
    b.category ? badge(b.category) : null,
    b.depth ? badge(`nível ${b.depth}`, "live") : null,
    b.volatility ? badge(b.volatility, "live") : null,
  ];
}

function newBeliefItem(b) {
  return h("li", { class: "block-item" },
    h("p", {}, link(`#/crencas/${encodeURIComponent(b.id)}`, b.statement)),
    h("p", {}, ...beliefAttrs(b)),
    h("div", { class: "row" }, h("span", { class: "label", text: "Valência" }), signedBar(b.valence), h("span", { class: "muted small", text: `${VALENCE[String(b.valence)] || b.valence} · ${b.evidence} evidência(s)` })),
  );
}

function movedBeliefItem(b) {
  const [label, kind] = DIRECTION[b.direction] || [b.direction, ""];
  const sign = b.delta > 0 ? "+" : "";
  return h("li", { class: "block-item" },
    h("p", {}, link(`#/crencas/${encodeURIComponent(b.id)}`, b.statement)),
    h("p", {}, badge(label, kind), ...beliefAttrs(b)),
    h("div", { class: "row" }, h("span", { class: "label", text: "Certeza" }), bar(b.to),
      h("span", { class: "muted small", text: `${b.from != null ? `${Math.round(b.from * 100)}%` : "—"} → ${Math.round(b.to * 100)}% (${sign}${Math.round(b.delta * 100)} pontos)` })),
    b.causes.length ? h("p", { class: "muted small", text: `Por causa de: ${b.causes.map((c) => (c.count > 1 ? `${c.cause} ×${c.count}` : c.cause)).join(", ")}` }) : null,
  );
}

function affectItem(a) {
  return h("li", {},
    h("span", { class: "kind", text: a.kind }), a.grievance ? badge("mágoa", "warn") : null,
    signedBar(a.valence), h("span", { class: "muted small", text: `intensidade ${a.intensity.toFixed(2)} · sobre ${a.about === "user" ? "você" : a.about}` }));
}

function portraitItem(p) {
  const box = h("details", { class: "fold" },
    h("summary", {}, `Retrato ${p.layer === "user" ? "seu" : "dela"} · v${p.version}`, p.changed ? ` — ${p.changed}` : ""),
    h("p", { class: "pre-line", text: p.text }),
    h("p", { class: "muted small", text: `escrito a partir de ${p.basis} crença(s)` }));
  return h("li", {}, box);
}

function personaCard(p) {
  if (!p) return null;
  const traits = p.traits.length
    ? h("ul", { class: "plain" }, ...p.traits.map((t) => h("li", {},
        h("span", { class: "kind", text: t.name }),
        h("span", { class: "muted small", text: `${t.from.toFixed(2)} → ${t.to.toFixed(2)} (${t.delta > 0 ? "+" : ""}${t.delta.toFixed(2)})` }))))
    : h("p", { class: "muted", text: "Nenhum traço mexeu de forma que se note." });
  return card(`Personalidade${p.from_version ? ` (v${p.from_version} → v${p.to_version})` : ` (v${p.to_version})`}`,
    traits,
    p.baselines_moved ? h("p", { class: "muted small", text: `${p.baselines_moved} ponto(s) de partida amadureceram.` }) : null,
    p.marked.length ? h("div", {}, h("p", { class: "label", text: "O que marcou:" }), h("ul", { class: "plain" }, ...p.marked.map((m) => h("li", { text: m })))) : null,
  );
}

function concernItem(c) {
  return h("li", {}, h("span", { class: "kind", text: c.name }), badge(`${c.delta > 0 ? "+" : ""}${c.delta.toFixed(2)}`, c.delta > 0 ? "" : "warn"),
    h("span", { class: "muted small", text: `agora ${c.to.toFixed(2)} · ${c.reason}` }));
}

function journalItem(j) {
  return h("li", {}, h("article", { class: "entry" }, h("p", { class: "muted small" }, `${when(j.at)} `, badge(KIND[j.kind] || j.kind)), h("p", { class: "pre-line", text: j.text })));
}

function conversationItem(c) {
  return h("li", {}, link(`#/conversas/${encodeURIComponent(c.session_id)}`, c.session_id), h("span", { class: "muted small", text: ` · ${c.turns} turno(s) lido(s)` }));
}

function technical(r) {
  const biggest = r.tokens_used || 1;
  const phases = (r.phases || []).map((p) => {
    const [text, kind] = PHASE[p.status] || [p.status, ""];
    return h("li", { class: "phase" },
      h("span", { class: "kind", text: p.name }), badge(text, kind),
      h("span", { class: "muted small", text: `${p.changed ?? 0} mudança(s) · ${(p.tokens ?? 0).toLocaleString("pt-BR")} tokens` }),
      p.summary ? h("span", { class: "phase-summary", text: p.summary }) : null,
      p.error ? h("span", { class: "error small", text: p.error }) : null);
  });
  return h("details", { class: "fold" }, h("summary", { text: "Técnico: fases, tokens e erros" }),
    h("div", { class: "row" }, h("span", { class: "label", text: "Tokens" }), bar(Math.min(1, r.tokens_used / biggest)), h("span", { class: "muted small", text: r.tokens_used.toLocaleString("pt-BR") })),
    r.error ? h("p", { class: "error", text: r.error }) : null,
    h("ul", { class: "plain phases" }, ...phases));
}

async function detail(id) {
  const r = await api(`/dreams/${encodeURIComponent(id)}`);
  const c = r.changes;
  const head = card("",
    h("p", {}, when(r.started_at), " ", ...statusBadges(r)),
    h("p", { class: "muted small", text: `${ago(r.started_at)} · ${minutes(r.seconds)} · ${r.sessions_read} conversa(s) lida(s)` }),
    r.summary.length ? chips(r.summary) : h("p", { class: "muted", text: c.available ? "Nada de novo neste sonho." : c.reason }),
    r.error ? h("p", { class: "error small", text: r.error }) : null,
    c.available && c.source === "window"
      ? h("p", { class: "muted small", text: "Reconstruído pelo horário do sonho: o que foi apagado ou recusado nesta noite não aparece aqui." })
      : null,
    c.in_progress ? h("p", { class: "muted small", text: "O sonho ainda está rodando: a lista cresce enquanto ele grava." }) : null,
    c.available && !c.memory_layer ? h("p", { class: "muted small", text: "A memória de longo prazo está desligada: fatos e memórias refinadas não aparecem." }) : null,
  );
  const sections = c.available ? [
    section("Fatos novos", c.facts, factItem),
    section("Memórias refinadas", c.refined, refinedItem, "A lembrança que ela guardou de cada fato, e a bruta de onde veio."),
    section("Crenças novas", c.beliefs_new, newBeliefItem),
    section("Crenças que mudaram", c.beliefs_moved, movedBeliefItem, "Só o que mudou por evidência; o desbotar diário de todas as crenças não entra."),
    section("Sentimentos elaborados", c.affects, affectItem),
    section("Mágoas desfeitas", c.resolved, affectItem),
    section("Retratos", c.portraits, portraitItem),
    personaCard(c.persona),
    section("Preocupações ajustadas", c.concerns, concernItem),
    section("Diário daquela noite", c.journal, journalItem),
    section("Conversas lidas", c.conversations, conversationItem),
  ] : [];
  const empties = c.available ? [
    ["fatos novos", c.facts], ["memórias refinadas", c.refined], ["crenças novas", c.beliefs_new], ["crenças que mudaram", c.beliefs_moved],
    ["sentimentos", c.affects], ["retratos", c.portraits], ["preocupações", c.concerns],
  ].filter(([, b]) => !b.total).map(([name]) => name) : [];
  return h("div", {},
    h("p", {}, h("a", { href: "#/sonhos", text: "‹ Todos os sonhos" })),
    h("h1", { text: "Sonho" }),
    head,
    ...sections,
    empties.length ? h("p", { class: "muted small", text: `Sem mudanças em: ${empties.join(", ")}.` }) : null,
    technical(r));
}

export async function render(rest) {
  try {
    if (rest[0]) return await detail(rest[0]);
    return await list();
  } catch (error) {
    if (error.status === 503) return h("div", {}, h("h1", { text: "Sonhos" }), card("", empty(error.message)));
    throw error;
  }
}
