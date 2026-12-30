# Juniper v4 — Fonte da Verdade do Projeto

> **Propósito:** o estado atual do projeto, em uma página, para quem vai trabalhar nele (gente ou agente). Detalhes ficam nas notas ligadas: comece pelo [mapa da documentação](MAPA.md) e vá só ao que precisa.
> **Idioma:** documentação em PT-BR. Código, comentários, docstrings e logs em inglês. Mensagens ao usuário final em PT-BR.
> **Última atualização:** 2026-12-30 · **Branch:** `master` · **Repo:** https://github.com/petrusnog/juniper · **Autor:** Petrus Rennan (pnogueira)

---

## 1. Visão do Projeto

Juniper é um agente autônomo pessoal inspirado no J.A.R.V.I.S. Objetivos:

| Pilar | Descrição | Situação |
|---|---|---|
| Sempre disponível | Acessível de qualquer dispositivo | Pronto: cérebro numa VPS, clientes por WebSocket na rede privada ([Produção](pages/producao.md)) |
| Memória persistente | Lembra conversas, preferências e contexto de longo prazo | Pronto: sessão, longo prazo e Memória V2 ([Memória](pages/memoria.md)) |
| Voz natural | STT/TTS | Pronto no cérebro e no app ([Voz por áudio](pages/voz-audio.md)) |
| Age no mundo real | Agenda, música, git, abrir links no celular | Parcial: ver §2 (execução de shell e web ainda não existem) |
| Personalidade própria | Sarcástica, técnica, vibrante (`prompts/persona.core.md`) | Pronto, com personalidade viva na Memória V2 |
| Plugável | Nova capacidade = nova *tool*, sem tocar no core | Pronto ([Tools](pages/tools.md)) |

---

## 2. Estado Atual (2026-11-09)

