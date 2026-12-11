import { api, post } from "/assets/api.js";
import { dangerAction } from "/assets/actions.js";
import { lineChart } from "/assets/charts.js";
import { append, badge, bar, card, clear, empty, h, signedBar, when } from "/assets/ui.js";

// The beliefs, by layer and category (ADR-039, T-244): look, filter, and remove the shallow ones.
// The only writes are removals, and the server asks for the id (one) or the count (a batch).

const PER_PAGE = 12;
const MAX_BATCH = 50; // the server's ceiling for one removal
const LAYERS = [["user", "Sobre você"], ["self", "Sobre ela"], ["world", "Sobre o mundo"]];
const ORDERS = [["updated", "Mais recentes"], ["intensity", "Mais intensas"], ["confidence", "Mais certas"]];
const VALENCE = { "-1": "muito negativa", "-0.5": "negativa", "0": "neutra", "0.5": "positiva", "1": "muito positiva" };
const STATUS = { candidate: ["candidata", "live"], active: ["firme", ""], revised: ["revisada", ""], retired: ["aposentada", "warn"] };
const DEPTH = { 1: "observação", 2: "padrão", 3: "identidade" };
const VOLATILITY = { noticia: "notícia: envelhece rápido", atual: "atual", estavel: "estável" };

const view = { layer: "user", category: "", q: "", order: "updated", superficial: false, retired: false, offset: 0 };
const selected = new Map(); // id -> statement, so the confirmation can show what goes

function chip(label, active, onclick) {
  return h("button", { type: "button", class: `chip ${active ? "on" : ""}`.trim(), "aria-pressed": active ? "true" : "false", onclick, text: label });
}

function meter(label, fraction, text, node) {
  return h("div", { class: "row" }, h("span", { class: "label", text: label }), node || bar(fraction), h("span", { class: "muted small", text }));
}

function params(extra = {}) {
  return {
    layer: view.layer, category: view.category, q: view.q, order: view.order,
    superficial: view.superficial ? 1 : "", status: view.retired ? "" : "live", ...extra,
  };
}

function attributes(b) {
  const status = STATUS[b.status] || [b.status, ""];
  return [
    b.category ? badge(b.category) : badge("sem categoria", "warn"),
    badge(status[0], status[1]),
    b.depth ? badge(`nível ${b.depth}: ${DEPTH[b.depth] || ""}`.trim(), "live") : null,
    b.volatility ? badge(VOLATILITY[b.volatility] || b.volatility, "live") : null,
    b.superficial ? badge("superficial", "warn") : null,
  ];
}

function beliefCard(b, onChange) {
  const box = h("input", { type: "checkbox", "aria-label": `Selecionar: ${b.statement}` });
  box.checked = selected.has(b.id);
  box.addEventListener("change", () => {
    if (box.checked) {
      if (selected.size >= MAX_BATCH) { box.checked = false; return; }
      selected.set(b.id, b.statement);
    } else selected.delete(b.id);
    onChange();
  });
  return h("section", { class: `card belief${b.superficial ? " thin" : ""}` },
    h("label", { class: "belief-pick" }, box, h("span", { class: "muted small", text: "selecionar" })),
    h("h2", {}, h("a", { href: `#/crencas/${encodeURIComponent(b.id)}`, text: b.statement })),
    h("p", {}, ...attributes(b)),
    meter("Intensidade", b.intensity, b.intensity.toFixed(2)),
    meter("Certeza", b.confidence, `${Math.round(b.confidence * 100)}%${b.words ? ` · ${b.words}` : ""}`),
    meter("Valência", 0, VALENCE[String(b.valence)] || b.valence.toFixed(1), signedBar(b.valence)),
    h("p", { class: "muted small", text: `${b.evidence_for} a favor · ${b.evidence_against} contra · atualizada ${when(b.updated_at)}` }),
  );
}

