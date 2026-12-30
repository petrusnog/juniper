---
title: Configuração
group: Referência
order: 4
description: Onde ficam config.yaml e .env, a precedência e a referência de todas as opções.
status: pronta
tags: config yaml env variáveis ambiente settings pydantic JUNIPER_ opções
---

## Visão geral {#visao-geral}

A configuração tem **um só ponto de acesso**: `from brain.config import settings` (`brain/config.py`, pydantic-settings). Nenhum outro módulo lê variável de ambiente, YAML ou `.env` diretamente ([ADR-003](../decisions/ADR-003.md)).

- **`config.yaml`** guarda preferências (modelos, limites, agendas). Copie de `config.yaml.example`.
- **`.env`** guarda **segredos** (chaves de API, usuário e senha do banco). Nunca é versionado e fica com permissão `600`.

## Precedência {#precedencia}

Do que vence para o que perde:

1. Argumentos do construtor (`Settings(...)`)
2. Variáveis de ambiente (`JUNIPER_*`)
3. `.env` (`~/.juniper/.env`, depois `./.env`)
4. `config.yaml`
5. Padrões do código

O `config.yaml` é procurado em: `JUNIPER_CONFIG_PATH` → `~/.juniper/config.yaml` → `./config.yaml`. Se você já tinha um `config.yaml`, o valor dele vence o padrão do código (útil lembrar ao atualizar `llm.priority`).

## Variáveis de ambiente {#variaveis}

Prefixo `JUNIPER_`, aninhamento com `__`: `JUNIPER_LLM__OLLAMA__URL` vale `llm.ollama.url`.