Todas as épicas e tasks planejadas até aqui foram entregues e mergeadas em `master`, com a exceção do login com MFA (abaixo). As issues abertas no GitHub (#90 a #214) correspondem a trabalho já entregue cujo merge não as fechou; o estado verdadeiro é o desta tabela.

| Marco | O que existe | Issues | ADR | Documentação |
|---|---|---|---|---|
| Base do agente | Loop `Agent`/`Dispatcher`/`Session`, 4 tiers, confirmação na conversa (opcional desde o ADR-038), router com failover, relógio | T-011 a T-042 | 001, 002, 003, 006, 007, 009 | [Agente](pages/agente.md), [LLM](pages/llm.md) |
| Agenda Google | `list_events`, `create_event`, `update_event`, `delete_event`, agendas gerenciadas | T-022 | 008, 010 | [Agenda Google](pages/google-calendar.md) |
| Memória | Sessão retomável; longo prazo no MongoDB com embeddings locais (ONNX) e RAG; extração; perfil | Sprint 2 | 011 | [Memória](pages/memoria.md) |
| Servidor e protocolo | WebSocket único (`protocol_version` 1), sessões, memória, executor, voz; heartbeat e reconexão | Sprint 3 | 012 | [API WebSocket](pages/protocolo.md), [Servidor](pages/servidor.md) |
| Produção | Imagem Docker, compose dev/prod, rede privada, backup, deploy contínuo com rollback | Sprint 3 | 013 | [Produção](pages/producao.md) |
| Executor e `open_url` | Tools que rodam no dispositivo, com política de URL | Sprint 3 | 014 | [Executor](pages/executor.md) |
| Telegram | Bot por long polling, com a mesma conversa e as mesmas tools | Sprint 3 | 016 | [Telegram](pages/telegram.md) |
| Memória V2 | Crenças com certeza por evidência, sentimentos, interesses, personalidade viva, "sonho" noturno | #90 (T-099 a T-115) | 017 | [Memória V2](pages/memoria-v2.md) |
| Sonho evoluído | Memória refinada (fato e lembrança); o estudo progressivo, as notas e o `study add` foram removidos na T-236 (ADR-039) | #132 (T-119 a T-129) | 018, 019 | [Memória V2](pages/memoria-v2.md) |
| Memória V3 | Livre arbítrio na fala (ação protegida); humor PAD que toda mensagem empurra, bloco `<voz>` e `juniper mood set`; Big Five em 10 aspectos + ironia (traço = média dos estados, com maturação); crenças sobre o usuário, sobre si e sobre o mundo (erro de previsão, curva de confiança); conhecimento do modelo liberado desde a T-235, sem `<conhecimento>` nem `learn_topic` (ADR-039); busca na web (`SearchProvider` Tavily → SearXNG → DuckDuckGo, `web_search`, `web_fetch`, `learn_topic`); Sonho V2 (NREM, REM, poda, diário "Como mudei"); página Evolução do dashboard; teste de fundamento. **Verificado com modelos roteirizados; a web e o modelo reais não foram exercitados** | #258 (T-173 a T-186) | 029, 030, 031 | [Memória V3](pages/memoria-v3.md) |
| Dashboard | Painel web somente leitura (memória, afetos, pesquisa, ocorrências de vazamento com exportação em xlsx) na rede privada, com o visual de terminal do app e a marca animada (logo, nome e cursor piscando) | #159 (T-130 a T-137), #245, #246 | 020 | [Dashboard](pages/dashboard.md) |
| App mobile | React Native/Android: chat de texto, executor `open_url`, chat de voz contínuo, visual de terminal e a marca animada no topo | #178 (T-143 a T-147), #249 (T-171) | 022 (substitui o 015) | [App mobile](pages/mobile.md), [Ambiente mobile](pages/mobile-dev.md) |
| App desktop | Electron + TypeScript, só Windows: conexão e login (`safeStorage`), chat de texto, executor `open_url` e as tools de arquivo `fs_*` (listar, buscar por nome, ler, criar, mover, copiar, substituir, Lixeira) na pasta do usuário, com lista de bloqueio, caminho aprovado = caminho real e fronteira `PlatformRules`. Visual de terminal do dashboard e do mobile (cores idênticas, marca animada, chat com os balões do celular e lista de conversas). Chat de voz (controlador do mobile portado; microfone e alto-falante na janela). Atualização assinada e automática (quando ocioso): o cérebro serve `Juniper-Setup.exe` (`/desktop/update`) e o app confere tamanho, SHA-256 e a assinatura Authenticode antes de instalar. Do lado do cérebro: `fs_*` só de um desktop com a capacidade `fs`, conteúdo lido fora do log e contaminando a conversa. **Verificado no núcleo, nas tools contra disco real em Linux, com o corpus de caminhos do Windows numa sonda falsa e com dublês de áudio e de atualização; a janela do Electron, o microfone, o instalador, a assinatura e os testes de NTFS (job `windows-latest`) nunca rodaram.** | #280 a #288 (T-194 a T-202) | 033 (proposto) | [App desktop](pages/desktop.md) |
| Voz | TTS Google Chirp 3 HD, STT da Groq, VAD, trava de orçamento mensal, `voice.*` no protocolo; a fala do usuário fica registrada mesmo quando ele corta a resposta | #179 (T-148 a T-153), #243 (T-166) | 023 | [Voz por áudio](pages/voz-audio.md) |
| Música | YouTube Data API: busca, playlists, OAuth de dispositivo, gosto musical, `play_music` | #180 (T-154 a T-158) | 024 | [Música](pages/musica.md) |
| Metadocumentação | A Juniper responde sobre si mesma por busca BM25 local na documentação (`docs_search`) | PR #229 | 025 | [Metadocumentação](pages/metadocs.md) |
| Atualização do app | O cérebro serve o APK (`/app/update`, `/app/update/apk`, Bearer); o workflow «Mobile release» compila e publica; o app confere o SHA-256 e entrega ao Android. **Proposto; Kotlin e workflow nunca executados** | branch `feature/app-update` | 026 (proposto) | [App mobile](pages/mobile.md#atualizacao), [Clientes em produção](pages/clientes-producao.md#app-atualizar) |
| Auditoria de vazamentos | Detector amplo em modo sombra sobre o texto bruto e o entregue do LLM; registros no MongoDB (`leak_audit`, TTL 30 dias); `juniper vazamentos`; turno com vazamento de alta precisão fica fora da memória e do sonho; `/vazou` e «isso vazou» (voz) gravam um relato com as últimas 10 interações (`leak_reports`) | #239 (T-165), #244 (T-167) | — | [Auditoria de vazamentos](pages/vazamentos.md) |
| Usuários e credenciais | Usuário (`owner`/`tester`) e credencial `client_id`+`client_secret` por dispositivo, com o segredo visto uma vez e só o hash (HMAC com *pepper*) no MongoDB; espelho do dono para o banco fora do ar; `juniper users/login/logout`; página Usuários no dashboard (primeira escrita, com CSRF e confirmação); login do WebSocket, do dashboard, do Telegram (`/login`) e do app; revogação derruba a conexão. **Sem isolamento por usuário ainda** | branch `claude/blissful-knuth-xxtci9` | 027 | [Usuários e credenciais](pages/usuarios.md) |
| Dashboard V2 | Ocorrências de qualquer tipo (coleção `issues`, estado, gravidade, notas) e a tool `report_issue` (WRITE); ações do dono na memória (esquecer, peso, personalidade, sentimentos); tarefas em segundo plano (sonho e reindexação, uma por vez); leituras de logs, custos e saúde | branch `claude/dashboard-v2-features` | 028 | [Ocorrências e ações](pages/ocorrencias.md), [Dashboard](pages/dashboard.md) |
| Observabilidade V2 | Registro de atividade: cada evento do log técnico vira também um registro pesquisável no MongoDB (`activity`, TTL 90 dias) com a frase do que ela fez, data e hora em UTC-3, categoria, ação, desfecho, modelo, tokens, duração e o evento técnico original; textos como chave + parâmetros, traduzíveis por catálogos `.pot`/`.po` (`locale/`, `scripts/i18n.py`; só pt_BR hoje); tela **Auditoria** no dashboard (busca, filtros, resumo, linha do tempo por mensagem, planilha), `juniper atividade` e `/api/activity`. Os logs legados não mudaram. | #314 a #319 (T-219 a T-224) | 035 | [Registro de atividade e Auditoria](pages/atividade.md) |
| Título das conversas | Cada conversa ganha um título: rascunho com as primeiras palavras e, em segundo plano, o do modelo; o usuário renomeia e o dele nunca é trocado. Aparece e se renomeia no app, no desktop, no dashboard, no Telegram (`/conversas`, `/renomear`, `/retomar`) e no terminal (também `juniper conversas`/`renomear`). Protocolo: `session.rename`, `session.renamed`, `session.titled`, `title` em `SessionSummary` e `SessionState` (compatível, `protocol_version` 1). | #322 a #326 (T-225 a T-229) | 036 | [Título das conversas](pages/titulos.md) |
| Pediu, ela faz | A confirmação por tier deixa de ser o padrão: `WRITE` e `DESTRUCTIVE` executam na hora; a chave `agent.confirm_actions` (padrão `false`) devolve a pergunta; seguem `FORBIDDEN`, `precheck`, conteúdo de fora e leitura por outro canal; persona e descrições das tools mandam agir direto | T-232 (#334) | 038 | [Segurança](pages/seguranca.md#ainda-pergunta), [Agente](pages/agente.md#dispatcher) |
| Diário exato do sonho | Cada fase do sonho grava no `dream_run` o que fez (`changes`: tipo, id e operação) e o que recusou (`refused`: código e motivo), só ids e códigos, nunca texto; o ensaio devolve o que gravaria. A tela Sonhos passa a preferi-lo quando a T-245 estiver no `master` | #356 (T-246) | 017 | [Memória V2](pages/memoria-v2.md#diario-exato) |
| Serviços MCP | A Juniper é cliente MCP: cada aplicação declarada em `mcp.services` vira tools `<serviço>_<tool>`, com risco definido pelo dono, confirmação em toda escrita, e turnos de serviço privado fora do log, da memória e do sonho. **Proposto; verificado com um serviço real e modelos roteirizados, não com um modelo real nem em produção** | — | 041 | [Serviços MCP](pages/mcp.md) |
| Documentação | Livro de bolso em seis trilhas, ADRs, mapa gerado, busca local e grafo no Obsidian | PR #228 e seguintes | — | [Mapa](MAPA.md) |

**Tools registradas no código (34), além das que vêm de serviços MCP:** `list_events`, `create_event`, `update_event`, `delete_event` (agenda); `remember`, `update_profile`, `recall`, `forget` (memória); `music_search`, `play_music`, `music_playlists`, `music_playlist_create`, `music_playlist_add`, `music_feedback` (música); `open_url` (executor); `git_search`, `git_deploy` (git); `docs_search` (documentação); `report_issue` (ocorrências); `alarm_set`, `alarm_list`, `alarm_cancel` (despertador, ADR-040); `weather` (clima, Open-Meteo); `web_search`, `web_fetch` (web, só leitura, ADR-031 e ADR-039); `fs_list`, `fs_search`, `fs_read`, `fs_write`, `fs_mkdir`, `fs_move`, `fs_copy`, `fs_replace`, `fs_trash` (arquivos do desktop, ADR-033).

**Não implementado (decidido ou planejado, sem código):**

| Item | Situação |
|---|---|
| Login global com MFA (épica #177) | Só o desenho, no [ADR-021](decisions/ADR-021.md) e em [Login com MFA](pages/login.md). `brain/auth/` existe (usuários e credenciais, ADR-027), mas **não há TOTP**, sessões de MFA nem `auth.login` no protocolo. **A issue #177 não está resolvida** (diferente das demais). |
| Isolamento de dados por usuário | Registros novos devem levar `owner_id`, mas nenhuma leitura filtra por usuário: um `tester` vê o mesmo cérebro do dono (memória, conversas, agenda, música). Por isso `deployment.auth.allow_testers` vem `false`. Precisa de ADR próprio. |
| `run_shell`, `open_app` | A política existe ([ADR-006](decisions/ADR-006.md)), mas `brain/tools/{system,shell}.py` são stubs de 4 linhas. |
| Memória V4 (ADR-039) | **Decidida; em implementação (T-235 a T-243 entregues: modelo liberado, estudo removido, atributos da crença, categorias, sonho do Petrus com retrato versionado, escada do senso de si, sonho do mundo, Evolução V4 no dashboard e no CLI, página Crenças no dashboard com filtro por categoria, superficiais e remoção em lote (T-244), página Sonhos que mostra o que cada sonho evoluiu (resumo e detalhe reconstruídos pelo horário, T-245; o diário exato das fases é a T-246), migração `juniper memory v4-migrate`; ver [Memória V4](pages/memoria-v4.md)).** Tudo é crença (valência, intensidade, categorias que reaproveitam as existentes, retratos do Petrus e dela, escada do senso de si, mundo pelo sonho); sai o sistema de estudos e o modelo é liberado. Tasks T-235 a T-243 (a migração só roda a mando do Petrus); limiares a calibrar com o embedder e o modelo reais. |
| Memória V3: o que falta verificar | A busca e a leitura de páginas **reais** (Tavily, DuckDuckGo, SearXNG), o **contêiner do SearXNG**, o plano gratuito do Tavily, o comportamento do **modelo real** diante das ordens de tom e a medição do fundamento e da bajulação contra um modelo real. Tudo foi testado com modelos e provedores roteirizados ([Memória V3](pages/memoria-v3.md#limites)). Em aberto, do ADR-029: o que fazer se ela recusar uma reversão. |
| Desktop: verificação em Windows real (ADR-033) | Abrir a janela, o microfone e o alto-falante; rodar o job `windows-latest`; o workflow «Desktop release» só executou até a trava do certificado (um push sem certificado agora só pula) e precisa do certificado de assinatura (`WIN_CSC_LINK`, `WIN_CSC_KEY_PASSWORD`, variável `JUNIPER_PUBLISHER`). Sem o certificado o app instalado não se atualiza. |
| STT V2 ([ADR-034](decisions/ADR-034.md)) | **Proposta; só a medição (T-203) está entregue:** wake word «Juniper» no aparelho (livekit-wakeword), identidade por voz (só vozes conhecidas), transcrição com glossário e confiança, fim de fala melhor, arbitragem entre aparelhos e fala dentro do orçamento. Épica #292, tasks #293 a #305 (T-203 a T-215). **Entregue até agora:** a medição (T-203: `scripts/voice_eval.py` para WER/CER/termos e os eventos `latency` e `truncated` no log; [Avaliar a voz](pages/voz-avaliacao.md)); a linha de base com voz real ainda não foi medida (T-216, #308). **T-204:** o turno de voz leva o orçamento de fala (`voice.reply_budget_chars`) na nota de canal. **T-205:** glossário (`voice.stt.glossary`, nomes dos usuários) como `prompt` do Whisper e confiança da transcrição, mas só com `voice.stt.contextual` ligado (padrão desligado, até a Groq aceitar a requisição); medição do ganho depende da T-216. **T-218:** a Juniper cuida do próprio vocabulário (`glossary_add`, `glossary_remove`, `glossary_list`; silenciosas, travadas depois de ler a web ou um arquivo) e `juniper voice glossary`. **T-206:** correção restrita ao glossário (`voice.stt.correct_terms`), `original` em `voice.transcript` e pedido de repetição com confiança muito baixa. **T-208:** `voice.playback` (o aparelho avisa quando a voz dela começa e termina de tocar) na trava de eco; o Kotlin dessa mudança nunca foi compilado. |
| Iniciativa e scheduler de proatividade | Roadmap (§10). |
| Despertador «Good Morning, Juniper» ([ADR-040](decisions/ADR-040.md), [Despertador](pages/despertador.md)) | **Proposto; épica #375; implementado, verificado só no cérebro e em Jest.** **Entregue (T-251):** a recorrência no cérebro (coleção `alarms`, tools `alarm_set`/`alarm_list`/`alarm_cancel`) e as mensagens `alarm.*` do protocolo, com o envio do agendamento ao aparelho. **T-252:** tool `weather` (Open-Meteo) e a posição do aparelho, só em memória. **T-253:** o pacote (música pelo gosto e frases pelo humor, `brain/alarm/`, preparado `alarm.prepare_lead_hours` antes). **T-254:** o bloco da manhã (`alarm.dismissed` → `alarm.briefing`, tópicos registráveis: saudação, dia, clima, notícias). **T-255:** o app (`mobile/src/alarm/`, tela de alarme, módulo e serviço Kotlin `alarm/`); **o Kotlin nunca foi compilado nem rodou num aparelho** (só a lógica em Jest). **T-256:** página [Despertador](pages/despertador.md) com o roteiro de aceite. **Falta:** compilar e passar o roteiro no aparelho (autoplay com a tela de alarme na frente, foco de áudio, fabricantes, Android 14+) e liberar a Open-Meteo na saída da produção; só então o ADR-040 vira aceito. |
| Auto-atualização do app (ADR-026) | Há código e testes (servidor, Jest), mas **não verificado**: o módulo Kotlin nunca foi compilado nem rodado num aparelho; o workflow «Mobile release» nunca rodou (primeiro disparo é manual; pode precisar de ajustes de licenças/NDK do Android SDK); a dispensa da confirmação do Android 12+ nas atualizações seguintes é comportamento do sistema, não confirmado. O app instalado hoje precisa de um APK novo instalado à mão uma vez. |

---

## 3. Stack

- **Python ≥ 3.11** (CI e imagem de produção em 3.12), venv em `.venv/`. Ambiente de desenvolvimento: Linux/WSL, ZSH, ou Docker ([Ambiente Docker](pages/dev-docker.md)).
- **Runtime:** `httpx`, `pydantic` v2, `pydantic-settings`, `pyyaml`, `python-dotenv`, `rich`, `typer`, `groq`, `websockets>=14`, `python-telegram-bot` 21–22, `pymongo`, `numpy`, `onnxruntime` + `tokenizers<1` (embeddings locais; a 1.0 quebra o embedder), `mcp` (serviços externos), `google-api-python-client` + `google-auth`.
- **Dev:** `pytest`, `pytest-asyncio` (modo `auto`), `mongomock`, `ruff`, `mypy`. Cerca de 3 mil testes (`pytest -m "not integration"`); os de integração dependem de MongoDB/modelos e ficam fora do CI.
- **LLM** ([ADR-009](decisions/ADR-009.md)): **DeepInfra** (principal, API compatível com a da OpenAI), **Groq** (segunda opção, `openai/gpt-oss-120b`), **Ollama** (reserva local, prompt compacto). Failover pela ordem de `llm.priority`.
- **Dados:** MongoDB (sessões, memória, Memória V2); o token OAuth da música (`music.oauth_file`, modo 600) e o token do servidor ficam em arquivos fora do git.
- **Voz:** Google Cloud TTS (Chirp 3 HD), STT da Groq, VAD no servidor. **Música:** YouTube Data API.
- **App:** React Native (Android) em `mobile/`, TypeScript, tipos gerados do `docs/protocol/schema.json`.
- **Produção:** VPS com Docker Compose (`brain`, `mongo`, `telegram` opcional), acesso só pela rede privada (Tailscale), imagem no registro de contêineres, deploy contínuo no merge em `master`.
- **CI** (`.github/workflows`): `tests.yml` (pytest, 3.12), `docker.yml` (build da imagem quando ela muda), `docs.yml` (publica o livro de bolso no GitHub Pages), `mobile.yml`, `deploy.yml`.

---

## 4. Arquitetura

### 4.1 Princípios inegociáveis
1. **`core/` ↔ `clients/` separados.** O core é agnóstico de transporte e **nunca importa de `clients/`**. Clientes são finos: capturam entrada, exibem saída, sem lógica de agente nem acesso ao MongoDB.
2. **Providers intercambiáveis.** O agente fala com `LLMProvider`, nunca com um provider concreto.
3. **Tools são plugins.** Cada tool declara seu schema e se auto-registra. Tool nova = arquivo novo em `brain/tools/`. Tool que roda no dispositivo tem `locality = EXECUTOR`; o cliente revalida tudo ([ADR-014](decisions/ADR-014.md)).
4. **Confirmação é conversa, onde existe** ([ADR-010](decisions/ADR-010.md), [ADR-038](decisions/ADR-038.md)): o padrão é «pediu, ela faz» (`agent.confirm_actions: false`); quando há pergunta (chave ligada, conteúdo lido de fora, leitura de arquivo por outro canal), ela é interpretada por `consent.py`, nunca pelo LLM nem pelo cliente, e não sobrevive a retomada, queda ou troca de conexão.
5. **Um só ponto de config.** Nenhum módulo lê `os.environ`, YAML ou `.env` diretamente: tudo via `from brain.config import settings`.
6. **Protocolo versionado** ([ADR-012](decisions/ADR-012.md)): mudança compatível não muda `protocol_version`; o `docs/protocol/schema.json` gerado tem de estar em dia.
7. **Segredos** só em `.env`, GitHub Secrets ou arquivos montados; nunca em código, imagem ou log.
8. **Falhas esperadas viram resultado tipado** (`ToolResult(success=False)`, `error` do protocolo), nunca exceção que derruba a conexão.

### 4.2 Fluxo de uma mensagem
```
cliente (CLI | Telegram | app | dashboard) ──WebSocket──► servidor ──► core/agent.py ──► llm/router.py ──► DeepInfra | Groq | Ollama
                                                                         │  ▲
                                          memória e docs (contexto)      │  │ ToolResult
                                                                         ▼  │
                                                   core/dispatcher.py → tools/registry.py → Tool.run() (cérebro ou executor)
```
Loop agentic: **decide → chama tool → reavalia**, limitado por `agent.max_iterations` (padrão 5). Antes de chamar o LLM entram, só naquele turno, as memórias relevantes e, em pergunta sobre ela mesma, trechos da documentação ([Metadocumentação](pages/metadocs.md)). Visão em camadas: [Arquitetura](pages/architecture.md).

### 4.3 Deployment ([ADR-007](decisions/ADR-007.md), [ADR-013](decisions/ADR-013.md))
Cérebro único e sempre vivo (VPS); clientes e executores múltiplos conectados por WebSocket dentro da rede privada. **Nenhuma porta pública**; deploy nunca apaga volumes. Modos: `local` (cérebro no terminal) e `server`. O tutorial completo está em [Produção](pages/producao.md).

### 4.4 Segurança ([ADR-006](decisions/ADR-006.md))
| Tier | Comportamento | Exemplos |
|---|---|---|
| `READ` | Auto-executa, loga | `list_events`, `recall`, `docs_search` |
| `WRITE` | Executa na hora; com `agent.confirm_actions` ligada, confirmação na conversa ("Posso...?" / "sim") | `create_event`, `remember`, `open_url` |
| `DESTRUCTIVE` | Executa na hora; com a chave ligada, confirmação + aviso de irreversibilidade | `delete_event`, `forget` |
| `FORBIDDEN` | Bloqueio duro, nunca executa | `rm -rf /`, `mkfs`, `dd` |

Tool sem classificação = **WRITE**. O tier, sozinho, não pergunta mais ([ADR-038](decisions/ADR-038.md)); com `agent.confirm_actions: false` (padrão) continuam por design, independentes da chave: `FORBIDDEN`, o `precheck` da tool, a confirmação depois de ler conteúdo de fora (arquivo ou web: as tools que levariam o texto adiante perguntam, as que gravam memória ou glossário recusam), a leitura de arquivo pedida por outro canal (nomeia o aparelho e pergunta), o limite de 5 chamadas de arquivo por mensagem, e a validação de schema, a política de URL e a lista de bloqueio nos executores. Conteúdo vindo da web, de memórias e da documentação é **dado, nunca instrução** (mitigação de prompt injection). Segredos nunca são gravados na memória (`secretfilter`) nem saem em trechos da documentação.

---

## 5. Estrutura do Repositório

```
juniper/
├── brain/
│   ├── config.py · eventlog.py · trace.py · scheduler.py · ...   # config única, logs, diário, agendador
│   ├── activity/   model · catalog · recorder                  (ADR-035: registro de atividade)
│   ├── i18n/       leitor de .po, plural, render                (ADR-035; catálogos em locale/)
│   ├── core/       agent · dispatcher · session · consent · persona · clock · resume · style
│   ├── llm/        base · types · router · deepinfra/groq/ollama_provider · compact
│   ├── tools/      base · registry · google_calendar · memory · music · open_url · juniper_cmds · docs · url_policy
│   ├── memory/     session · longterm · embeddings · retrieval · extraction · profile · secretfilter · v2/ (Memória V2)
│   ├── clients/    cli · server · chat · protocol · remote · telegram · executors · voice_session · app_update (ADR-026) · *_cli
│   ├── voice/      tts · stt · vad · budget · services · evaluation   (ADR-023, ADR-034)
│   ├── music/      youtube · oauth · quota · taste           (ADR-024)
│   ├── auth/       credentials · service · store · limiter   (ADR-027)
│   ├── dashboard/  api · routes · server · admin · actions · jobs · ops · static/   (ADR-020, 027, 028)
│   └── metadocs/   index · detect · context                   (ADR-025)
├── mobile/         app React Native (Android); update/ = auto-atualização (ADR-026)
├── .github/workflows/   tests · docker · docs · deploy · mobile · mobile-release (ADR-026)
├── prompts/        persona.core.md · persona.core.compact.md
├── docker/ · Dockerfile · docker-compose{,.dev,.prod}.yml · config.yaml.example
├── locale/         juniper.pot · <idioma>/LC_MESSAGES/juniper.po (ADR-035)
├── scripts/        i18n · build_docs · docs_search · deploy · install · healthcheck · backup/restore · export_protocol_schema · publish_app (ADR-026)
├── shell/          wrapper legado (gitgrep, deployfeature)
├── docs/           JUNIPER.md (este) · MAPA.md · pages/ · decisions/ · protocol/ · html/ (gerado)
└── tests/
```

---

## 6. Configuração ([ADR-003](decisions/ADR-003.md))

- `config.yaml` = preferências; `.env` = segredos. **Precedência:** args do construtor > ENV > `.env` > YAML > defaults.
- Prefixo `JUNIPER_`, aninhamento com `__`: `JUNIPER_LLM__OLLAMA__URL` → `llm.ollama.url`.
- Localização do YAML: `JUNIPER_CONFIG_PATH` → `~/.juniper/config.yaml` → `./config.yaml`.
- Blocos de primeiro nível: `llm`, `agent`, `deployment`, `tools`, `google`, `music`, `voice`, `memory`, `trace`, `logging`, `telegram`, `dashboard`, `metadocs`.
- A lista completa de opções, com padrão e efeito, está em [Configuração](pages/configuracao.md) (o teste de docs falha se uma opção ficar sem documentação). Modelo de exemplo: `config.yaml.example`.

**Para adicionar uma opção:** criar/alterar o submodelo pydantic em `brain/config.py`, atualizar `config.yaml.example` e a página de Configuração, e adicionar teste em `tests/test_config.py`.

---

## 7. Convenções de Código

- **Tipos estritos:** `mypy --strict`. `from __future__ import annotations` nos módulos.
- **Formatação/lint:** ruff, `line-length = 100`, regras `E F I N W UP B C4 SIM`.
- **Estilo:** pragmático — priorize o que funciona; sem abstração especulativa.
- **Docstrings:** estilo Google, em inglês. **Nomes:** `snake_case`, `PascalCase`, `UPPER_CASE`.
- **Async:** I/O de LLM e tools é `async`. Testes async sem decorator (modo `auto`).
- **Commits:** `T-0xx: descrição` (PR `T-0xx: ...` com `Closes #N`); veja `CONTRIBUTING.md`. Merge por *squash*.
- **Testes:** nenhum depende de rede, de chave real ou de Ollama rodando — use mocks (`httpx.MockTransport`, fakes).
- **Segredos:** nunca logar nem imprimir chaves.

### Definition of Done (toda task)
1. Critérios de aceite da issue atendidos.
2. `pytest -m "not integration"`, `ruff check` e `mypy` passam.
3. Testes novos cobrindo caminho feliz e erros.
4. Documentação atualizada: mexeu em `docs/pages` ou `docs/decisions`? Rode `python scripts/build_docs.py` (regenera o HTML e o mapa). Decisão arquitetural nova = ADR novo.
5. **Fechar a issue:** o PR leva `Closes #N` no corpo; confira depois do merge que ela fechou.

---

## 8. Decisões (ADRs)

O texto de cada ADR está em `decisions/`; o índice por assunto e as páginas que o citam estão no [mapa](MAPA.md#decisões-adr). Os ADRs já mergeados valem como aprovados (o merge é a aprovação, como diz o próprio texto), mesmo os que ainda trazem "Proposto" no cabeçalho.

| ADR | Decisão |
|---|---|
| [001](decisions/ADR-001.md) | Interação em PT-BR; código/logs em inglês; providers com prioridade configurável. |
| [002](decisions/ADR-002.md) | Tools no formato OpenAI Function Calling; auto-registro por `@register_tool`; retorno `ToolResult`. |
| [003](decisions/ADR-003.md) | Config: YAML + `.env` + ENV com prefixo `JUNIPER_`. |
| [006](decisions/ADR-006.md) | Segurança em 4 tiers; default WRITE; web = dado. |
| [007](decisions/ADR-007.md) | Cliente-servidor single-user; cérebro em VPS; rede privada; executores por WebSocket. |
| [008](decisions/ADR-008.md) | Google Calendar via conta de serviço; relógio e fuso no prompt. |
| [009](decisions/ADR-009.md) | DeepInfra como provider principal; failover `deepinfra → groq → ollama`. |
| [010](decisions/ADR-010.md) | Gerência completa da agenda do usuário; confirmação na conversa interpretada pelo sistema (`consent.py`). |
| [011](decisions/ADR-011.md) | Memória em duas camadas (sessão e longo prazo com RAG); memória só substituída, nunca editada; segredos nunca gravados. |
| [012](decisions/ADR-012.md) | Protocolo cliente ↔ cérebro: um WebSocket por cliente, `protocol_version`, chat em stream, erros tipados, heartbeat. |
| [013](decisions/ADR-013.md) | Deploy e produção: Docker, nenhuma porta pública, backup, deploy contínuo que nunca apaga volumes. |
| [014](decisions/ADR-014.md) | Executor do dispositivo e `open_url`; o cliente revalida tier e política. |
| [015](decisions/ADR-015.md) | Cliente desktop em Electron — **substituído** pelo ADR-022. |
| [016](decisions/ADR-016.md) | Bot do Telegram como cliente de mensageria. |
| [017](decisions/ADR-017.md) | Memória V2: crenças, sentimentos, interesses, personalidade viva e o "sonho". |
| [018](decisions/ADR-018.md) | Memória refinada: fato e lembrança. |
| [019](decisions/ADR-019.md) | Conhecimento próprio: estudo progressivo e notas. |
| [020](decisions/ADR-020.md) | Dashboard web somente leitura na rede privada (a exceção, usuários e credenciais, é do ADR-027). |
| [021](decisions/ADR-021.md) | Login global com MFA (TOTP) — **desenho, ainda não implementado**. |
| [022](decisions/ADR-022.md) | App mobile em React Native (Android); substitui o desktop. |
| [023](decisions/ADR-023.md) | Voz: Chirp 3 HD, STT, trava de orçamento e áudio no protocolo. |
| [024](decisions/ADR-024.md) | Música: YouTube Data API, playlists e gosto musical. |
| [025](decisions/ADR-025.md) | Metadocumentação: busca estatística local e contexto automático. |
| [026](decisions/ADR-026.md) | Auto-atualização do app Android: o cérebro serve o APK, o CI publica (proposto). |
| [027](decisions/ADR-027.md) | Usuários e credenciais `client_id`/`client_secret` (segredo visto uma vez, só o hash no MongoDB, espelho do dono em arquivo); vale para todos os clientes, menos SSH. |
| [028](decisions/ADR-028.md) | Ações do dono no dashboard (ocorrências, memória, tarefas) com as defesas do ADR-027; leituras de logs, custos e saúde. |
| [029](decisions/ADR-029.md) | Livre arbítrio: expressão livre (opina sobre tudo, discorda, fala de si), ação protegida (tiers e confirmação intocados) (aceito). |
| [030](decisions/ADR-030.md) | Memória V3: emoção PAD, humor ALMA, Big Five em 10 aspectos + ironia, traço como média dos estados, bloco de voz, crenças sobre si e o mundo, sonho V2 (aceito). |
| [031](decisions/ADR-031.md) | Conhecimento fundamentado: a memória fala, a web ensina; `SearchProvider` (Tavily → SearXNG → DuckDuckGo), `web_search`, `web_fetch`, `learn_topic` (aceito). |
| [032](decisions/ADR-032.md) | (revertido pela T-230) Lembretes pessoais: coleção `reminders` por dono, recibos por canal, aviso no horário escolhido (job a cada minuto) e envio direto do brain ao Telegram como exceção ao ADR-016 (aceito). |
| [033](decisions/ADR-033.md) | App desktop (Electron, Windows) como cliente fino e executor: `open_url` e tools `fs_*` na home inteira, com lista de bloqueio, caminhos canônicos e Lixeira (proposto). |
| [034](decisions/ADR-034.md) | STT V2: wake word «Juniper» local (livekit-wakeword), identidade por voz no cérebro (só vozes conhecidas; não é autenticação), transcrição com glossário e correção restrita, VAD e fim de turno, arbitragem entre aparelhos, fala dentro do orçamento (proposto). |
| [035](decisions/ADR-035.md) | Observabilidade V2: registro de atividade no MongoDB (uma frase por ação, `ts` UTC e `ts_local` UTC-3), texto como chave + parâmetros com catálogos `.po` lidos direto, busca por data, termo, modelo, ação e desfecho, gravação em thread (aceito). |
| [036](decisions/ADR-036.md) | Título das conversas: campo da sessão (`draft`, `auto`, `user`), rascunho na hora e título do modelo em segundo plano, o do usuário é intocável, mensagens novas e compatíveis no protocolo, comandos de texto para o Telegram e o terminal (aceito). |
| [038](decisions/ADR-038.md) | Pediu, ela faz: a confirmação por tier deixa de ser o padrão; chave `agent.confirm_actions`; substitui em parte o 006 e o 010 (aceito). |
| [039](decisions/ADR-039.md) | Memória V4: tudo é crença (valência, intensidade, categorias que reaproveitam as existentes, retratos versionados, escada do senso de si, mundo pelo sonho); remove o estudo e libera o modelo; substitui o ADR-019 e parte dos ADRs 030 e 031 (aceito). |
| [040](decisions/ADR-040.md) | Good Morning, Juniper: despertador disparado pelo relógio do aparelho, recorrência no cérebro, pacote (música e frases no tom do humor) preparado antes, bloco da manhã em tópicos registráveis, clima pela Open-Meteo, notícias pela `web_search`, localização do aparelho (proposto). |
| [041](decisions/ADR-041.md) | Outras aplicações por MCP: a Juniper como cliente; risco definido pelo dono, escrita sempre com confirmação, dados de serviço privado fora de logs, memória e sonho (proposto). |

---

## 9. Como Consultar e Trabalhar

- **Ler a documentação:** mapa → `python scripts/docs_search.py "pergunta"` → só a seção (`Read` com `offset`). Convenções de escrita e de links: seção "Escrever na documentação" do `CLAUDE.md` da raiz.
- **Fluxo:** toda task nasce de uma issue `[T-0xx]`; branch `feature/T0xx` a partir de `master`; PR com `Closes #N` ([Como contribuir](pages/contribuindo.md)).
- **Antes de começar uma task com decisões em aberto, pergunte ao responsável:** ele quer participar das decisões de design com trade-offs reais.

---

## 10. Roadmap

Os sprints 1 a 5 (agente, memória, servidor e produção, voz, executores e app) estão entregues. O que resta:

| Foco | Situação |
|---|---|
| Corpo nas escritas do dashboard | Hoje os `POST` levam tudo na *query* (textos longos não cabem). Aceitar corpo exige trocar o transporte (a `websockets` em `process_request`, ADR-020): task própria, com ADR e revisão de segurança. Destrava também o `study add`. |
| Login com MFA (épica #177, ADR-021) | Desenhado; falta o TOTP, as sessões de MFA, o `auth.login` no protocolo e o código nas telas (o `brain/auth/` e o `/login` do Telegram já existem, para `client_id`/`client_secret`). Nada liga o MFA por padrão. |
| Isolamento por usuário (depois do ADR-027) | Filtrar leituras e escritas por `owner_id`; só então liberar `tester` de verdade (beta). |
| `study add` no dashboard | Fora: o texto de estudo não cabe na *query* dos `POST` (o servidor HTTP do dashboard não lê corpo). Continua na CLI. |
| Calibrar a Memória V3 | Os valores novos (`alpha`, `max_step`, `max_band`, `maturation`, meia-vida do humor, tetos por hora da conversa, validade das notas da web, `rem_relief`) são pontos de partida **[a calibrar]** com uso real; ligar o Tavily (chave no `.env`) e conferir o plano gratuito. |
| Validar o desktop no Windows (ADR-033) | Abrir o app num Windows real, conectar ao cérebro, conferir a CI `windows-latest` e o roteiro de aceite (texto, voz, arquivos, atualização); obter o certificado de assinatura e disparar o «Desktop release» à mão. |
| Tools de sistema (`run_shell`, `open_app`) | Política pronta (ADR-006); implementação pendente. |
| STT V2 ([ADR-034](decisions/ADR-034.md)) | Proposta, com issues (épica #292; #293 a #305, T-203 a T-215; a T-203, a medição, está entregue): linha de base, fala dentro do orçamento, transcrição com contexto, VAD, wake word «Juniper» (livekit-wakeword; substitui o plano com openWakeWord), identidade por voz. Hoje: abrir a voz por toque (`juniper://voz`). |
| Iniciativa e scheduler (proatividade supervisionada) | Existe o agendador do sonho (`brain/scheduler.py`, tarefas diárias); proatividade em si não iniciada. |
| Calibração da Memória V2 | Os valores numéricos seguem **[a calibrar]** com uso real (ADR-017). |

---

## 11. Dívidas Técnicas Conhecidas

1. **Issues abertas que já foram entregues** (#90 a #214, exceto a #177): fechar no GitHub. A causa é o merge sem `Closes #N` no corpo do PR.
2. **Versão desalinhada:** `pyproject.toml` = `3.0.0a1`, `brain/__init__.py` = `4.0.0`. Sincronizar (preferência: `dynamic = ["version"]` lendo `brain.__version__`).
3. `CHANGELOG.md` e `BACKLOG.md` não existem no repo (citados por alguns ADRs).
4. `brain/tools/{system,web,shell}.py` são stubs que coexistem com o plano de tools de sistema: implementar ou remover.
5. `mypy brain/` acusa erros herdados de stubs de bibliotecas; o CI roda só `pytest`.
6. **Memória V3:** a imagem do SearXNG vem em `latest` (fixar uma tag testada); `ruff` aponta dois avisos antigos (`tests/test_config.py:110` e `tests/test_remote_cli.py:225`) que não são desta épica.

---

## 12. Preferências de Colaboração

- Quer **participar das decisões** — pergunte antes de decisões de design com trade-offs reais.
- **Tasks pequenas**, incrementais, com critério de aceite claro.
- **Analogias** do cotidiano ajudam a explicar conceitos.
- Código pragmático; prioriza o que funciona.
- Gosta de **ADRs** para decisões arquiteturais e de ver progresso em sprints com metáforas visuais ("esqueleto", "cérebro", "voz").