function removal(refresh) {
  const holder = h("div", {});
  const ids = [...selected.keys()];
  const shown = [...selected.values()].slice(0, 6);
  const input = h("input", { type: "text", inputmode: "numeric", placeholder: String(ids.length), "aria-label": `Digite ${ids.length} para confirmar`, autocomplete: "off" });
  const error = h("p", { class: "error small", role: "alert", hidden: true });
  const form = h("form", { class: "confirm" },
    h("p", { text: `Vou apagar para sempre ${ids.length} crença(s):` }),
    h("ul", { class: "plain" }, ...shown.map((s) => h("li", { class: "small", text: s })), ids.length > shown.length ? h("li", { class: "muted small", text: `…e mais ${ids.length - shown.length}` }) : null),
    h("p", { class: "muted small", text: "Os fatos e as conversas continuam guardados. Se o assunto voltar, o sonho pode criar a crença de novo (começando fraca)." }),
    h("label", { text: `Digite «${ids.length}» para confirmar` }), input,
    h("button", { type: "submit", text: "Apagar crenças" }), error);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    try {
      await post("/memory/beliefs/forget-many", { ids: ids.join(","), confirm: input.value.trim() });
      selected.clear();
      await refresh();
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    }
  });
  holder.append(form);
  return holder;
}

async function list() {
  const holder = h("div", {});
  const search = h("input", { type: "search", placeholder: "buscar no texto da crença", value: view.q, "aria-label": "Buscar crenças" });

  async function draw() {
    const [summary, data] = await Promise.all([
      api("/beliefs/summary"),
      api("/beliefs", params({ limit: PER_PAGE, offset: view.offset })),
    ]);
    const layer = summary.layers[view.layer];
    if (view.category && !layer.categories.some((c) => c.name === view.category)) {
      view.category = ""; // the category emptied out (everything in it was removed)
      view.offset = 0;
      return draw();
    }
    if (!data.items.length && view.offset > 0) {
      view.offset = Math.max(0, (Math.ceil(data.total / PER_PAGE) - 1) * PER_PAGE);
      return draw();
    }
    const go = async (change) => { change(); selected.clear(); view.offset = 0; await draw(); };

    const tabs = h("div", { class: "chips", role: "group", "aria-label": "Camada" },
      ...LAYERS.map(([id, label]) => chip(`${label} (${summary.layers[id].total})`, view.layer === id, () => go(() => { view.layer = id; view.category = ""; }))));
    const categories = h("div", { class: "chips", role: "group", "aria-label": "Categoria" },
      chip(`Todas (${layer.total})`, !view.category, () => go(() => { view.category = ""; })),
      ...layer.categories.map((c) => chip(`${c.name} (${c.beliefs})`, view.category === c.name, () => go(() => { view.category = c.name; }))));
    const orderBox = h("select", { "aria-label": "Ordenar por" }, ...ORDERS.map(([v, l]) => h("option", { value: v, text: l })));
    orderBox.value = view.order;
    orderBox.addEventListener("change", () => go(() => { view.order = orderBox.value; }));
    const filters = h("div", { class: "chips" },
      chip(`Superficiais (${layer.superficial})`, view.superficial, () => go(() => { view.superficial = !view.superficial; })),
      chip("Incluir aposentadas", view.retired, () => go(() => { view.retired = !view.retired; })));
    const find = () => go(() => { view.q = search.value.trim(); });
    search.onchange = find;

    const bulk = h("div", { class: "selbar" });
    const drawBulk = () => {
      clear(bulk);
      const n = selected.size;
      append(bulk, [h("span", { class: "small", text: n ? `${n} selecionada(s)` : "Marque as crenças que quer apagar." }),
        h("button", { type: "button", class: "ghost", text: "Marcar as desta página", onclick: () => { for (const b of data.items) if (selected.size < MAX_BATCH) selected.set(b.id, b.statement); draw(); } }),
        h("button", { type: "button", class: "ghost", text: `Marcar todas do filtro (até ${MAX_BATCH})`, onclick: async () => {
          const all = await api("/beliefs", params({ limit: MAX_BATCH, offset: 0 }));
          selected.clear();
          for (const b of all.items) selected.set(b.id, b.statement);
          await draw();
        } }),
        n ? h("button", { type: "button", class: "ghost", text: "Limpar", onclick: () => { selected.clear(); draw(); } }) : null,
        n ? h("button", { type: "button", text: `Apagar selecionadas (${n})`, onclick: () => { clear(confirmBox).append(removal(draw)); } }) : null]);
    };
    const confirmBox = h("div", {});

    const cards = h("div", { class: "grid" });
    if (!data.items.length) {
      cards.append(empty(view.superficial
        ? "Nenhuma crença superficial nesta camada. Bom sinal: tudo aqui tem peso ou evidência."
        : "Nenhuma crença com esses filtros."));
    }
    for (const b of data.items) cards.append(beliefCard(b, drawBulk));
    drawBulk();

    const first = data.total ? view.offset + 1 : 0;
    const pager = data.total > PER_PAGE
      ? h("div", { class: "pager" },
          h("button", { type: "button", class: "ghost", disabled: view.offset === 0, onclick: async () => { view.offset = Math.max(0, view.offset - PER_PAGE); await draw(); }, text: "‹ Anteriores" }),
          h("span", { class: "muted small", text: `${first}–${Math.min(view.offset + PER_PAGE, data.total)} de ${data.total}` }),
          h("button", { type: "button", class: "ghost", disabled: view.offset + PER_PAGE >= data.total, onclick: async () => { view.offset += PER_PAGE; await draw(); }, text: "Seguintes ›" }))
      : null;

    const rule = summary.rule;
    append(clear(holder), [
      card("", tabs, categories, h("p", {}, search, " ", orderBox), filters,
        summary.vectors ? h("p", { class: "muted small", text: `Busca por significado: ${summary.vectors.with_vector} de ${summary.vectors.held} crença(s) mantida(s) têm vetor do modelo atual${summary.vectors.without_vector ? `; ${summary.vectors.without_vector} sem vetor` : ""}${summary.vectors.other_model ? `; ${summary.vectors.other_model} de outro modelo` : ""}. As que não têm vetor nunca aparecem na conversa.` }) : null,
        h("p", { class: "muted small", text: `Superficial: intensidade até ${rule.max_intensity.toFixed(2)}, até ${rule.max_evidence} evidência(s) a favor e sem a sua confirmação.${layer.uncategorised ? ` ${layer.uncategorised} crença(s) desta camada ainda sem categoria.` : ""}` })),
      bulk, confirmBox, cards, pager]);
  }

  await draw();
  return h("div", {}, h("h1", { text: "Crenças" }),
    h("p", { class: "muted", text: "O que ela acredita, por camada e categoria. Veja o peso de cada uma e apague as que forem superficiais." }), holder);
}