| Variável | O que é |
|---|---|
| `JUNIPER_DEEPINFRA_API_KEY` | Chave da DeepInfra (deepinfra.com/dash/api_keys). |
| `JUNIPER_TELEGRAM_BOT_TOKEN` | Token do bot do Telegram (o `@BotFather` entrega). Só o bot usa; é um segredo, nunca vai para código, imagem, log nem PR ([Telegram](telegram.md)). |
| `JUNIPER_GROQ_API_KEY` | Chave da Groq (console.groq.com/keys). |
| `JUNIPER_YOUTUBE_CLIENT_ID` · `JUNIPER_YOUTUBE_CLIENT_SECRET` | Cliente OAuth do Google (tipo "TVs e dispositivos de entrada limitada") para o login no YouTube das playlists. A chave é segredo: nunca em código, imagem, log nem PR ([Música](musica.md#login)). |
| `JUNIPER_YOUTUBE_API_KEY` | Chave da YouTube Data API v3 (busca de músicas; restrinja a chave a essa API no Console). Segredo: nunca em código, imagem, log nem PR ([Música](musica.md)). |
| `JUNIPER_TAVILY_API_KEY` | Chave do Tavily (busca na web, plano gratuito; app.tavily.com). Sem ela, a busca usa o SearXNG e o DuckDuckGo. Segredo: nunca em código, imagem, log nem PR ([ADR-031](../decisions/ADR-031.md)). |
| `JUNIPER_MEMORY__MONGO__USERNAME` | Usuário do MongoDB (lido também pelo `docker-compose.yml`). |
| `JUNIPER_MEMORY__MONGO__PASSWORD` | Senha do MongoDB. |
| `JUNIPER_CONFIG_PATH` | Caminho do `config.yaml`. |
| `JUNIPER_AGENT__SHOW_TIMING` | Atalho de `agent.show_timing`. |

`settings.paths.{home,logs,config}` são calculados, não configuráveis.

## llm {#llm}

| Opção | Padrão | O que faz |
|---|---|---|
| `llm.priority` | `[deepinfra, groq, ollama]` | Ordem do failover; só esses três são válidos. |
| `llm.deepinfra.model` | `deepseek-ai/DeepSeek-V4-Flash-0731` | Modelo da DeepInfra (precisa suportar tool calling). |
| `llm.deepinfra.timeout` | `30` | Segundos (1 a 600). |
| `llm.deepinfra.reasoning_effort` | vazio | `none`, `low`, `medium` ou `high`. Vazio não envia nada (vale o padrão do modelo); `none` desliga o raciocínio de modelos que pensam por padrão (GLM-5.x), o que reduz tempo e tokens de saída. |
| `llm.groq.model` | `openai/gpt-oss-20b` (o `config.yaml.example` usa `openai/gpt-oss-120b`) | Modelo da Groq. |
| `llm.groq.timeout` | `30` | Segundos. |
| `llm.groq.reasoning_effort` | vazio | `low`, `medium` ou `high` (só gpt-oss); `low` economiza tokens de raciocínio. |
| `llm.ollama.url` | `http://localhost:11434` | Endereço do Ollama. |
| `llm.ollama.model` | `llama3.1` | Modelo local. |
| `llm.ollama.timeout` | `120` (o exemplo usa `300`) | Segundos; em CPU o primeiro pedido carrega o modelo. |

## agent {#agent}

| Opção | Padrão | O que faz |
|---|---|---|
| `agent.max_iterations` | `5` | Voltas máximas do loop de tools por pedido (1 a 50). |
| `agent.language` | `pt-BR` | Idioma da interação. |
| `agent.timezone` | `America/Sao_Paulo` | Fuso usado para "amanhã às 16h"; validado ao carregar. |
| `agent.show_timing` | `false` | Mostra no terminal o tempo de cada etapa ([Observabilidade](observabilidade.md#tempos)). |
| `agent.confirm_actions` | `false` | Desligada, vale «pediu, ela faz»: as tools `WRITE` e `DESTRUCTIVE` executam na hora, sem parar para um «sim». Ligada, voltam a pedir o «sim» na conversa, para todas elas. Não depende da chave, e continua valendo, o que é por design: `FORBIDDEN` nunca executa, o `precheck` da tool, a confirmação depois de ler conteúdo de fora e a de leitura de arquivo pedida por outro canal. Veja [Segurança](seguranca.md#ainda-pergunta) e o [ADR-038](../decisions/ADR-038.md). |

## deployment {#deployment}

| Opção | Padrão | O que faz |
|---|---|---|
| `deployment.mode` | `local` | `local` (o cérebro roda dentro do CLI) ou `server` (cérebro remoto; [Servidor WebSocket](servidor.md)). |
| `deployment.server.host` | `127.0.0.1` | Onde o servidor escuta. |
| `deployment.server.port` | `8765` | Porta. |
| `deployment.auth.token_file` | `~/.juniper/token` | Arquivo do token estático dos clientes. |
| `deployment.auth.legacy_token` | `true` | Enquanto `true`, o token estático ainda vale como o do dono ([Usuários](usuarios.md#migracao)). Desligue depois de migrar os clientes. |
| `deployment.auth.allow_testers` | `false` | Permite cadastrar usuários `tester`. Eles enxergam o mesmo cérebro (sem isolamento por usuário ainda). |
| `deployment.auth.pepper_file` | `~/.juniper/auth/pepper` | A chave do hash dos `client_secret`, fora do banco (modo 600). Em produção fica no volume de estado: perdê-la invalida todos os segredos. |
| `deployment.auth.owner_mirror_file` | `~/.juniper/auth/owner.json` | Espelho do dono, para ele entrar com o MongoDB fora ([Usuários](usuarios.md#fallback)). |
| `deployment.auth.credential_file` | `~/.juniper/credential` | No cliente: a credencial `client_id.client_secret` guardada por `juniper login`; sem ela vale o `token_file`. |

## trace {#trace}

| Opção | Padrão | O que faz |
|---|---|---|
| `trace.enabled` | `false` | Liga o diário das mensagens (`message.log`): cada interação contada em texto corrido, camada por camada ([Observabilidade](observabilidade.md#message-log)). Guarda o texto das conversas, por isso vem desligado. No `config.yaml` pessoal, liga o CLI e o contêiner de desenvolvimento juntos. |
| `trace.file` | `logs/message.log` | Onde escrever o diário. |
| `dashboard.enabled` | `true` | Sobe o dashboard web junto do servidor (`juniper serve`). Somente leitura ([Dashboard](dashboard.md)). |
| `dashboard.host` | vazio | Endereço do dashboard; vazio usa o mesmo do servidor (`deployment.server.host`). |
| `dashboard.port` | `8766` | Porta do dashboard. Em produção, publicada só no endereço da rede privada. |
| `dashboard.transcripts` | `true` | Mostra as conversas (com segredos mascarados) no dashboard. |
| `dashboard.session_hours` | `12` | Quanto tempo vale o login antes de pedir o token de novo. |
| `dashboard.allowed_hosts` | vazio | Nomes de host aceitos além de IPs, `localhost` e `*.ts.net` (defesa contra DNS rebinding). |
| `memory.v2.enabled` | `false` | Liga a **Memória V2** ([ADR-017](../decisions/ADR-017.md)): crenças, sentimentos, interesses e personalidade viva. Exige `memory.session.store: mongo`; com arquivos, ligar é recusado com uma mensagem clara. Desligada, nada muda em relação à memória de longo prazo. |
| `memory.v2.max_tokens` | `900` | Teto (estimado) do bloco da V2 no prompt da conversa. |
| `memory.v2.night.at` | `"03:00"` | Hora diária (HH:MM, fuso do agente) do algoritmo de sonho, o "inconsciente". |
| `memory.v2.night.max_tokens` | `300000` | Orçamento de tokens de LLM por sonho; estourou, o resto fica para o sonho seguinte. |
| `memory.v2.night.max_minutes` | `45` | Orçamento de minutos por sonho. |
| `memory.v2.night.quiet_minutes` | `0` | Só lê conversas paradas há tantos minutos. Com 0, toda mensagem ainda não lida entra no próximo sonho, mesmo a de um segundo atrás. |
| `memory.v2.beliefs.half_life_days` | `60` | Meia-vida do decaimento das crenças: sem reforço, a confiança volta à incerteza. |
| `memory.v2.beliefs.min_evidence` | `2` | Evidência mínima (de dias ou sessões diferentes) para uma hipótese virar crença. |
| `memory.v2.beliefs.max_new_per_night` | `10` | Teto de crenças novas por noite. |
| `memory.v2.night.rem_relief` | `0.1` | REM ([ADR-030](../decisions/ADR-030.md)): por noite, a carga emocional guardada nas lembranças refinadas cai esta fração, mas nunca abaixo de `rem_floor`; o fato não muda. |
| `memory.v2.night.rem_floor` | `0.15` | Piso da carga emocional de uma lembrança no REM. |
| `memory.v2.beliefs.surprise` | `1.0` | Erro de previsão ([ADR-030](../decisions/ADR-030.md)): o peso de uma evidência inferida cresce com a surpresa, `peso × (1 + surpresa × |resultado − confiança|)`. Uma contradição de uma crença firme pesa mais que a de uma crença fraca. A palavra do usuário (explícito, confirmação, negação) mantém o peso fixo. 0 desliga. |
| `memory.v2.beliefs.intensity.w_extremity` | `0.35` | Peso da extremidade da valência na intensidade de uma crença ([ADR-039](../decisions/ADR-039.md)). Só a proporção entre os quatro pesos importa. A calibrar. |
| `memory.v2.beliefs.intensity.w_activation` | `0.35` | Peso da ativação (quanto a conversa tocou a crença há pouco). |
| `memory.v2.beliefs.intensity.w_charge` | `0.15` | Peso da carga emocional ligada à crença. |
| `memory.v2.beliefs.intensity.w_centrality` | `0.15` | Peso da centralidade (quanto do resto se apoia nela). |
| `memory.v2.beliefs.intensity.activation_step` | `0.25` | Quanto cada toque da conversa soma à ativação da crença (0 a 1). |
| `memory.v2.beliefs.intensity.half_life_days` | `21` | Sem uso, a ativação cai pela metade neste tempo. |
| `memory.v2.beliefs.categories.cap_user` | `12` | Teto de categorias da camada `user` ([ADR-039](../decisions/ADR-039.md)). A calibrar. |
| `memory.v2.beliefs.categories.cap_self` | `8` | Teto de categorias da camada `self`. |
| `memory.v2.beliefs.categories.cap_world` | `15` | Teto de categorias da camada `world`. |
| `memory.v2.beliefs.categories.max_new_per_night` | `1` | Categorias novas por camada por noite. |
| `memory.v2.beliefs.categories.provisional_days` | `14` | Prazo da categoria provisória para juntar crenças. |
| `memory.v2.beliefs.categories.provisional_min` | `3` | Crenças vivas que a provisória precisa ter no prazo; senão é fundida. |
| `memory.v2.beliefs.categories.neighbors` | `5` | Categorias próximas oferecidas ao modelo. |
| `memory.v2.beliefs.categories.new_similarity` | `0.8` | A categoria nova precisa ficar abaixo desta similaridade de todas as existentes. |
| `memory.v2.beliefs.categories.merge_similarity` | `0.92` | Acima disto, duas categorias são fundidas no sonho. |
| `memory.v2.beliefs.categories.large` | `25` | Acima disto de crenças vivas, a categoria é sinalizada. |
| `memory.v2.beliefs.categories.definition_chars` | `120` | Tamanho máximo da definição de uma linha. |
| `memory.v2.beliefs.ladder.level2_observations` | `3` | Observações (turnos) que um padrão de nível 2 precisa ter ([ADR-039](../decisions/ADR-039.md)). A calibrar. |
| `memory.v2.beliefs.ladder.level2_days` | `3` | Dias distintos dessas observações. |
| `memory.v2.beliefs.ladder.level3_min_level2` | `2` | Crenças de nível 2 mantidas que uma identidade (nível 3) cita. |
| `memory.v2.beliefs.ladder.level3_every_days` | `7` | O nível 3 roda no máximo uma vez neste intervalo. |
| `memory.v2.beliefs.ladder.max_new_per_night` | `5` | Crenças novas sobre ela por noite. |
| `memory.v2.beliefs.world.half_life_noticia_days` | `3` | Meia-vida da certeza de uma crença do mundo de volatilidade `noticia` ([ADR-039](../decisions/ADR-039.md)). A calibrar. |
| `memory.v2.beliefs.world.half_life_atual_days` | `20` | Meia-vida da certeza de volatilidade `atual`. A `estavel` usa a meia-vida geral das crenças. |
| `memory.v2.beliefs.world.expire_noticia_days` | `3` | Sem evidência nova por este tempo, uma crença `noticia` vence e sai. |
| `memory.v2.beliefs.world.expire_atual_days` | `45` | O mesmo para `atual`. |
| `memory.v2.beliefs.world.max_reads` | `10` | Leituras da web do dia que entram na chamada do sonho do mundo. |
| `memory.v2.beliefs.world.read_chars` | `1500` | Tamanho máximo de cada leitura que o modelo vê. |
| `memory.v2.beliefs.world.max_new_per_night` | `5` | Crenças novas sobre o mundo por noite. |
| `memory.v2.beliefs.world.open_confidence_below` | `0.55` | Abaixo desta certeza, e com intensidade alta, uma crença do mundo é uma pergunta em aberto. |
| `memory.v2.beliefs.world.open_intensity_above` | `0.5` | A intensidade acima da qual a dúvida pesa o bastante para ser uma pergunta em aberto. |
| `memory.v2.opinions.always_on` | `0` | Quantas das crenças mais firmes (faixa "tenho bastante certeza") entram em toda conversa, como visão geral, **de cada camada**, além das que tocam o assunto. Desligado por padrão: o retrato (`memory.v2.portrait.*`) ocupa esse lugar. |
| `memory.v2.portrait.enabled` | `true` | Liga os retratos do Petrus e dela, versionados e regenerados no sonho ([ADR-039](../decisions/ADR-039.md)). |
| `memory.v2.portrait.min_changes` | `2` | Crenças que precisam ter entrado, saído ou sido superadas desde o retrato anterior para ele ser reescrito; sem isso não há chamada nem versão nova. |
| `memory.v2.portrait.min_beliefs` | `3` | Crenças mantidas que o primeiro retrato espera. |
| `memory.v2.portrait.max_beliefs` | `20` | Crenças de maior peso que o modelo lê para escrever o retrato. |
| `memory.v2.portrait.words_user` | `150` | Tamanho do retrato do Petrus, em palavras. |
| `memory.v2.portrait.words_self` | `100` | Tamanho do retrato dela, em palavras. |
| `memory.v2.concerns.defaults` | cinco itens | O ponto de partida das preocupações (`id`, `name`, `weight` de 0 a 1, `description`): bem-estar do usuário, honestidade, curiosidade, capricho e autonomia do usuário. É carregado no banco na primeira vez; depois quem manda é o usuário (`juniper memory concerns set`), e mudar a lista não sobrescreve o que já existe. |
| `memory.v2.concerns.max_monthly_change` | `0.05` | Quanto o algoritmo de sonho pode mexer num peso por mês (por item). O usuário não tem teto. |
| `memory.v2.concerns.min_impact` | `0.8` | Impacto mínimo de um evento para a noite mexer num peso. |
| `memory.v2.affect.enabled` | `true` | Liga os sentimentos da Juniper. |
| `memory.v2.affect.intensity` | `1.0` | Escala o registro e a expressão dos sentimentos de 0 a 1; com 0, nada é registrado nem mostrado. |
| `memory.v2.affect.emotion_half_life_hours` | `6` | Meia-vida de uma emoção: passa em horas. |
| `memory.v2.affect.mood_half_life_days` | `0.5` | Meia-vida do humor ([ADR-030](../decisions/ADR-030.md)): quanto tempo o empurrão das emoções leva para cair à metade e ela voltar ao repouso. Num temperamento volátil dura mais (até 1,5 vez). |
| `memory.v2.affect.grievance_half_life_days` | `14` | Meia-vida de uma mágoa: lenta, mas sempre passa; some de vez se o usuário voltar a conversar ou pedir desculpas. |
| `memory.v2.affect.grievance_cap` | `0.6` | Teto da intensidade de uma mágoa. |
| `memory.v2.affect.live` | `true` | Liga as reações em tempo real: depois de cada mensagem, em segundo plano, o modelo barato julga se ela provoca uma reação intensa; mensagem comum não gera nada. |
| `memory.v2.affect.live_max_intensity` | `0.6` | Teto da intensidade de uma reação nascida na conversa. Só o sonho chega a 1,0. O dial `affect.intensity` continua escalando. |
| `memory.v2.affect.live_max_per_hour` | `60` | Reações por hora (quase toda mensagem pode mexer com ela). 0 desliga. |
| `memory.v2.affect.live_max_shift_per_hour` | `1.5` | Intensidade somada das reações da conversa por hora: passou disso, as mensagens seguintes não mexem até a hora virar. É o que impede alguém de programar o humor dela com spam. |
| `memory.v2.affect.max_per_night` | `10` | Sentimentos novos por noite. |
| `memory.v2.persona.evolves` | `true` | Deixa os traços da personalidade mudarem com o que ela vive; desligado, ficam no ponto de partida. |
| `memory.v2.refine.enabled` | `true` | Liga o refinamento: o sonho transforma memórias brutas em lembranças (contexto, sentimento, como ela era, ligações, relevância). A bruta fica como `superseded` ([ADR-018](../decisions/ADR-018.md)). |
| `memory.v2.refine.max_per_night` | `20` | Quantas memórias brutas o sonho refina por noite, das mais recentes para as mais antigas. 0 desliga. |
| `memory.v2.refine.context_turns` | `2` | Quantos turnos de cada lado do turno de origem entram como contexto da lembrança. |
| `memory.v2.refine.neighbors` | `3` | Quantas memórias vizinhas são oferecidas ao modelo como possíveis ligações. 0 não oferece nenhuma. |
| `memory.v2.persona.alpha` | `0.1` | Por noite, o traço anda esta fração do caminho até a média dos estados que ela expressou no dia ([ADR-030](../decisions/ADR-030.md)). |
| `memory.v2.persona.max_step` | `0.05` | Passo máximo de um traço por sonho. |
| `memory.v2.persona.max_band` | `0.25` | O quanto um traço pode se afastar do seu ponto de partida (que também anda). |
| `memory.v2.persona.maturation` | `0.01` | Por dia, o ponto de partida anda esta fração do caminho até o traço: uma fase longa vira jeito de ser. |
| `memory.v2.persona.mood_weight` | `0.5` | Peso do humor do dia como mais uma amostra de estado (0 desliga). |
| `memory.v2.persona.always_describe` | `true` | Na conversa, o bloco `<personalidade>` sempre diz como ela está hoje (todos os traços, em palavras graduadas), além do que se afastou do jeito de sempre e do que a marcou. Desligado, só diz o desvio e o que a marcou. |
| `memory.v2.persona.drift_warning` | `0.1` | Deriva (distância média dos traços ao ponto de partida) a partir da qual entra um aviso no diário e no `persona show`. |
| `memory.v2.persona.traits` | onze aspectos | Os traços do ponto de partida (`name`, `baseline`, `min`, `max`): o Big Five em 10 aspectos (volatilidade, retraimento, compaixão, polidez, diligência, ordem, entusiasmo, assertividade, abertura, intelecto) mais a ironia. Uma lista nova substitui a lista toda; uma personalidade guardada com outros nomes é migrada uma vez, como uma versão nova. |
| `llm.reflection.provider` | vazio | Provider do modelo da reflexão e do estudo noturnos (`deepinfra`, `groq` ou `ollama`). Vazio usa o do chat. |
| `llm.reflection.model` | vazio | Modelo da reflexão; um modelo mais capaz custa pouco, porque roda uma vez por dia. Vazio usa o do chat. |
| `logging.wire` | `true` | Grava no log técnico cada requisição e resposta HTTP aos provedores de LLM e à agenda do Google, com cabeçalhos e corpos ([Observabilidade](observabilidade.md#log-tecnico)). O corpo traz o que você disse e o que voltou: segredos são mascarados e o arquivo é `600`. |
| `logging.wire_max_chars` | `20000` | Maior corpo gravado por requisição ou resposta; o resto é cortado, com a contagem do que sobrou. |
| `logging.retention_days` | `3` | Quantos dias anteriores a hoje os logs ficam no disco. Os de dias anteriores a hoje são compactados (`.gz`); os mais velhos que isto são apagados. |
| `logging.rotate_at` | `"00:10"` | Hora diária (HH:MM, no fuso do agente) em que o servidor compacta e apaga os logs antigos. |

## telegram {#telegram-config}

O bot do Telegram ([Telegram](telegram.md), [ADR-016](../decisions/ADR-016.md)). O token fica em `JUNIPER_TELEGRAM_BOT_TOKEN`, não aqui.

| Opção | Padrão | O que faz |
|---|---|---|
| `telegram.rate_limit_per_minute` | `20` | Mensagens por minuto por usuário (de 1 a 600). Acima disso o bot avisa **uma vez** por janela e **não chama o cérebro**: um erro de loop não vira conta de LLM. |
| `telegram.delete_after_hours` | `0` | Apagar a mensagem do usuário e a resposta do bot depois de N horas (de 0 a 48). `0` desliga. O Telegram só deixa o bot apagar mensagens com menos de 48 h, então o prazo efetivo é limitado a 47,5 h. O agendamento fica em memória: se o bot reiniciar, o que estava marcado **não** é apagado. |
| `telegram.allowed_user_ids` | `[]` | IDs **numéricos** do Telegram de quem pode falar com o bot. **Lista vazia = ninguém** (nunca "todos"). Pelo ambiente: `JUNIPER_TELEGRAM__ALLOWED_USER_IDS=[123456789]`. |
| `telegram.require_login` | `false` | Exige `/login <client_id> <client_secret>` antes de conversar; a mensagem é apagada e a sessão expira após 12 h de inatividade ([Usuários](usuarios.md#entrada)). |

## leak_audit {#leak-audit-config}

A auditoria de vazamentos na fala ([Auditoria de vazamentos](vazamentos.md)). Os registros guardam texto de conversa e ficam no MongoDB.

| Opção | Padrão | O que faz |
|---|---|---|
| `leak_audit.enabled` | `true` | Grava um registro (coleção `leak_audit`) quando o `LeakGuard` corta algo ou o detector amplo acusa. Desligada, o turno em quarentena (a pessoa viu um vazamento de alta precisão) **continua** fora da memória; só o registro deixa de existir. |
| `leak_audit.retention_days` | `30` | Dias até cada registro expirar (de 1 a 365), por índice TTL. |
| `leak_audit.echo_words` | `10` | Quantas palavras seguidas iguais a um bloco de sistema da chamada contam como eco do prompt (de 5 a 50). |

## activity {#activity-config}

O registro de atividade ([Registro de atividade e Auditoria](atividade.md)): uma frase pesquisável por ação, no MongoDB (coleção `activity`). Guarda o que foi dito e o que as tools devolveram (mascarado), por isso expira sozinho.

| Opção | Padrão | O que faz |
|---|---|---|
| `activity.enabled` | `true` | Grava um registro por ação. Desligada, a tela Auditoria fica vazia e o log técnico segue igual. Sem MongoDB não há registro. |
| `activity.retention_days` | `90` | Dias até cada registro expirar (de 1 a 730), por índice TTL. |
| `activity.locale` | `pt_BR` | Idioma em que a frase é escrita ao gravar (a tela pode mostrar em outro; catálogos em `locale/`). |

## tools {#tools}

| Opção | Padrão | O que faz |
|---|---|---|
| `tools.security.shell_allowlist` | `git, ls, cat, grep, rg, fd, jq, find, wc, head, tail` | Binários que a futura `run_shell` aceita. |
| `tools.security.shell_require_confirmation` | `true` | Exige confirmação para a `run_shell` (a tool ainda não existe; veja `agent.confirm_actions`). |
| `tools.security.confirmation_timeout` | `60` | Segundos que o modo de confirmação por callback espera (1 a 600). |
| `tools.open_url.trusted_domains` | `music.youtube.com` | Domínios (e subdomínios) cujos links a `open_url` abre **sem perguntar**. Não afrouxa a política de URL; entradas que não são um domínio (com `/`, `:`, `@` ou um IP) falham ao carregar a configuração. Veja [Executor](executor.md#confianca). |

## music {#music}

A música pela YouTube Data API ([Música](musica.md)). Desligada por padrão.

| Opção | Padrão | O que faz |
|---|---|---|
| `music.enabled` | `false` | Liga as tools de música (precisa de `JUNIPER_YOUTUBE_API_KEY`). |
| `music.daily_quota_limit` | `9000` | Unidades da cota diária que o cérebro aceita gastar; o Google dá 10.000 por dia (busca 100, escrita 50) e zera à meia-noite no horário do Pacífico. Ao chegar, a busca devolve `quota_exhausted` sem chamar a API (100 a 1.000.000). |
| `music.search_limit` | `5` | Máximo de resultados por busca (1 a 5). |
| `music.region` | `BR` | Código de região de duas letras da busca. |
| `music.quota_file` | `~/.juniper/music/quota.json` | Onde o contador de cota é guardado (por dia do Pacífico). |
| `music.oauth_file` | `~/.juniper/music/oauth.json` | Onde fica o token de renovação do login no YouTube (modo 600, fora do git). Na VPS, o diretório é o volume `juniper-music`, não um arquivo montado. |

## voice {#voice}

A voz por áudio, pelo cérebro ([Voz por áudio](voz-audio.md)). **Desligada por padrão**: nada muda para quem não usa.

| Opção | Padrão | O que faz |
|---|---|---|
| `voice.enabled` | `false` | Liga a sessão de voz (`voice.start`); desligada, o cérebro responde `voice_unavailable`. |
| `voice.max_spoken_chars` | `800` | Quanto de uma resposta é lido em voz alta (100 a 5.000); o resto fica só na tela e a Juniper avisa. Também poupa o orçamento. |
| `voice.reply_budget_chars` | `75%` do limite | Quanto o modelo é orientado a escrever numa resposta **falada** (100 a 5.000; não pode passar de `voice.max_spoken_chars`). Sem valor, 75% do limite (600 com o padrão). É uma orientação, não uma garantia: o corte do limite acima continua como fallback. |
| `voice.idle_timeout_seconds` | `60` | Silêncio (ninguém falando) que encerra a conversa de voz (10 a 3.600). |
| `voice.wake_idle_seconds` | `15` | O mesmo silêncio, para a conversa aberta pela palavra de ativação (5 a 600): sem pedido depois da saudação ela fecha logo e o celular volta a esperar a palavra. |
| `voice.usage_file` | `~/.juniper/voice/usage.json` | Onde o gasto do mês (caracteres enviados ao Google) é guardado; sobrevive a reinício. Na VPS, ponha num volume (como a pasta `music`). |
| `voice.tts.provider` | `google` | Quem fala: Google Cloud Text-to-Speech. |
| `voice.tts.voice` | `pt-BR-Chirp3-HD-Leda` | A voz (Chirp 3 HD). |
| `voice.tts.language` | `pt-BR` | Código do idioma enviado ao Google. |
| `voice.tts.speaking_rate` | `0.95` | Velocidade da fala (0,5 a 2,0). Mais devagar ajuda a entender. |
| `voice.tts.sample_rate` | `24000` | Taxa do áudio que sai, em Hz (PCM 16 bits mono); se o Google devolver outra, o cérebro reamostra. |
| `voice.tts.credentials_file` | `~/.juniper/certs/gcp-voice.json` | Conta de serviço do projeto de voz. **Arquivo montado** (na VPS, a pasta `certs` já é montada), nunca na imagem nem no git. |
| `voice.tts.monthly_chars_limit` | `1250000` | Teto mensal de caracteres enviados ao Google (o 1 milhão gratuito mais o que cabe em ~US$ 8, sob o teto de US$ 10). `0` desliga a nuvem. |
| `voice.tts.timeout` | `15.0` | Segundos de espera por uma resposta do Google (1 a 60). |
| `voice.stt.provider` | `groq` | Quem ouve: o Whisper da Groq. |
| `voice.stt.model` | `whisper-large-v3-turbo` | O modelo de transcrição. |
| `voice.stt.language` | `pt` | O idioma esperado. |
| `voice.stt.cooldown_seconds` | `3600` | Quanto a nuvem fica de molho depois de um limite de uso sem `retry-after` (60 a 86.400). |
| `voice.stt.glossary` | `[]` | Nomes próprios e termos que a transcrição deve acertar (`Media Works`, nomes de pessoas); até 200, cada um com até 60 caracteres. Vão ao Whisper como dica de vocabulário; os primeiros têm prioridade se faltar espaço. Os nomes dos usuários cadastrados entram sozinhos. |
| `voice.stt.learned_max` | `100` | Quantos termos a própria Juniper pode guardar no vocabulário que ela aprende com `glossary_add` (10 a 300). Cheio, ela recusa até alguém tirar algum. Na dica da transcrição só cabe o começo da lista (os usados há menos tempo), limitado por `glossary_chars`. |
| `voice.stt.glossary_chars` | `500` | Quanto cabe da dica (50 a 1.000). O Whisper lê cerca de 224 tokens, e uma dica longa o faz repeti-la. |
| `voice.stt.contextual` | `false` | Liga o que pede mais da Groq ([ADR-034](../decisions/ADR-034.md)): a dica de vocabulário (`prompt`) e a resposta `verbose_json`, que traz a confiança da transcrição. Desligado, a requisição é a de sempre (`json`, sem dica) e a confiança é desconhecida: o corretor só troca sons quase idênticos e ela nunca pede para repetir por confiança baixa. Ligue depois de ver a Groq aceitar. |
| `voice.stt.correct_terms` | `true` | Troca o trecho que soa como um termo do glossário por ele («mídia works» → «Media Works»). Só põe termos do glossário; nunca reescreve a fala. |
| `voice.stt.repeat_below_confidence` | `0.3` | Abaixo desta confiança (0 a 1) e sem termo que explique, ela pede para repetir em vez de adivinhar. Uma palavra só nunca dispara o pedido. `0` desliga. |
| `voice.stt.debug_transcripts` | `false` | Grava no log o par «ouvido → corrigido». Desligado, o log só conta as correções (a fala é dado pessoal). |
| `voice.stt.timeout` | `20.0` | Segundos de espera por uma transcrição (1 a 120). |
| `voice.vad.speech_start_ms` | `120` | Fala contínua necessária para contar como início de fala. |
| `voice.vad.silence_ms` | `700` | Silêncio que encerra uma fala. |
| `voice.vad.barge_in_ms` | `300` | Fala contínua, enquanto a Juniper fala, que a interrompe. |
| `voice.vad.min_utterance_ms` | `300` | Falas menores que isso são descartadas (ruído). |
| `voice.vad.max_utterance_seconds` | `30` | Uma fala é cortada nesse limite. |

## google {#google}

Veja a página [Agenda Google](google-calendar.md).

| Opção | Padrão | O que faz |
|---|---|---|
| `google.credentials_file` | `~/.juniper/certs/gcp-key.json` | Chave da conta de serviço. |
| `google.calendar_id` | vazio | Agenda "Juniper" (sempre gerenciável). |
| `google.read_calendar_ids` | `[]` | Agendas só lidas (entram na checagem de conflitos). |
| `google.manage_calendar_ids` | `[]` | Agendas suas em que ela também cria, altera e apaga. |
| `google.default_calendar_id` | vazio | Onde caem os eventos novos. Vazio = a primeira de `manage_calendar_ids`; sem nenhuma, a agenda Juniper. |
| `google.default_duration_minutes` | `60` | Duração quando você não diz (5 a 1440). |
| `google.reminder_minutes` | `30` | Lembrete de cada evento criado. |

## memory {#memory}

Veja [Memória](memoria.md).

| Opção | Padrão | O que faz |
|---|---|---|
| `memory.session.max_turns` | `8` | Turnos seus mantidos no histórico. |
| `memory.session.max_tokens` | `6000` | Orçamento (estimado) do histórico; os turnos mais antigos saem primeiro. |
| `memory.session.dir` | `~/.juniper/sessions` | Pasta das conversas em arquivos. |
| `memory.session.store` | `file` | `file` (JSON) ou `mongo`. |
| `memory.mongo.uri` | `mongodb://localhost:27017` | Sem credenciais (usuário e senha vêm do `.env`). |
| `memory.mongo.database` | `juniper` | Nome do banco. |
| `memory.mongo.username` | vazio | Usuário do banco: **só no `.env`** (`JUNIPER_MEMORY__MONGO__USERNAME`). |
| `memory.mongo.password` | vazio | Senha do banco: **só no `.env`**; entregue ao driver à parte, sem ir na URI. |
| `memory.mongo.timeout_ms` | `3000` | Quanto esperar pelo servidor antes de avisar que caiu. |
| `memory.embeddings.model` | `intfloat/multilingual-e5-small` | Modelo local de embeddings; trocar exige `juniper memory reindex`. |
| `memory.embeddings.dir` | `~/.juniper/models` | Onde o modelo baixado fica. |
| `memory.embeddings.max_length` | `512` | Tokens por texto; o resto é cortado. |
| `memory.embeddings.batch_size` | `16` | Textos por lote. |
| `memory.embeddings.threads` | `0` | Threads de CPU do onnxruntime; `0` = automático. |
| `memory.embeddings.download_timeout` | `300` | Segundos por arquivo do modelo. |
| `memory.retrieval.top_k` | `5` | Máximo de memórias por busca. |
| `memory.retrieval.threshold` | `0.80` | Similaridade mínima (cosseno, -1 a 1). |
| `memory.retrieval.max_tokens` | `500` | Orçamento das memórias injetadas por mensagem. |
| `memory.extraction.enabled` | `true` | Liga a memória de longo prazo (só com `store: mongo`). |
| `memory.extraction.mode` | `turn` | `turn` (segundo plano a cada resposta) ou `exit` (só ao encerrar). |
| `memory.extraction.max_per_run` | `5` | Memórias novas, no máximo, por conversa. |
| `memory.extraction.max_chars` | `300` | Tamanho máximo de cada memória. |
| `memory.extraction.max_turns` | `20` | Turnos recentes enviados ao LLM de extração. |
| `memory.extraction.neighbors` | `3` | Memórias parecidas comparadas antes de gravar. |
| `memory.extraction.neighbor_threshold` | `0.75` | Similaridade mínima para contar como "parecida". |
| `memory.extraction.save_feelings` | `true` | Guarda sentimentos e acontecimentos pessoais (sensível). |
| `memory.profile.enabled` | `true` | Perfil do usuário em toda mensagem. |
| `memory.profile.max_chars` | `500` | Teto do parágrafo do perfil. |

## metadocs {#metadocs}

A Juniper consultando a própria documentação ([Metadocumentação](metadocs.md), [ADR-025](../decisions/ADR-025.md)). A busca é local (BM25), sem LLM e sem rede, e só lê `docs/pages` e `docs/decisions`.

| Opção | Padrão | O que faz |
|---|---|---|
| `metadocs.enabled` | `true` | Liga a tool `docs_search` e o contexto automático. Sem a pasta `docs/` (uma imagem antiga, por exemplo), a tool simplesmente não aparece. |
| `metadocs.auto_context` | `true` | Quando o detector de palavras-chave reconhece uma pergunta sobre ela mesma, os trechos entram no próprio turno, sem uma chamada extra ao LLM. Desligado, só a tool responde. |
| `metadocs.top_k` | `3` | Quantas seções entram por consulta (1 a 8). |
| `metadocs.max_chars` | `1500` | Teto, em caracteres, dos trechos somados entregues ao modelo (300 a 6.000). |

## app_update {#app-update-config}

De onde o cérebro serve o APK do app Android ([API HTTP](api-http.md#app-update), [ADR-026](../decisions/ADR-026.md)). O servidor só lê a pasta.

| Opção | Padrão | O que faz |
|---|---|---|
| `app_update.dir` | `~/.juniper/app` | Pasta com `app-release.apk` e `latest.json`, escritos por `scripts/publish_app.sh`. Vazia ou ausente: `GET /app/update` responde `{"available": false}`. Em produção é `/home/juniper/.juniper/app`, montada somente leitura do diretório do host definido por `JUNIPER_APP_DIR` (padrão `./app-release`, [Visão geral da produção](producao.md#dados)). |

## web {#web-config}

A busca na web com failover ([ADR-031](../decisions/ADR-031.md)): a memória fala, a web ensina. A consulta que sai da VPS vai com os segredos mascarados e no máximo 300 caracteres.

| Opção | Padrão | O que faz |
|---|---|---|
| `web.enabled` | `true` | Liga as tools de web (`web_search`, `web_fetch`). Desligado, elas não aparecem para o modelo. |
| `web.search.providers` | Tavily (900 por mês), SearXNG, DuckDuckGo | Os provedores, **na ordem do failover**. Cada item tem `name` (`tavily`, `searxng` ou `duckduckgo`), `enabled`, `monthly_limit` (buscas por mês UTC; 0 = sem limite) e, só o SearXNG, `url` (sem URL ele é pulado). O Tavily também é pulado sem `JUNIPER_TAVILY_API_KEY`. |
| `web.search.searxng_url` | vazio | O endereço do SearXNG quando o provedor não traz o seu (no compose: `http://searxng:8080`, vindo de `JUNIPER_SEARXNG_URL`). Vazio: o provedor é pulado ([Produção](producao.md#searxng)). |
| `web.chat_search_tool` | `true` | Oferece `web_search` ao modelo na conversa. É uma tool de leitura: não grava nada na memória (ADR-039). |
| `web.search.max_results` | `5` | Teto de resultados por busca (1 a 10). |
| `web.search.timeout_seconds` | `10` | Tempo máximo de cada provedor antes de passar ao próximo. |
| `web.fetch.timeout_seconds` | `10` | Tempo máximo para baixar uma página (redirecionamentos inclusos). |
| `web.fetch.max_bytes` | `2000000` | Tamanho máximo lido de uma página; passou disso, o resto é ignorado e o texto vem marcado como cortado. |
| `web.fetch.max_redirects` | `3` | Redirecionamentos seguidos, cada um conferido de novo pela política. |
| `web.fetch.max_chars` | `8000` | Teto do texto extraído que volta para o modelo. |
| `web.search.quota_file` | `~/.juniper/web/quota.json` | O contador mensal de buscas por provedor (modo 600). Arquivo corrompido ou ausente começa o mês do zero. |

## Clima {#clima}

A tool `weather` usa a Open-Meteo, sem chave ([ADR-040](../decisions/ADR-040.md)). A produção precisa deixar a saída para `api.open-meteo.com` e `geocoding-api.open-meteo.com`.

| Opção | Padrão | O que faz |
|---|---|---|
| `weather.enabled` | `true` | Oferece a tool `weather` ao modelo. |
| `weather.timeout_seconds` | `10` | Tempo máximo de cada chamada à Open-Meteo. |
| `weather.forecast_days` | `3` | Dias de previsão quando o pedido não diz (1 a 7). |
| `weather.geocoding_url` | `https://geocoding-api.open-meteo.com/v1/search` | Onde o nome da cidade vira um ponto. |
| `weather.forecast_url` | `https://api.open-meteo.com/v1/forecast` | De onde vem a previsão. |

## Despertador {#despertador}

O cérebro prepara a música e as frases antes do alarme ([ADR-040](../decisions/ADR-040.md)).

| Opção | Padrão | O que faz |
|---|---|---|
| `alarm.enabled` | `true` | Liga a preparação dos pacotes (as tools de alarme dependem só do MongoDB). |
| `alarm.prepare_lead_hours` | `14` | Quantas horas antes do disparo o pacote é feito (1 a 48). |
| `alarm.tick_minutes` | `5` | De quanto em quanto tempo o cérebro confere se há pacote a preparar. |
| `alarm.phrases` | `8` | Quantas frases de despertar por pacote (4 a 12). |
| `alarm.pack_valid_minutes` | `180` | Quanto tempo depois do disparo o pacote ainda vale (10 a 1440). |
| `alarm.briefing_topics` | `[greeting, day, weather, news]` | Os tópicos do bloco da manhã, **na ordem em que ela os diz**. Ids desconhecidos são ignorados; um tópico novo entra registrando um módulo (`brain/alarm/briefing.py`). |
| `alarm.topic_timeout_seconds` | `20` | Tempo máximo de cada tópico; passou disso, ele vira uma frase honesta e o bloco segue. |
| `alarm.news_query` | `principais notícias de hoje no Brasil` | A busca (`web_search`) do tópico de notícias. |

## Serviços MCP {#mcp}

Outras aplicações suas ([Serviços MCP](mcp.md), [ADR-041](../decisions/ADR-041.md)). Vazio por padrão.

| Opção | Padrão | Efeito |
|---|---|---|
| `mcp.services` | `{}` | mapa de nome (letras minúsculas e números; prefixa as tools) para o serviço |

Cada serviço tem `url` (obrigatória, `http` ou `https`), `token_file` (arquivo do token Bearer), `timeout_seconds` (10), `private` (`true`: fora dos logs, da memória e do sonho) e `tools` (nome da tool no serviço para `read`, `write`, `destructive` ou `forbidden`; o que faltar é `write`).

## Como adicionar uma opção {#adicionar}

1. Crie ou altere o submodelo pydantic em `brain/config.py`.
2. Atualize o `config.yaml.example`.
3. Adicione o teste em `tests/test_config.py` e a opção nesta página (um teste confere que toda opção das settings aparece aqui).

## Para saber mais {#para-saber-mais}

- [Memória V4](memoria-v4.md) (Documentação Técnica): O mapa da V4, a migração dos dados antigos e o que foi verificado.
- [Registro de atividade e Auditoria](atividade.md) (Documentação Técnica): O que `activity.*` liga, como a frase é traduzida e a tela Auditoria.
- [Ambiente Docker](dev-docker.md) (Ambiente Local): Referência do ambiente de desenvolvimento em contêineres: serviços, portas, variáveis, o que recarrega sozinho, como acompanhar logs e banco, e os problemas comuns.
- [Instalação sem Docker (modo local)](install.md) (Ambiente Local): O instalador da Juniper: o cérebro dentro do próprio terminal (modo local), sem contêineres, a partir de uma máquina limpa.
- [LLM](llm.md) (Documentação Técnica): O contrato LLMProvider, os tipos, os erros, os três providers, o streaming e o LLMRouter com failover.
- [Observabilidade](observabilidade.md) (Documentação Técnica): O log técnico (JSONL, um arquivo por dia), `juniper logs`, a captura das requisições HTTP, a rotação diária e a medição de tempo por etapa.
- [Metadocumentação](metadocs.md) (Documentação Técnica): Como a Juniper responde sobre a própria arquitetura: detector de perguntas por palavras-chave, busca BM25 local na documentação, contexto automático e a tool docs_search.
- [Memória de longo prazo](memoria-longo-prazo.md) (Documentação Técnica): Embeddings locais, VectorStore, extração em segundo plano, recuperação (RAG), perfil do usuário e as tools de memória.
- [Agenda Google](google-calendar.md) (Documentação Técnica): Ler, marcar, alterar e desmarcar compromissos no Google Calendar, com checagem de conflitos.
- [Visão geral da produção](producao.md) (Produção): Como a Juniper roda em produção num servidor qualquer: topologia, requisitos, modelo de segurança, configuração, dados e o roteiro das páginas seguintes.
- [Deploy do cérebro numa VPS](deploy-vps.md) (Produção): Tutorial completo para levar o cérebro a uma VPS de qualquer provedor: acesso e SSH, sistema, Docker, rede privada, firewall, segredos, subida, verificação e varredura de portas.
- [Integrações Google Cloud e Groq](integracoes-producao.md) (Produção): Como ligar no servidor a agenda do Google, a música do YouTube e a voz (Google Text-to-Speech e Groq), com as credenciais, a configuração e a verificação de cada uma.
