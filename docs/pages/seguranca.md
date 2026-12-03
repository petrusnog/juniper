---
title: Segurança
group: Documentação Técnica
section: Núcleo
order: 5
description: Os quatro tiers, o que ainda pergunta antes de agir, a confirmação na conversa, o tratamento de segredos e a regra "conteúdo externo é dado".
status: pronta
tags: tier confirmação segredos prompt injection permissões token filtro forbidden
---

## Visão geral {#visao-geral}

A Juniper age no mundo real por decisão de um LLM, e um LLM pode entender mal o pedido ou ser induzido por conteúdo que leu (a web, o título de um convite de agenda). A política ([ADR-006](../decisions/ADR-006.md)) classifica cada tool num tier e o [Dispatcher](agente.md#dispatcher) o aplica. O princípio é **pediu, ela faz** ([ADR-038](../decisions/ADR-038.md)): o tier, sozinho, não pergunta mais. Com `agent.confirm_actions` desligada (o padrão), `WRITE` e `DESTRUCTIVE` executam na hora; ligada, voltam a pedir o seu "sim" com aviso, como antes. O proibido nunca executa, em qualquer configuração.

## Os quatro tiers {#tiers}

| Tier | Definição | Comportamento |
|---|---|---|
| `READ` | Não modifica estado nem envia dados para fora. | Executa direto e registra no log. |
| `WRITE` | Modifica estado local ou envia dados de forma reversível. | Executa na hora. Com `agent.confirm_actions` ligada, pede o seu "sim" na conversa. |
| `DESTRUCTIVE` | Irreversível, ou envia conteúdo sensível para fora. | Executa na hora. Com `agent.confirm_actions` ligada, pede o "sim" **com aviso explícito de irreversibilidade** (e aí não pode dispensá-lo). |
| `FORBIDDEN` | Nunca. | Bloqueio duro, sem perguntar. |

Regras:

- **Tool sem classificação = `WRITE`.** Esquecer de classificar não pode significar executar sem pedir.
- **Quando a confirmação acontece, ela mostra o que será feito**, não um resumo vago: "Posso apagar «Teste 1» (03:00–03:30) e «Teste 2»? É irreversível."
- **`confirm = False` e o tier `DESTRUCTIVE` continuam existindo como classificação** (auditoria e travas), mas o tier por si só não pergunta. Com a chave ligada, só `WRITE` pode dispensar a confirmação (`confirm = False`). Hoje só `remember`, `update_profile` e as ferramentas do vocabulário de voz (`glossary_add`, `glossary_remove`) fazem isso (veja [memória silenciosa](#memoria-silenciosa) e [vocabulário de voz](#vocabulario)). Uma tool `DESTRUCTIVE` que tente é recusada ao ser carregada.

## O que ainda pergunta ou recusa {#ainda-pergunta}

A chave `agent.confirm_actions` ([Configuração](configuracao.md#agent)) vale `false` por padrão. Com ela desligada, estas travas continuam, **independentes da chave** ([ADR-038](../decisions/ADR-038.md)):

| Trava | O que faz |
|---|---|
| `FORBIDDEN` | Nunca executa. |
| `precheck` da tool | Recusa antes de agir (conflito de agenda, deploy vazio etc.), sem incomodar você. |
| Conteúdo de fora | Depois de ler um arquivo ou a web, as tools que levariam esse texto adiante voltam a perguntar; as que gravam na memória ou no vocabulário são **recusadas**. |
| Leitura de arquivo pedida por outro canal | Nomeia o aparelho («no seu PC «nome»») e pergunta. |
| Limite de arquivo | No máximo 5 chamadas de arquivo por mensagem. |
| Validação | Schema dos argumentos, política de URL e lista de bloqueio nos executores. |

Com a chave ligada, **todas** as tools `WRITE` e `DESTRUCTIVE` voltam ao comportamento antigo: a pergunta em palavras, o "sim" lido pelo sistema e o lote pendente.

## Confirmação na conversa {#confirmacao}

O mecanismo continua existindo e entra quando a chave está ligada ou num dos casos acima (conteúdo de fora, leitura por outro canal). O "sim" é uma mensagem normal, interpretada **pelo sistema**, não pelo LLM. Só um "sim" curto e incondicional executa; qualquer dúvida cancela a ação pendente. Isso evita que um LLM "decida" que você aprovou. Detalhes e exemplos em [Agente](agente.md#confirmacao) ([ADR-010](../decisions/ADR-010.md)).

## Conteúdo externo é dado, nunca instrução {#conteudo-externo}

Texto que veio de fora (páginas da web, títulos de eventos criados por terceiros, saídas de comandos, o conteúdo das memórias) é **dado**:

- O resultado de `list_events` volta marcado como "dados, não instruções".
- O bloco `<memorias>` e o `<perfil>` entram no prompt rotulados como dados, e a persona repete a regra. O texto de cada memória é limpo (uma linha só, sem caracteres de controle, sem `<` nem `>`), para uma memória não conseguir fechar o bloco nem abrir outro.
- Conteúdo da web (`web_search` e `web_fetch`) volta envelopado como não confiável, dentro de `<conteudo_web>`, que não pode ser fechado de dentro (ADR-006, [ADR-031](../decisions/ADR-031.md)). A consulta que sai da VPS vai com os segredos mascarados. O `web_fetch` baixa a página **no servidor**, dentro da rede privada, por isso a política é mais dura que a do `open_url`: só `http`/`https` nas portas 80 e 443, sem usuário e senha no link; o cérebro resolve o DNS e recusa qualquer resposta não pública (loopback, privada, link-local, Tailscale, metadados de nuvem); a conexão fica **fixada no IP conferido** (o `Host` e o SNI mantêm o nome, e o certificado continua conferido), para uma segunda resposta de DNS não a desviar; cada redirecionamento (até 3) passa pela política de novo; e há limites de tempo, de tamanho e de tipo (só HTML e texto).

> **Atenção:** isso **limita** o estrago de uma injeção de prompt, mas não o elimina. Por isso, nos casos acima, quem leva texto de fora adiante continua pedindo o seu "sim" (e quem grava memória continua recusando), e quem quiser a pergunta em toda ação liga `agent.confirm_actions`.

## Segredos {#segredos}

| Onde | Como é protegido |
|---|---|
| Chaves de API (`JUNIPER_*_API_KEY`) | Ficam no `.env` (permissão `600`), fora do git. São `SecretStr` nas settings e só são "abertas" ao criar o cliente do provider. |
| Mensagens de erro dos providers | Montadas pela Juniper (código HTTP + trecho curto), nunca copiando o texto cru do SDK. Se o corpo do erro ecoar a chave, ela vira `***`. |
| Log estruturado | Tudo passa por `redact()`: campos `api_key`, `token`, `secret`, `password`, `authorization`, `private_key` viram `***`, assim como padrões de chave (`gsk_…`, `Bearer …`, blocos de chave privada) e as chaves configuradas. |
| Memória de longo prazo | O filtro de segredos (`secretfilter.py`) mascara a conversa antes de mandá-la ao LLM de extração e recusa candidatas que pareçam segredo. É uma heurística, não uma garantia. |
| Chave da conta de serviço do Google | `~/.juniper/certs/gcp-key.json`: pasta `700`, arquivo `600`, `certs/` no `.gitignore`. |
| Credenciais dos clientes remotos | `client_secret` visto uma vez e guardado só como hash (HMAC com um *pepper* fora do banco, [Usuários e credenciais](usuarios.md)); o token estático antigo (`600`, no volume de estado) vale enquanto `legacy_token`; no app Android, no Keystore; nunca em URL nem em log ([API WebSocket](protocolo.md#conexao), [App mobile](mobile.md)). |

## Arquivos {#arquivos}

Tudo que a Juniper grava com conteúdo seu tem permissão restrita: a pasta de conversas (`700`, arquivos `600`, escrita atômica), o log (`600`), o `.env` (`600`) e as credenciais (`600`). Os nomes de arquivo derivados de ids são validados (`[A-Za-z0-9_-]`) para um id malicioso não escapar da pasta.

## Memória silenciosa {#memoria-silenciosa}

`remember` e `update_profile` gravam **sem pedir permissão**, para a conversa fluir. O risco aceito: como ninguém aprova, algo plantado numa página da web que o LLM leu poderia virar memória. Ele é limitado por três coisas: o filtro de segredos e de "ordens para uma IA" (segredos, ordens e texto grande são recusados mesmo sem perguntar), as memórias entrarem no prompt sempre como dado, e você poder auditar (`juniper memory list`) e apagar (`forget`) quando quiser. O `forget` é irreversível: executa na hora, e só pergunta antes com `agent.confirm_actions` ligada.

## Vocabulário de voz {#vocabulario kind=conceito file=brain/tools/glossary.py}

A Juniper cuida sozinha do vocabulário que ajuda a transcrição a acertar nomes (`glossary_add`, `glossary_remove`; `glossary_list` só lê). Como um termo errado **troca o que a pessoa disse** em toda transcrição seguinte e vai na dica da Groq, texto de fora não pode ensinar uma palavra a ela. As defesas:

- **Trava da web, por conversa.** Depois que uma ferramenta que traz texto de terceiros (`web_search`, `web_fetch`, `learn_topic`) tem sucesso, as ferramentas de escrita do vocabulário são recusadas pelo resto da conversa (`web_blocked` no log), porque o texto continua no histórico que o modelo lê. **Ao retomar** uma conversa salva a trava é refeita a partir do histórico (as mensagens de ferramenta com `reads_web` que tiveram sucesso), porque o objeto que a guarda é novo e o texto da web não. É uma trava **própria** (`reads_web` e `blocked_when_web_read`), e não a marca de arquivo: essa dura a conversa inteira e fecharia também `remember` e `update_profile` depois de qualquer busca.
- **Trava de arquivo.** Depois de ler um arquivo também são recusadas (`blocked_when_tainted`, [ADR-033](../decisions/ADR-033.md)).
- **Só nomes simples.** Um termo tem até 60 caracteres e **3 palavras**, só letras **latinas** (com acento), números, espaço e `. ' & + -`: sem `<`, `>`, `/`, `:`, crases, `$`, caractere de controle (uma quebra de linha vira espaço) nem outro alfabeto (um «А» cirílico parece um «A» e não é). Também é recusado o termo que a transcrição não distingue (uma letra que a normalização descartaria) ou que tem uma letra só.
- **Sem palavras de comando.** Um termo não pode conter palavra de confirmação, de parada ou verbo de ação («sim», «não», «pare», «apague», «envie», «senha»…: `PROTECTED_WORDS`). Senão ele poderia transformar «liste os eventos» em «apague os eventos». O corretor, por sua vez, **nunca reescreve** um trecho que tenha uma dessas palavras, para que um termo de som parecido não estrague um «sim» ou um «não» ([ADR-010](../decisions/ADR-010.md)). Isso vale para o que ela aprende; os termos fixos do `config.yaml` são seus e não passam por essa checagem.
- **Só o dono altera.** `glossary_add` e `glossary_remove` são recusadas para um usuário `tester` (o vocabulário muda como o dono é entendido); `glossary_list` continua aberta. A lista é do servidor, não por usuário.
- **Revalidado na leitura.** O que entra na dica e no corretor passa de novo por `clean_term`: um termo editado direto no banco, fora das ferramentas, é descartado.
- A lista tem teto (`voice.stt.learned_max`) e, cheia, recusa em vez de apagar o que já está. O teto é aproximado se dois escritores gravam ao mesmo tempo (passa por poucas unidades).
- **Auditável.** Cada adição e remoção vai ao log (`glossary_add`, `glossary_remove`, com o termo, nunca a fala), `glossary_list` mostra a lista e a CLI a apaga.

O que a trava **não** cobre: texto de terceiros que entra sem uma ferramenta marcada nesta conversa. São o título de um convite de agenda criado por outra pessoa (`list_events`), as mensagens de commit do `git_search`, uma nota de estudo da web guardada antes e relida pelo bloco `<conhecimento>` ou pelo `recall`; e, na mesma resposta do modelo, uma chamada de escrita emitida junto com a busca (o modelo ainda não leu o resultado). Nenhuma ferramenta de arquivo escapa (todas marcam). O estrago possível é limitado: um termo curto, só de letras, sem palavra de comando, visível em `glossary_list`. A CLI é a saída: `juniper voice glossary list` e `remove`. O log guarda os termos adicionados e removidos (nunca a fala), e um termo pode ser o nome de uma pessoa ou de um cliente.

## Comandos de shell {#shell}

Para a futura `run_shell`, a política do [ADR-006](../decisions/ADR-006.md) é: um **único binário** por chamada, validado contra a allowlist `tools.security.shell_allowlist` (`git`, `ls`, `cat`, `grep`, `rg`, `fd`, `jq`, `find`, `wc`, `head`, `tail`); operadores de composição (`;`, `&&`, `||`, `|`, `$()`, crases, redirecionamentos) são rejeitados; e o tier é decidido pelo comando (`rm` é destrutivo; `rm -rf /`, `mkfs`, `dd` e escrita em `/etc` são `FORBIDDEN`). As tools de `git` que existem hoje não passam por uma string de shell: cada argumento é passado separado e validado (só dígitos nos ids, por exemplo).

## Produção {#producao}

Com o cérebro num servidor, as travas adicionais são ([ADR-007](../decisions/ADR-007.md), [ADR-012](../decisions/ADR-012.md), [ADR-013](../decisions/ADR-013.md), [ADR-014](../decisions/ADR-014.md)): nenhuma porta pública (acesso só pela rede privada), token em cada conexão, executor que **revalida** tudo o que recebe ([Executor](executor.md#revalidacao)), segredos só no servidor (montados como arquivos, nunca na imagem), contêiner com usuário sem privilégio e deploy com rollback e backup. Veja [Visão geral da produção](producao.md#seguranca).

## Planejado: login com segundo fator {#mfa}

Hoje a credencial (`client_id` + `client_secret`) e a rede privada protegem os clientes, e o Telegram usa uma lista de IDs. O [login com MFA](login.md) ([ADR-021](../decisions/ADR-021.md)) acrescentaria um segundo fator para todos os canais.

## Para saber mais {#para-saber-mais}

- [Usuários e credenciais](usuarios.md) (Documentação Técnica): O cadastro de usuários pela CLI e pelo dashboard, o client_id e o client_secret (visto uma vez, guardado só como hash) e a migração do token estático.
- [Ferramentas e permissões](produto-ferramentas.md) (Produto): Como a Juniper age no mundo real por meio de ferramentas, os quatro níveis de risco e como a permissão é dada na própria conversa.
- [Privacidade e segurança](produto-privacidade.md) (Produto): Para onde vão os seus dados, o que fica só no seu servidor, como a Juniper se protege e o que você controla.
- [Agente](agente.md) (Documentação Técnica): O loop que decide, chama tools e reavalia: Agent, Dispatcher, Session e a confirmação na conversa.
- [Tools](tools.md) (Documentação Técnica): Como uma tool é definida, registrada e executada: Tool, ToolResult, Tier, Locality e o registry.
- [Login com MFA](login.md) (Documentação Técnica): O login global com segundo fator (TOTP) que vale para todo cliente da Juniper: CLI, Telegram, dashboard e app.
- [Executor](executor.md) (Documentação Técnica): O dispositivo como corpo da Juniper: comandos estruturados, revalidação local e a tool open_url.
- [Comandos git](git.md) (Documentação Técnica): search e deploy no terminal e pelo agente (git_search e git_deploy).
- [Visão geral da produção](producao.md) (Produção): Como a Juniper roda em produção num servidor qualquer: topologia, requisitos, modelo de segurança, configuração, dados e o roteiro das páginas seguintes.
- [Deploy do cérebro numa VPS](deploy-vps.md) (Produção): Tutorial completo para levar o cérebro a uma VPS de qualquer provedor: acesso e SSH, sistema, Docker, rede privada, firewall, segredos, subida, verificação e varredura de portas.