async function detail(id) {
  const b = await api(`/beliefs/${encodeURIComponent(id)}`);
  const evidence = h("ul", { class: "plain" }, ...b.evidence.map((e) => h("li", {},
    badge(e.side === "for" ? "a favor" : "contra", e.side === "for" ? "" : "warn"), h("span", { text: e.kind }),
    h("span", { class: "muted small", text: `${when(e.at)} · ${e.session_id ? `conversa ${e.session_id}` : e.domain || "sem conversa"}${e.turn != null ? ` turno ${e.turn}` : ""} · peso ${e.weight}` }))));
  const curve = b.history?.length > 1
    ? lineChart(b.history.map((p) => ({ at: p.at, value: p.confidence })), { min: 0, max: 1, label: "Certeza ao longo do tempo" })
    : empty("A curva aparece quando houver mais de um ponto.");
  return h("div", {},
    h("p", {}, h("a", { href: "#/crencas", text: "‹ Todas as crenças" })),
    h("h1", { text: b.statement }),
    card("", h("p", {}, ...attributes(b)),
      meter("Intensidade", b.intensity, b.intensity.toFixed(2)),
      meter("Certeza", b.confidence, `${Math.round(b.confidence * 100)}%${b.words ? ` · ${b.words}` : ""}`),
      meter("Valência", 0, VALENCE[String(b.valence)] || b.valence.toFixed(1), signedBar(b.valence)),
      h("p", { class: "muted small", text: `${b.id} · camada ${b.layer} · criada ${when(b.created_at)}${b.user_confirmed ? ` · você ${b.user_confirmed === "confirmed" ? "confirmou" : "negou"}` : ""}` })),
    card("Certeza ao longo do tempo", curve),
    card(`Evidências (${b.evidence.length})`, b.evidence.length ? evidence : empty("Sem evidências registradas.")),
    card("Ações", h("p", { class: "muted small", text: "Apagar tira a crença e a curva dela; os fatos e as conversas ficam. Se o assunto voltar, o sonho pode criá-la de novo, começando fraca." }),
      dangerAction("Apagar esta crença", b.id, `/memory/beliefs/${b.id}/forget`, () => { window.location.hash = "#/crencas"; })));
}

export async function render(rest) {
  try {
    if (rest[0]) return await detail(rest[0]);
    return await list();
  } catch (error) {
    if (error.status === 503) return h("div", {}, h("h1", { text: "Crenças" }), card("", empty(error.message)));
    throw error;
  }
}
