---
title: CLI
group: Documentação Técnica
section: Clientes
order: 21
description: O comando juniper: chat, mensagem única, retomar conversa, comandos de memória, git e utilitários.
status: pronta
tags: juniper comando terminal chat repl provider resume memory tools docs install version exit typer rich
---

## Visão geral {#visao-geral}

O CLI é o cliente de terminal da Juniper: um cliente **fino** que lê o que você digita, mostra a resposta chegando token a token e deixa a confirmação, quando há, acontecer na conversa. Toda a lógica continua em `brain/core`. Arquivo: `brain/clients/cli.py` (Typer + Rich). Por padrão o cérebro roda dentro do mesmo processo (`deployment.mode: local`); no modo `server` o CLI fala com o brain remoto ([Modo server](#server), [Servidor WebSocket](servidor.md), [API WebSocket](protocolo.md)).

Tudo que o terminal diz segue o padrão de [Voz no terminal](voz.md).

## Conversar {#conversar}

```bash
juniper "o que tenho amanhã?"     # uma mensagem: responde e sai
juniper                           # conversa (REPL)
python -m brain chat              # equivalente, sem instalar o atalho
```

Qualquer coisa que não seja um comando conhecido é uma mensagem: `juniper oi` e `juniper "marca dentista amanhã às 16h"` funcionam sem aspas ou comando. No REPL:

```text
👤 VOCÊ: oi
🌿 JUNIPER: Oi! ...
👤 VOCÊ: /sair
```

`/sair`, `/exit` ou Ctrl+D encerram; Ctrl+C também (ainda não cancela só o turno).

### Opções do chat {#opcoes}

| Opção | O que faz |
|---|---|
| `--provider`, `-p` `deepinfra`/`groq`/`ollama` | Força um provider, **sem failover** (útil para testar o Ollama sem a Groq responder no lugar). Um nome inválido é recusado antes de qualquer trabalho, listando os válidos. |
| `--resume`, `-r` | Retoma a conversa mais recente ([Memória de sessão](memoria-sessao.md)). |

```bash
juniper -p ollama "oi"
juniper -r "e o prazo?"           # retoma e já manda uma mensagem
```

### Códigos de saída {#saida}

Uma mensagem única sai com `1` se nenhum LLM respondeu. No REPL, um erro de LLM é mostrado e a sessão continua. `--provider` inválido sai com `2`; Ctrl+C sai com `130`; memória indisponível sai com `1` (antes de falar com o LLM).

## Modo server: o CLI falando com o brain remoto {#server}

Com `deployment.mode: server`, o `juniper` não monta o `Agent` no próprio processo: abre um WebSocket com o servidor (`brain/clients/remote.py` e `remote_cli.py`) e só entrega texto e mostra texto. **A aparência é a mesma**: `juniper`, `juniper <mensagem>` e `--resume` funcionam igual, com streaming, confirmação na conversa e o tempo por etapa quando o servidor liga `agent.show_timing`. Conversas, memórias e perfil ficam **no servidor**: existe uma memória só.

```yaml
# config.yaml do cliente
deployment:
  mode: server
  server:
    host: 127.0.0.1          # o endereço do servidor na rede privada
    port: 8765
  auth:
    token_file: ~/.juniper/token   # o token que o servidor criou no primeiro boot
```

O endereço é `ws://` (sem TLS): o token e a conversa só ficam protegidos dentro de uma rede privada cifrada (como o Tailscale ou o WireGuard; [Visão geral da produção](producao.md#rede)). Se `deployment.server.host` for um endereço público, o CLI avisa antes de conectar.

No ambiente Docker de desenvolvimento ([Primeiros passos](primeiros-passos.md#terminal)), o token está em `.juniper-dev/state/token`; sem mexer no `config.yaml`: `JUNIPER_DEPLOYMENT__MODE=server JUNIPER_DEPLOYMENT__AUTH__TOKEN_FILE=.juniper-dev/state/token juniper "oi"`.

- **Ctrl+C** durante uma resposta **cancela o turno** (o chat continua); no prompt, sai.
- **Queda de conexão:** o cliente reconecta sozinho (1, 2, 4, 8, 16 e depois 30 s, com variação; logo depois de um deploy, em até 2 s) e retoma a conversa. Se cair no meio de uma resposta, o turno termina no servidor e, ao reconectar, o CLI mostra a resposta que ficou salva. Sem servidor: "Juniper indisponível no momento".
- **Comandos de memória** (`list`, `search`, `forget`, `export`, `profile`) falam com a memória do servidor; a confirmação do `forget` continua no cliente. `memory reindex` é administrativo e só roda no servidor.
- **`juniper tools`** lista as tools do servidor (inclui as de executores conectados).
- **Comandos locais** (`search`, `deploy`, `install`, `docs`, `version`) não precisam do servidor.
- Cada processo do CLI é uma conexão própria (`juniper memory list` não derruba o chat aberto).

## Como funciona {#funciona}

| Peça | O que faz |
|---|---|
| `chat` | Comando do Typer: monta o router, o `Dispatcher(conversational=True)`, a memória e o `Agent`, e chama `converse`. |
| `converse` | Um turno (mensagem única) ou um laço de turnos (REPL). Entrega cada turno ao [extrator de memória](memoria-longo-prazo.md#backgroundextractor) em segundo plano. |
| `Printer` | Imprime cada token assim que chega, sem interpretar colchetes como markup do Rich (uma resposta com `[bold]` sai literal). |
| `LineReader` | Lê o teclado numa thread, sem travar o event loop. |
| `friendly_error` | Traduz falhas do LLM em instruções em PT-BR. |
| Confirmações | Sem prompt. As ações executam direto ("pediu, ela faz", [ADR-038](../decisions/ADR-038.md)); onde ainda há pergunta (`agent.confirm_actions` ligada, conteúdo de fora, leitura por outro canal), ela vem em palavras e o seu "sim" é interpretado pelo sistema ([Agente](agente.md#confirmacao)). |

## Erros em português {#erros}

| Situação | O que você vê (resumo) |
|---|---|
| Chave ausente ou inválida | "Não consegui falar com nenhum LLM agora." e a dica "· Groq sem chave válida: defina `JUNIPER_GROQ_API_KEY` no .env." (o provider certo é citado) |
| Limite do provider (429) | "· Limite da Groq atingido: espere um minuto." |
| Ollama fora do ar ou lento | "· Ollama não respondeu: ele está rodando? (`ollama serve`)" |
| Troca de provider (failover) | "A DeepInfra recusou as credenciais. Vou tentar a Groq." (e, ao cair no Ollama: "Sem GPU isso pode levar alguns minutos.") |

Depois das dicas vem uma linha "Detalhe técnico: ..." com a causa de cada provider, para depuração.

## Comandos {#comandos}

| Comando | O que faz |
|---|---|
| `juniper version` | Mostra a versão. |
| `juniper tools` | Lista as [tools](tools.md#disponiveis) registradas: nome, tier, locality e descrição. |
| `juniper search <termos>` | Busca commits ([Comandos git](git.md)). |
| `juniper deploy <feature> [opções]` | Cherry-pick de feature em develop e stage ([Comandos git](git.md)). |
| `juniper install [--dev\|--check\|--clean\|--yes\|--memory=...]` | Instala ou repara a Juniper ([Instalação](install.md#opcoes)). |
| `juniper docs` | Serve este livro de bolso em `http://localhost:47831`. |
| `juniper memory ...` | Memória de longo prazo (abaixo). |
| `juniper music status` · `juniper music login` | Estado da configuração de música (sem revelar chaves) e login no YouTube para playlists ([Música](musica.md#login)). |
| `juniper voice status` | Estado da voz: ligada ou não, gasto de caracteres do mês, credenciais presentes (sem revelar chaves) ([Voz por áudio](voz-audio.md#orcamento)). |
| `juniper music taste [clear]` | O gosto musical anotado e como apagar tudo ([Música](musica.md#gosto)). |
| `juniper serve` | Sobe o brain como servidor WebSocket (`deployment.mode: server`; [Servidor WebSocket](servidor.md)). |
| `juniper vazamentos [--vazados\|--resumo\|--relatos\|--ver <id>\|--apagar <id>]` | As respostas em que escapou maquinaria na fala (texto bruto do modelo) e os relatos que você marcou com `/vazou` ([Auditoria de vazamentos](vazamentos.md#consultar)). Lê o MongoDB do processo. |
| `juniper atividade [--buscar <termo>\|--periodo\|--de\|--ate\|--modelo\|--tipo\|--acao\|--desfecho\|--sessao\|--idioma\|--ver <id>]` | O que a Juniper fez, em frases, com os horários em UTC-3 ([Registro de atividade](atividade.md#cli)). Lê o MongoDB do processo. |
| `juniper conversas` · `juniper renomear <número\|id> <título>` | Lista as conversas pelo título e renomeia uma ([Título das conversas](titulos.md)). No chat, `/conversas`, `/renomear <título>` e `/retomar <número\|id>` fazem o mesmo. |
| `juniper telegram [--health]` | Sobe o bot do Telegram, um cliente do brain remoto ([Telegram](telegram.md)). `--health` sai com 0 se o bot está vivo. |

### juniper memory {#memory kind=comando file=brain/clients/cli.py}

Precisam do MongoDB no ar; se não estiver, a mensagem diz o que fazer, sem stacktrace.

```bash
juniper memory list [--type preference|project|fact] [--all]
juniper memory search <termo...> [--limit N] [--threshold X]
juniper memory forget <id> [--yes]
juniper memory export [--vectors] [--output arquivo.json]
juniper memory profile                         # ver
juniper memory profile set "..." --name "..." --birth-date AAAA-MM-DD --nationality "..."
juniper memory profile forget [--yes]
juniper memory reindex [--force]
juniper memory beliefs [--all] [--min-confidence X]   # Memória V2
juniper memory beliefs show <id>
juniper memory beliefs forget <id> [--yes]
juniper memory categories [--camada user|self|world]   # categorias por camada (Memória V4)
juniper memory portrait [user|self] [--historico]       # o retrato atual ou todas as versões
juniper memory affect [show <id>|clear]        # sentimentos; show rastreia a origem
juniper memory v4-migrate [--apply] [--drop-study]  # migra para a V4 (sem --apply só planeja)
juniper memory study-export [-o arquivo]       # temas e notas de estudo antigos em JSON (só leitura)
juniper memory journal [--days N]
juniper memory dream [--dry-run]
juniper memory prompt "<mensagem>" [--anterior "..."]   # o que a V2 acrescenta ao prompt
```

A personalidade viva tem os seus: `juniper persona show` (traços, versão, deriva), `persona history` e `persona revert [--to N] [--yes]` (volta a uma versão anterior como uma versão nova). O humor também: `juniper mood show` (ponto PAD e as ordens de tom de agora), `mood set <humor> [--grau] [--por]` (força um dos 8 octantes por algumas horas, para sentir a diferença) e `mood clear` ([Memória V2](memoria-v2.md#voz)). Os comandos `beliefs`, `concerns`, `affect`, `journal` e `dream` são da [Memória V2](memoria-v2.md): leem o banco do processo onde rodam e, com a V2 desligada, dizem isso.

| Comando | O que faz |
|---|---|
| `list` | Mais novas primeiro, com id, tipo, status, data e texto. `--all` inclui as `superseded` (só para auditoria). |
| `search` | Mostra a **nota de cada resultado**: é a ferramenta para calibrar `memory.retrieval.threshold` (`--threshold -1` mostra a nota de tudo). |
| `forget` | Mostra o texto, pergunta "Pode apagar?" (padrão não) e apaga com as versões antigas. `--yes` pula a pergunta. |
| `export` | JSON com `{"profile": ..., "memories": [...]}`; sem os vetores, a menos que `--vectors`. |
| `profile` | Mostra, define (`set`) ou apaga (`forget`) o perfil. |
| `reindex` | Refaz os vetores ([Memória de longo prazo](memoria-longo-prazo.md#reindex)). |

### juniper docs {#docs kind=comando file=brain/clients/cli.py}

Serve a documentação localmente; abra `http://localhost:47831` no navegador (a Juniper não abre sozinha). Ctrl+C encerra. Se a porta estiver ocupada, usa a próxima livre (47832, 47833...) e mostra o endereço certo.

## Aliases escondidos {#aliases}

`grep` e `gitgrep` (= `search`) e `deployfeature` (= `deploy`) continuam funcionando, escondidos do `--help`.

## Limitações conhecidas {#limitacoes}

- Resposta em texto puro: não há renderização de Markdown (a persona fala em frases corridas, sem Markdown nem listas, e só usa blocos de código quando você pede código).
- Ctrl+C encerra o programa mesmo no meio de uma resposta.
- Se uma confirmação expirar, a pergunta antiga continua na tela até você digitar algo.
- `input()` não pode ser cancelado: a thread de leitura é reaproveitada, e é *daemon*, então nunca impede o programa de fechar.

## Testes {#testes}

```bash
pytest tests/test_cli.py -v
```

Cobrem: versão, mensagem única com streaming, colchetes literais, REPL até `/sair` e até EOF, `--provider` inválido e válido, chave ausente (instrução do `.env`, saída 1), REPL sobrevivendo a erro de LLM, as dicas de `friendly_error`, o aviso de irreversível, o reaproveitamento da thread de leitura e um fluxo completo com confirmação negada. Para ver ao vivo, com a chave no `.env`: `juniper "marca um teste amanhã às 10h"`.

## Para saber mais {#para-saber-mais}

- [Memória V4](memoria-v4.md) (Documentação Técnica): O mapa da V4, a migração dos dados antigos e o que foi verificado.
- [Título das conversas](titulos.md) (Documentação Técnica): Como cada conversa ganha um título, onde ele aparece em cada cliente e os comandos /conversas, /renomear e /retomar.
- [Registro de atividade e Auditoria](atividade.md) (Documentação Técnica): O que a Juniper fez, em frases pesquisáveis, e o `juniper atividade`.
- [Primeiros passos](primeiros-passos.md) (Ambiente Local): Tutorial completo do ambiente de desenvolvimento, do clone até a Juniper respondendo no terminal, no Telegram e no Android, com o código atualizando em tempo real.
- [Instalação sem Docker (modo local)](install.md) (Ambiente Local): O instalador da Juniper: o cérebro dentro do próprio terminal (modo local), sem contêineres, a partir de uma máquina limpa.
- [Onde conversar](produto-canais.md) (Produto): Os canais da Juniper (terminal, Telegram, app Android com texto e voz, painel web) e o que cada um faz de melhor.
- [Servidor WebSocket](servidor.md) (Documentação Técnica): Como o cérebro atende os clientes no modo servidor: autenticação, handshake, conversas ligadas a conexões, turnos, executores, voz, saúde, tarefas diárias e desligamento.
- [Voz no terminal](voz.md) (Documentação Técnica): Como ela fala: os prefixos, fala fixa versus gerada por IA, e a regra para comandos novos.
