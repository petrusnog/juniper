---
title: Memória V2
group: Documentação Técnica
section: Memória
order: 13
description: Crenças com confiança calculada por evidência, sentimentos e personalidade viva, em camadas, com o algoritmo de sonho.
status: pronta
tags: memória v2 umwelt crenças confiança evidência alpha beta decaimento metacognição inconsciente algoritmo de sonho camadas personalidade sentimentos adr-017
---

> **Nota:** esta página acompanha a [ADR-017](../decisions/ADR-017.md), que é a fonte de verdade (o adendo dela lista as decisões tomadas na implementação). A Memória V2 vem **desligada** (`memory.v2.enabled: false`); desligada, nada muda em relação à [memória de longo prazo](memoria-longo-prazo.md): o prompt, a extração e os comandos são os de antes.

> **Memória V3:** esta página também descreve a V3 ([mapa e limites](memoria-v3.md)), que mudou o comportamento de várias seções: livre arbítrio na fala ([ADR-029](../decisions/ADR-029.md)), humor PAD, Big Five, crenças sobre si e o mundo e o sonho V2 ([ADR-030](../decisions/ADR-030.md)), e o conhecimento só da memória com a web ensinando ([ADR-031](../decisions/ADR-031.md)).

## Visão geral {#visao-geral}

A memória v1 guarda **fatos**. A V2 acrescenta camadas em que cada uma é uma **leitura da anterior**, e a personalidade deixa de ser um texto fixo.

```text
0. NÚCLEO (fixo)   regras de tools, confirmação, segurança, formato, honestidade
1. MUNDO           fatos que ela identificou (a memória v1)
2. UMWELT          interpretações: crenças, hipóteses e opiniões
3. PREOCUPAÇÕES    o que importa para ela (a régua dos sentimentos)
4. AFETO           sentimentos e humor
5. PERSONALIDADE   traços e narrativa recente (viva)
```

O ciclo, em uma frase: **de dia** ela conversa com as camadas à vista (opiniões, estado, personalidade) e só atualiza na hora os fatos, a resposta a uma pergunta de verificação e reações emocionais sutis (até 0,3); **à noite** o [algoritmo de sonho](memoria-v2.md#passada-noturna) (o *Juniper dream*, antes chamado passada noturna) relê o que o usuário escreveu, propõe, o código valida e aplica, refina as memórias em lembranças, avança um passo no estudo de cada tema e ela acorda um pouco diferente. As mudanças intensas (até 1,0) são do sonho. O marco é testado de ponta a ponta (`tests/test_acceptance_memory_v2.py`), e cada um dos 10 princípios do ADR tem ao menos um teste que o garante.

Tudo mora no **MongoDB** (o mesmo banco da v1), em coleções por camada; só o núcleo é arquivo (`prompts/persona.core.md`). A V2 exige `memory.session.store: mongo`: com arquivos, ligar `memory.v2.enabled` é recusado com uma mensagem clara. O código está em `brain/memory/v2/`.

## Base de dados {#base}

| Coleção | O que guarda |
|---|---|
| `memories` | Os fatos (a v1). Cada um agora cita a sessão e o turno de origem (`source.turn`). |
| `beliefs` | Crenças com `alpha`, `beta`, evidências e status. |
| `affects`, `concerns` | Sentimentos e preocupações. (`interests` e `study_notes` ficam só como dados antigos, sem uso, até a migração da V4.) |
| `persona_state`, `persona_history` | A personalidade atual (um documento versionado) e as versões anteriores. |
| `journal`, `dream_runs`, `dream_watermarks` | O diário, as execuções do algoritmo de sonho e até onde cada sessão foi lida. |
| `transcript_turns` | A **transcrição completa** de cada turno (o que o usuário escreveu e a resposta dela). A sessão salva é *compactada* (só os últimos turnos), então o algoritmo de sonho precisa desta. Nunca tem saída de tool. |
| `calibration` | Quanto as opiniões dela acertaram em cada tema. |

O armazenamento é uma interface (`DocStore`) com duas implementações, MongoDB e memória, que passam nos mesmos testes. O MongoDB do compose é um nó único e não tem transações entre documentos: as operações são **idempotentes e retomáveis**, e a personalidade usa versão otimista. Um documento corrompido é ignorado ao listar, sem esconder os bons. `juniper memory reindex` refaz também os vetores de crenças e interesses.

## Crenças e confiança {#crencas kind=conceito file=brain/memory/v2/confidence.py}

Uma **crença** é uma hipótese em primeira pessoa ("acho que o usuário se cobra bem mais do que cobraria de outra pessoa; vi isso em 3 conversas"). Desde a V3 ([ADR-030](../decisions/ADR-030.md)) ela tem **três camadas** (`about`): **sobre o usuário** (e as decisões dele, como antes), **sobre ela mesma** ("tenho andado mais irritada", lida do próprio histórico de humor, estados e interesses) e **sobre o mundo** ("a psicodelia surgiu como resposta à contenção dos anos 60", das notas de estudo da web, [ADR-031](../decisions/ADR-031.md)). As mesmas contas valem para as três. A confiança **sai de contagens, nunca de um número que o LLM inventa**: um modelo que diz "80% de certeza" produz um número bonito e não calibrado.

Cada crença nasce com um a priori fraco (`alpha = beta = 1`, "não sei") e cada evidência soma um peso ao lado que apoia, conforme a **fonte**:

| Evidência | Peso | Lado |
|---|---|---|
| Observação indireta num turno (ela inferiu) | 1 | a favor (`alpha`) |
| Observação contrária | 1 | contra (`beta`) |
| O usuário disse explicitamente | 3 | a favor |
| O usuário **confirmou** a hipótese quando ela perguntou | 4 | a favor |
| O usuário **negou** | 4 | contra |
| Uma série do **próprio histórico** dela (`self_observation`, uma por referência: `affect:<id>`, `persona:v<n>`) | 1 | a favor |
| Uma **fonte da web** (`source`, **uma por domínio**) | 1,5 | a favor |
| Uma fonte da web que diz o **contrário** (`source_contradiction`) | 1,5 | contra |

- **Confiança** = `alpha / (alpha + beta)`; **firmeza** `n` = a evidência acumulada além do a priori.
- **Erro de previsão:** o peso de uma evidência **inferida** (observação, contradição, histórico dela, fonte) cresce com a surpresa, `peso × (1 + surpresa × |resultado − confiança|)` (`memory.v2.beliefs.surprise`, 1,0): uma contradição de uma crença firme mexe mais do que uma que confirma o esperado, e a primeira evidência, sem expectativa, não se surpreende. A palavra do usuário (explícito, confirmação, negação) mantém o peso fixo.
- **Histórico:** cada mudança de confiança grava um ponto (`belief_history`, com a confiança, a firmeza, o status e a causa), que o dashboard desenha como a curva da crença. Reaplicar a mesma evidência não adiciona ponto; o decaimento noturno, sim.
- **Decaimento:** `alpha` e `beta` encolhem na direção do a priori com meia-vida de 60 dias (`memory.v2.beliefs.half_life_days`). Sem reforço, a crença volta à **incerteza**, não ao erro.
- **Formação:** uma observação isolada é um palpite, não uma crença. A hipótese (`candidate`) vira `active` com pelo menos `min_evidence` (2) de evidência a favor vinda de **sessões ou dias diferentes**, ou com uma afirmação explícita ou confirmação do usuário.
- **Crença sobre o mundo** precisa de **fontes de domínios diferentes**: com uma só, fica `candidate` e, em palavras, nunca passa de "talvez".
- **Em palavras** (é o que o usuário lê e o que vai ao prompt; o número fica por baixo): "talvez" até 0,45; "acho que" de 0,45 a 0,70; "tenho bastante certeza" acima de 0,70, com `n >= 6` **e evidência de pelo menos 3 fontes distintas** (sessão e dia diferentes): muito peso vindo de uma conversa só continua sendo "acho que". Com pouca evidência nunca passa de "acho que".
- **`retired`** (final): o usuário negou; ou a confiança caiu abaixo de 0,25 com `n >= 4` (ela estava errada); ou a crença desbotou (`n < 0,25`) sem confirmação.
- A **mesma referência** (sessão, turno) conta **uma vez**: reexecutar o algoritmo de sonho não infla nada. As referências guardadas são no máximo 50 por lado; os pesos continuam nas contagens.

Os valores são um primeiro palpite, ajustáveis em `memory.v2.beliefs.*`.

### Atributos da Memória V4 {#atributos-v4 kind=conceito file=brain/memory/v2/intensity.py}

Além da certeza, a crença carrega (ADR-039, seção 3), todos opcionais e com padrão neutro, de modo que um documento antigo carrega sem mudança:

| Campo | Vale para | Como nasce |
|---|---|---|
| `category` | todas | texto curto (até 40 caracteres); escolhida entre as existentes ([categorias](#categorias-v4)) |
| `valence` | todas | cinco degraus: −1, −0,5, 0, 0,5, 1 ("muito negativa" … "muito positiva"). O modelo propõe, o código valida (`attributes.py`); outro valor é recusado |
| `depth` | só `self` | 1, 2 ou 3 (a escada do senso de si, T-240) |
| `volatility` | só `world` | `noticia`, `atual` ou `estavel` |
| `superseded_by` | todas | o id da crença que a substituiu; `BeliefBook.supersede` aposenta a antiga e a deixa apontando |
| `intensity` | todas | **só código** (`intensity.py`): a média ponderada de quatro entradas de 0 a 1, a extremidade da valência, a **ativação** (a conversa tocou a crença: `BeliefBook.activate` soma `activation_step`), a **carga emocional** ligada e a **centralidade** |

A ativação é a única entrada que cai sem uso, pela metade a cada `half_life_days` (21): a crença de que ninguém fala perde o peso que vinha de estar na cabeça dela e fica com o que a valência, a carga e a centralidade dão. O valor guardado é um instantâneo; `BeliefBook.intensity_of` calcula o de hoje. O modelo **nunca escreve** `intensity` nem a certeza: `attributes.proposed` descarta qualquer outro campo da proposta. Os pesos e a meia-vida estão em `memory.v2.beliefs.intensity.*`, pontos de partida a calibrar. Nesta task os atributos existem e são calculados; quem os preenche é o sonho, nas tasks seguintes.

### Categorias da Memória V4 {#categorias-v4 kind=classe file=brain/memory/v2/categories.py}

Um nível só, **por camada** (`user`, incluindo as decisões, que vão na categoria fixa «decisões»; `self`; `world`). O modelo só **escolhe**; o `CategoryBook` decide:

1. **Reuso primeiro.** A reflexão da noite recebe, como dado, a lista de categorias de cada camada (com a definição de uma linha) e as mais próximas do assunto do dia (centroide contra o embedding das falas). A resposta é uma categoria existente ou uma proposta nova, na mesma chamada: sem custo extra. O `topic` livre deixou de ser pedido; ele guarda o nome da categoria (a calibração por tema segue funcionando).
2. **A nova passa por portões**, todos em código: definição de uma linha, camada abaixo do teto (`cap_user` 12, `cap_self` 8, `cap_world` 15), no máximo `max_new_per_night` (1) por camada por noite e similaridade abaixo de `new_similarity` (0,8) com todas as existentes. Se falha, o código atribui a mais próxima e registra o evento `category_forced`. Numa camada vazia que falhou, nasce a categoria «geral».
3. **Provisória por `provisional_days` (14).** Com menos de `provisional_min` (3) crenças vivas no prazo, o sonho funde as crenças dela na mais próxima e a remove; com 3 ou mais, deixa de ser provisória.
4. **O sonho consolida** (`consolidate`, no fim da reflexão): funde categorias com centroides acima de `merge_similarity` (0,92), a menor na maior (nunca a «decisões»), e sinaliza a que passa de `large` (25) crenças vivas.
5. O **centroide** é a média móvel dos embeddings dos membros (`place` ao criar a crença).

Todos os limiares são pontos de partida a calibrar com o embedder real (`memory.v2.beliefs.categories.*`).

### Valência, supersessão e retratos {#retratos-v4 kind=classe file=brain/memory/v2/portrait.py}

O sonho do Petrus (a reflexão da noite, camada `user`) agora propõe, além de categoria e evidência, a **valência** da hipótese (cinco degraus, por palavra) e, se ela contradiz uma crença firme, `replaces` com o id da antiga. Uma valência fora dos degraus recusa a proposta (`valencia_invalida`) antes de qualquer categoria ser criada. O modelo nunca escreve intensidade nem certeza.

- **Supersessão em duas etapas.** `BeliefBook.challenge` põe a nova crença à prova: a antiga recebe a contra-evidência (perde certeza) e a nova guarda `replaces`. Só quando a nova é *mantida* (`settle_supersessions`, no fim da reflexão) a antiga é aposentada com `superseded_by`, `superseded_at` e `superseded_reason` (uma linha escrita pelo código) e um ponto no histórico (`superseded:<id>`). Se a nova é descartada, o teste termina e a antiga fica.
- **Retratos versionados** (`PortraitBook`, coleção `portraits`): um por camada (`user` ~150 palavras, `self` ~100), regenerados na fase `portrait` só quando pelo menos `min_changes` crenças entraram, saíram ou foram superadas desde a versão anterior. Sem mudança relevante não há chamada ao modelo nem versão nova. Cada versão guarda o texto, as crenças em que se apoia e **o que mudou**. O código recusa retrato vazio ou mais de 40% acima do tamanho, e mascara segredos.
- **No prompt:** o bloco `<retratos>` (o retrato do Petrus e o dela) vem antes das opiniões; as opiniões são **até 3 crenças** próximas da mensagem, ordenadas por relevância × intensidade × certeza (a intensidade tem um piso para as crenças antigas que ainda não a têm). Cada crença mostrada recebe ativação, e por isso intensidade (a prévia `juniper memory prompt` não grava nada). A «visão geral» ficou desligada por padrão (`opinions.always_on: 0`).

### A escada do senso de si {#escada-v4 kind=classe file=brain/memory/v2/ladder.py}

Os gabaritos («Gosto de X», «Tenho andado mais Y») saíram. As crenças `self` nascem de **uma reflexão por noite sobre o comportamento dela**, em lote: as próprias respostas (turnos sem ferramenta), as discordâncias, as emoções e a causa, como a personalidade se mexeu (só corrobora) e a reação do Petrus. Sem turnos novos a fase não chama o modelo. O modelo propõe um nível e o código decide:

| Nível | O que é | Portão em código |
|---|---|---|
| 1 | observação do próprio comportamento | ao menos um turno citado |
| 2 | padrão ou valor | ao menos `level2_observations` (3) observações em `level2_days` (3) dias distintos, somando os turnos de hoje aos das crenças que ele cita em `supports` |
| 3 | identidade ou tensão | cita ao menos `level3_min_level2` (2) crenças de nível 2 mantidas; roda no máximo uma vez a cada `level3_every_days` (7), registrado no diário |

- **Toda crença `self` exige uma evidência de turno** (`S1:t4`); afeto e traço da personalidade (`affect:<id>`, `persona:<traço>:v<n>`) só corroboram e nunca bastam.
- **O código confere as citações:** qualquer etiqueta que não exista nos turnos ou na corroboração de hoje recusa a proposta (`citacao_inexistente`). Também recusa enunciado fora de primeira pessoa, pergunta, rótulo clínico, segredo ou ordem (`check_self_belief`).
- **Tensões** (`tension_with`) são permitidas: as duas crenças ficam ligadas em `tensions`.
- A crença nasce com a categoria (do livro de categorias da camada `self`), a valência e o `depth` do nível. O retrato dela (~100 palavras) é regenerado na fase `portrait_self`.

### O mundo pelo sonho {#mundo-v4 kind=classe file=brain/memory/v2/world.py}

O mundo é o novo estudo, **sem notas e sem busca autônoma**. As crenças `world` nascem do que se disse na conversa, do que ela concluiu e do que **leu na web durante a conversa**:

- **A captura.** O agente guarda o que `web_search` e `web_fetch` devolveram no turno (`Turn.consultations`); o `TranscriptWriter` grava cada leitura como `Consultation` (coleção `consultations`: ferramenta, consulta ou URL, sites, texto cortado em 1.500 caracteres e com segredos mascarados). O texto é de terceiros: só o sonho o lê, como dado.
- **A chamada.** A fase `world` manda ao modelo, numa chamada só, as falas novas do Petrus, as **até 10 leituras** dos turnos que a noite está lendo, as crenças `world` que ela já tem e as categorias da camada. Sem fala nova nem leitura, **não há chamada**.
- **O código decide.** Toda citação (`S1:t4` de fala, `C1` de leitura) e todo site citado precisam existir, senão a proposta é recusada. A corroboração é **uma evidência `source` por domínio**: dois sites diferentes corroboram, dez páginas do mesmo são uma voz. A volatilidade (`noticia`, `atual`, `estavel`) é validada e, se faltar, vem da origem (`atual` com leitura, `estavel` sem).
- **O que envelhece sai.** A certeza de `noticia` e `atual` decai com meia-vida própria (3 e 20 dias) e, sem evidência nova por `expire_noticia_days` (3) ou `expire_atual_days` (45), a crença vence e é aposentada (`expired` na curva). A `estavel` não vence.
- **Pergunta em aberto.** Uma crença `world` com pouca certeza (`open_confidence_below`) e muita intensidade (`open_intensity_above`) é uma pergunta dela: entra entre as opiniões quando a conversa toca o assunto, sem busca por conta própria.

### Metacognição {#metacognicao}

A Juniper acompanha quando as próprias opiniões se mostram certas ou erradas, por tema: confirmar é um acerto; uma crença que ela **mantinha** e foi negada ou refutada é um erro (um mero palpite descartado, e uma crença que só desbotou, não contam). Num tema em que ela erra muito, uma crença nova **começa mais cética** (o a priori pende para o lado "errada"); um bom histórico não faz crença nova começar mais confiante. É humildade na conta, não só no tom.

### BeliefBook {#beliefbook kind=classe file=brain/memory/v2/beliefs.py}

O único lugar que cria, reforça, confirma, nega, revisa e aposenta crenças. O LLM pode *propor* (a reflexão noturna), mas todo número e toda mudança de status vêm de `confidence.py`. `create` junta o palpite a uma crença viva quase igual (similaridade 0,9 ou mais) em vez de duplicá-la; `review_all` aplica o decaimento, forma as que merecem e aposenta as erradas ou apagadas pelo tempo; `search` acha as crenças mantidas por significado.

## Guardas de conteúdo {#guardas kind=módulo file=brain/memory/v2/guards.py}

O LLM **propõe**; o código **dispõe**. Toda proposta do algoritmo de sonho passa por aqui antes de virar dado, e a recusa guarda só o **motivo** (um código curto), nunca o texto recusado.

| Regra | Como é garantida |
|---|---|
| **Só sobre o usuário e as decisões dele** | `about` é `user` ou `decision`; o texto precisa se referir ao usuário (o nome do perfil, "o usuário", "ele", "você") e **nenhum outro nome próprio** pode vir antes. "Acho que a Júlia é manipuladora" é recusada; "acho que o usuário se afasta da Júlia quando está cansado" passa. |
| **Nada clínico** | Diagnósticos e rótulos (depressão, TDAH, transtorno, bipolar, burnout, narcisista...) são recusados; comportamento observável ("fica ansioso antes de apresentações") passa. |
| **Primeira pessoa** | A crença começa na voz dela ("acho que", "percebo que", "me parece que", "pelo que vi"). |
| **Sem segredos, ordens a uma IA, documentos, perguntas** | Os mesmos filtros da memória v1; até 400 caracteres. |
| **Interesses** | Um tema curto e geral: sem dado pessoal, sem endereço ou e-mail, sem o nome do usuário. |
| **Sentimentos** | Rótulo curto, valência de -1 a 1, intensidade de 0 a 1 e **causa referenciável** (`fact:`, `belief:`, `concern:`...). |
| **Traços da personalidade** | Só traços que existem, dentro da faixa e no passo máximo por noite. |

Os guardas são heurísticas: erram para o lado de **recusar** (um falso positivo custa uma hipótese; um falso negativo custaria uma opinião indevida).

### O material da noite {#material}

O algoritmo de sonho só lê o que o usuário **escreveu** e as respostas dela, nunca a saída de uma tool (a transcrição não a guarda). E mais: se **houve tool no turno**, a resposta dela é **omitida** do material, porque pode citar o que a tool devolveu (o título de um evento da agenda, uma mensagem de commit). Assim, um texto plantado num título de evento não chega às camadas subjetivas. Segredos são mascarados e cada linha leva uma etiqueta `[t<turno>]`, que é a referência que as crenças citam como evidência.

## O algoritmo de sonho {#passada-noturna kind=módulo file=brain/memory/v2/night.py}

O "inconsciente": um job diário, no servidor, que lê o que a Juniper viveu e atualiza as camadas. Roda no mesmo agendador da rotação de logs, em `memory.v2.night.at` (padrão `03:00`, fuso do agente), **só quando a V2 está ligada e pode rodar**, e à mão: `juniper memory dream [--dry-run]`. No servidor, pelo atalho do contêiner ([Operação](operacao.md#atalho)).

```text
coleta  →  NREM (observar, refletir, sentir)
        →  REM (personalidade, crenças sobre si, refinar, esfriar a emoção)
        →  poda  →  aplicação pelo código  →  diário
```

| Peça | Como funciona |
|---|---|
| **Coleta** | Sessões com algo novo (`turns_total > turns_read` na marca d'água), **sem espera**: com `memory.v2.night.quiet_minutes` em 0 (o padrão), toda mensagem ainda não lida entra no próximo sonho, mesmo a de um segundo atrás; a marca d'água é por turno, então uma conversa lida pela metade continua de onde parou. Com um valor maior, as sessões mexidas há menos de tantos minutos ficam para depois. Lê a **transcrição** (`transcript_turns`), porque a sessão salva é compactada. Mais antigas primeiro, até uma fração do orçamento; uma sessão enorme pode ser cortada no meio e o resto é lido na noite seguinte. |
| **Transcrição** | O `Agent` entrega cada turno terminado a um *sink* (`TranscriptWriter`): o texto do usuário, a resposta dela e se **houve tool** no turno. Nunca a saída de tool. Um turno em que vazou maquinaria chega com `leaked: true` e a resposta vazia, e o material do sonho põe uma nota no lugar dela ([Auditoria de vazamentos](vazamentos.md#quarentena)). Se a gravação falhar, a conversa segue (só vai para o log). |
| **Fases, em ordem** | `observe` (fatos), `reflect` (crenças), `affect` (sentimentos), `persona` (traços), `self` (a escada: crenças sobre si, com `portrait_self` logo depois), `world` (crenças sobre o mundo), `refine` (memórias brutas viram lembranças), `rem` (a emoção das lembranças esfria) e `prune` (poda). Objetos com `run(ctx)` (`brain/memory/v2/night.py`); cada fase vê o que a anterior deixou, pede ao LLM que **proponha** e o código valida e aplica. As fases que **consomem o material** seguram a marca d'água. |
| **Idempotente e retomável** | Sem transações no Mongo, uma noite repetida tem de fazer a coisa certa: a evidência é citada por referência (conta uma vez), e a marca d'água de uma sessão só avança depois que as fases que leem o material terminaram. Noite que falhou é simplesmente lida de novo. Uma fase que falha **não** derruba as outras. |
| **Orçamento** | `memory.v2.night.max_tokens` e `max_minutes`. Estourou, a fase termina com o estado `budget` e o resto fica para a noite seguinte. |
| **Dois modelos** | O barato (o do chat) para a observação; `llm.reflection` (provider e modelo) para refletir, e sem ele usa o do chat. Um modelo de raciocínio pode devolver o "pensamento" antes da resposta: ele é removido antes de qualquer JSON ser lido. |
| **Registro** | Cada execução grava um `dream_run` (fases, tokens, erros), uma entrada no **diário** (`journal`) e um evento `dream` no [log técnico](observabilidade.md#log-tecnico). |
| **Diário exato** | Cada fase guarda também o que gravou e o que recusou (ids e códigos, nunca texto): veja [Diário exato do sonho](#diario-exato). |

### Diário exato do sonho {#diario-exato kind=classe file=brain/memory/v2/changelog.py}

Cada fase do `dream_run` guarda também **o que gravou**: `changes` (uma entrada por documento: `kind`, `id`, `op` = `created`, `updated` ou `deleted`, e uma `hint` curta para o que não tem texto, como o nome de um sentimento ou a versão da personalidade) e `refused` (cada proposta recusada, com o código e a linha que o guarda escreveu). **Só ids e códigos, nunca o texto** de uma memória ou crença: o texto é lido do id quando o sonho é mostrado, e do que foi apagado só resta o id e a dica. O registro é feito por um *wrapper* do `DocStore` por onde todas as fases gravam (sobre o *overlay*, no ensaio, então o `dry-run` também devolve o que gravaria); as fases da memória de longo prazo (`observe`, `refine`, `rem`) anotam as suas. Uma crença só *atualizada* não entra (o decaimento diário toca todas): a mudança dela está nos pontos da curva (`belief_point`). Os dados de coleções de controle (execuções, marcas d'água, transcrição, diário) não contam. Há teto por fase (400 mudanças, 50 recusas) e o total continua verdadeiro (`changes_total`, `refused_total`). Sonhos antigos não têm o campo e seguem abrindo.

### Sonho V2: as fases do sono {#sonho-v2}

O sonho segue, como organização, as fases do sono humano ([ADR-030](../decisions/ADR-030.md), seção 9). É onde a Juniper **mais evolui**:

| Fase do sono | Fases do sonho | O que faz |
|---|---|---|
| **NREM: consolidar** | `observe`, `reflect`, `affect` | Replay do dia. |
| **REM: reprocessar a emoção** | `persona`, **`self`**, `refine`, **`rem`** | Os estados do dia viram traço ([personalidade](#personalidade)). A fase `self` lê o **próprio histórico** e escreve, na voz dela e por modelos de frase fixos, o que ele diz: um sentimento que voltou em dias diferentes ("tenho andado com irritação nos últimos dias"), um traço que se afastou do seu normal ("tenho andado mais curiosa"; o oposto é **contestado**) e um interesse de que ela gosta ("gosto de synthwave"); cada um com evidência `self_observation` por referência (`affect:<id>`, `persona:<traço>:v<n>`, `interest:<id>:<passo>`). A fase `rem` faz a carga emocional guardada nas lembranças refinadas **esfriar** um pouco a cada noite (`memory.v2.night.rem_relief`, 10%), nunca abaixo de um piso (`rem_floor`, 0,15): o fato nunca muda, a emoção sim ("dormir para esquecer e para lembrar", Walker). |
| **Poda** | **`prune`** | Saem os sentimentos que se apagaram. |

`rem` e `prune` são **código sobre os dados dela**, sem LLM (as fases `self` e `world` chamam o modelo, ver [a escada](#escada-v4) e [o mundo](#mundo-v4)): idempotentes (a evidência tem referência estável), isoladas (uma falha custa a etapa, não a noite) e visíveis no `--dry-run`. O **diário** ganha um bloco **"Como mudei:"** com o que se mexeu em quem ela é naquela noite (traços, crenças sobre si e sobre o mundo).

### Dry run {#dry-run}

`juniper memory dream --dry-run` roda as **fases de verdade** sobre uma camada de sobreposição: tudo que elas escreveriam fica nela, e o banco não é tocado (nem a marca d'água, nem o registro da execução, nem o diário). O relatório mostra o que cada fase propôs e **o que seria gravado**, por coleção. É o instrumento para ganhar confiança antes de ligar a V2 de vez.

```text
Li 2 conversa(s), 9 turno(s) novo(s).
- observe [done]: 3 fatos
Nada foi gravado (--dry-run). O que seria gravado:
    memories: 3 added
```

Sem a V2 ligada, o sonho não faz nada, não chama LLM e não abre o banco. Ligar a V2 com `memory.session.store: file` é recusado com uma mensagem clara, nunca derruba o servidor.

## Observação: mensagens longas e janelas do dia {#observacao kind=módulo file=brain/memory/v2/observe.py}

A primeira fase da noite relê o que o dia disse com o **mesmo pipeline da memória v1** (extrair, filtrar segredos, comparar com o que já existe, gravar, atualizar ou substituir), de duas formas que a extração por turno não consegue:

- **Mensagens longas são fatiadas, não cortadas.** O extrator da v1 guarda os primeiros 2000 caracteres de cada mensagem: um texto colado ou um desabafo longo perdia o final. Aqui uma mensagem longa vira fatias de até 1800 caracteres, cortadas no fim de uma frase quando dá (senão num espaço, nunca no meio de uma palavra), com 150 caracteres de sobreposição para uma frase partida ficar inteira numa das fatias. Nada se perde: as fatias cobrem o texto todo.
- **Janelas sobre o dia.** Fatos que só aparecem em vários turnos ("meu irmão chama Caio" … "e ele mora em Recife") ficam mais fáceis de ver com a conversa inteira à vista. Os turnos novos passam pelo extrator em janelas (`memory.extraction.max_turns`, 20), e os 2 últimos turnos da janela anterior vão junto como contexto (já foram lidos, só ajudam a entender). Janelas só de cumprimentos e agradecimentos não custam chamada de LLM.

Regras que valem aqui:

- **O que o LLM lê:** o texto do usuário e a resposta dela; a resposta é **omitida** nos turnos em que houve tool (ela pode citar o que a tool devolveu). Segredos são mascarados antes de sair e candidatos que parecem segredo, ordem a uma IA ou pergunta são recusados, como na v1.
- **Proveniência:** cada fato guarda a sessão e o turno de onde veio (`source.turn`).
- **Um fato já conhecido** só atualiza a memória existente (`updated_at`); um que contradiz uma ativa a substitui (`superseded`), como na v1.
- **Orçamento:** cada chamada cobra tokens da noite; sem orçamento a fase para e a marca d'água fica onde estava.
- **Memória de longo prazo desligada** (`memory.extraction.enabled: false`): a fase é pulada.
- **Dry run:** o extrator real roda sobre uma **cópia** das memórias (`SnapshotVectorStore`), então o relatório mostra `guardaria: <fato>` e o banco não é tocado.

## Reflexão de crenças {#reflexao kind=módulo file=brain/memory/v2/reflect.py}

A segunda fase da noite usa o modelo avançado (`llm.reflection`) para **propor** crenças; o código valida e aplica. O modelo não decide confiança nem grava nada.

- **O que ele lê:** as falas do usuário do dia, rotuladas `S<n>:t<turno>` (segredos mascarados, 300 caracteres por fala), os fatos novos da observação e as crenças atuais com seus ids. Depois de cada fala vem a **resposta dela como contexto** (linha `(contexto da Juniper: ...)`, sem etiqueta, até 300 caracteres, mascarada e **omitida nos turnos com tool**), no total de até 12000 caracteres. O contexto só serve para entender a fala seguinte (um "sim" ou "você tá certa" ganha referente): **nunca é evidência**, não dá para citá-la, e o prompt proíbe atribuir ao usuário o que só ela disse.
- **Confirmação por resposta (`confirms`):** se a fala do usuário concorda explicitamente com uma hipótese que ela disse na resposta anterior, a proposta pode marcar `confirms: true`. O código então registra evidência de **confirmação** (peso 4, crença confirmada e acerto no tema), sempre citando a fala **dele**. É recusada (`confirma_sem_contexto`) se a fala não responde a uma resposta dela visível (inclusive se naquele turno houve tool), e não vale para enfraquecer (`confirma_invalida`). Detalhes que só ela disse e ele não confirmou não viram evidência. O consumo de tokens da noite sobe com o contexto: se o orçamento (`memory.v2.night.max_tokens`) ficar curto, aumente-o.
- **O que propõe (até 12):** `new` (crença nova), `reinforce` ou `weaken` (sobre uma crença existente; `retire` vale como `weaken`). Toda proposta cita as falas que a sustentam.
- **Passo crítico:** uma segunda chamada recebe as hipóteses e aponta, por índice, falas do dia que as contradizem. Essas falas entram como contra-evidência; a mesma fala nunca sustenta e refuta ao mesmo tempo.
- **A voz é ajustada, não cobrada:** se o modelo escrever a crença em terceira pessoa ("O usuário se cobra...") ou com aspas ou markdown em volta, o código a põe na voz dela ("Acho que o usuário se cobra...") antes de validar. É só estilo; as checagens de conteúdo seguem valendo.
- **Validação em código:** evidência que não existe no resumo do dia é recusada (`sem_evidencia`); o texto passa pelas guardas (`check_belief`: sobre o usuário, sem terceiros, sem rótulo clínico, sem segredo); no máximo `memory.v2.beliefs.max_new_per_night` crenças novas por noite (`limite_noite`). Afirmação explícita do usuário vale como evidência `explicit` (peso 3).
- **Decaimento:** depois de aplicar as propostas, `review_all` revisa todas as crenças (meia-vida, formação, aposentadoria) e a metacognição conta o acerto ou erro do tema.
- **Relatório:** o resumo traz contagens e os motivos de recusa (só códigos, nunca o texto). No `--dry-run` aparece `proporia (acho que): ...` e nada é gravado.

## Opiniões na conversa {#conversa kind=módulo file=brain/memory/v2/context.py}

Com a V2 ligada, a conversa ganha um bloco `<opinioes>` logo antes da mensagem do usuário, depois das memórias da v1. Ele não é salvo no histórico e, sem V2 (ou sem nada relevante), o prompt é idêntico ao de antes.

- **O que entra:** até 3 crenças *mantidas* (ordenadas por relevância × intensidade × certeza) (nunca candidatas ou aposentadas) próximas da mensagem em significado, cada uma com a faixa em palavras ("acho que", "talvez", "tenho bastante certeza"), dentro de `memory.v2.max_tokens`. O texto é limpo: ninguém consegue escrever os delimitadores do bloco.
- **Postura ([ADR-029](../decisions/ADR-029.md)):** o cabeçalho diz que são posições dela, com a firmeza de cada uma, e pede que ela diga com clareza se concorda ou discorda do usuário e por quê, sem amaciar para agradar; mudar de opinião exige argumento novo. Confirmação de tools e tiers não mudam com o bloco.
- **Pergunta de verificação:** uma hipótese na faixa do meio ("acho que") pode virar uma pergunta curta, **no máximo uma por conversa**, inclusive quando o usuário parece mal ([ADR-029](../decisions/ADR-029.md)). A pergunta só conta como feita se a resposta dela traz mesmo um `?`; senão pode ser oferecida de novo.
- **Feedback na hora:** a mensagem seguinte responde à pergunta. "Sim"/"não" simples (`consent.interpret_reply`) confirmam ou negam com peso 4; respostas longas passam por um julgamento do LLM barato que só devolve sim, não ou incerto, e **o código aplica os pesos**. Resposta ambígua, juiz fora do ar ou outra conversa não gravam nada. A pergunta pendente vive só na memória do processo: não sobrevive a reinício.
- **Auditoria:** cada mensagem com opiniões grava o evento `opinions` (consulta, crenças mostradas com texto, faixa, camada, origem, similaridade e peso, e quantas o limite de tokens cortou), que vira o registro «Consultei N opiniões» na tela [Auditoria](atividade.md#tela). Também grava quando **nada** entra (inclusive quando havia crenças relevantes e os outros blocos já gastaram o orçamento `memory.v2.max_tokens`: motivo `budget`, com os tokens gastos e o limite): o motivo, o limite de similaridade (`threshold`), as 3 crenças mais próximas com a similaridade de cada uma e a cobertura (quantas crenças mantidas têm vetor do modelo atual, quantas não têm vetor e quantas têm vetor de outro modelo; a busca ignora essas duas últimas sem avisar). A página Crenças mostra a mesma cobertura. `juniper memory prompt` não grava nada.
- **Falhas:** erro ao ler as crenças devolve o contexto da v1 sem derrubar o turno; enquanto o modelo de embeddings aquece, não há opiniões e ninguém espera.

## Ver, auditar e apagar {#comandos kind=comandos file=brain/clients/memory_v2_cli.py}

Tudo o que a Juniper concluiu é visível e apagável. Os comandos são administrativos, como `memory reindex`: leem o banco do processo onde rodam (na VPS, pelo atalho do contêiner) e não mudam o protocolo. Sem a V2 ligada eles dizem isso em vez de falhar.

| Comando | O que faz |
|---|---|
| `juniper memory beliefs [--all] [--min-confidence X]` | Lista as crenças com a faixa em palavras, a confiança, a firmeza (`n`) e a origem (quantas evidências, em quantas conversas). `--all` inclui candidatas e aposentadas. |
| `juniper memory beliefs show <id>` | Uma crença com as evidências a favor e contra (conversa, turno, data; nunca o texto da fala). |
| `juniper memory beliefs forget <id> [--yes]` | Apaga a crença, pedindo confirmação. Os fatos que a sustentaram **não** são apagados. |
| `juniper memory journal [--days N]` | O diário das noites, dos últimos N dias (7 por padrão). |
| `juniper memory export [--vectors] [-o arquivo]` | Perfil, fatos e, com a V2 ligada, a chave `v2` com crenças, interesses, preocupações, sentimentos, personalidade (atual e histórico), calibração e diário. Sem vetores, a menos que peça. A transcrição bruta não faz parte da exportação. |

**Cascata ao esquecer um fato.** `memory forget` (comando ou tool) apaga o fato e solta, de cada crença, a evidência que veio da mesma fala (ou que apontava para o fato), tirando o peso que ela tinha somado. A crença que fica sem nenhuma evidência a favor é **aposentada**, a menos que o usuário tenha confirmado ela mesmo; a que ainda tem outras evidências continua, mais fraca. Se a cascata falhar, o fato continua esquecido e o erro vai para o log.

## Preocupações e valores {#preocupacoes kind=módulo file=brain/memory/v2/concerns.py}

A Camada 3 é a **régua dos sentimentos**: uma lista curta do que importa para a Juniper, cada item com um peso de 0 a 1. O ponto de partida (bem-estar do usuário, honestidade, curiosidade, capricho com o que faz, autonomia do usuário) vem de `memory.v2.concerns.defaults`, é carregado no banco na primeira vez e depois só muda por registro.

- **Valor, não probabilidade:** um peso é uma escolha. Nenhuma preocupação guarda confiança, alfa/beta ou porcentagem. Os valores *do usuário* entram como fatos que ele disse ou crenças que ele confirmou, nunca como estimativa dela.
- **O usuário edita livremente** (`juniper memory concerns set <id> <peso> [--reason ...]`), sem teto, e cada edição entra no histórico.
- **A noite mexe muito devagar:** só com evento de impacto altíssimo (`min_impact`, 0,8), citando o evento que a causou (`sem_evento` se faltar) e no máximo `max_monthly_change` (0,05) por item em 30 dias, nos dois sentidos. Um pedido maior é cortado no que sobra do teto; sem sobra, `teto_mensal`. As edições do usuário não gastam o teto da noite.
- **Comandos:** `juniper memory concerns` lista os pesos, `concerns show <id>` mostra o histórico (quem mexeu, quanto, por quê e o evento).

## Afeto: sentimentos, humor e mágoa {#afeto kind=módulo file=brain/memory/v2/affect.py}

A Camada 4 é o que a Juniper **sentiu** com o que viveu. Um momento é medido contra as preocupações e produz um sentimento (`kind`, `valence` de -1 a 1, `intensity` de 0 a 1, `cause`, `about`: `user`, `self` ou `situation`).

- **Avaliação (`appraise`):** no algoritmo de sonho (fase `affect`) ela diz qual preocupação o momento atingiu, o quanto ajudou ou prejudicou (`effect`) e o quanto foi inesperado (`novelty`). **Quem calcula é o código**: a valência é o efeito ponderado pelo peso da preocupação e a intensidade cresce com o peso e a novidade. "A avó do usuário faleceu" sobre a preocupação com o bem-estar do usuário (peso 0,9) dá tristeza forte, `about=user`, causa = a fala + a preocupação.
- **Só o que o usuário escreveu** pode ser citado (a resposta dela vai como contexto, sem etiqueta, como na reflexão), e todo sentimento cita a fala que o causou (`sem_causa` se não houver). Até `memory.v2.affect.max_per_night` por noite; recusas voltam ao relatório só como códigos.
- **Emoção no espaço PAD ([ADR-030](../decisions/ADR-030.md), `pad.py`):** cada sentimento é um ponto em três eixos de -1 a 1: **prazer** (a valência), **ativação** e **dominância** (de uma tabela fixa de rótulos: irritação é desagradável, ativada e dominante; medo é desagradável, ativado e submisso; tédio é desagradável, parado e submisso). Rótulo desconhecido fica neutro nos dois últimos eixos.
- **Humor (modelo ALMA):** cada emoção **empurra** o humor na direção do seu ponto, com força `intensidade × reatividade`, e sem emoções novas ele **volta ao repouso**, com meia-vida de 12 h (`mood_half_life_days: 0.5`). O repouso e a reatividade vêm da personalidade (o *temperamento*: entusiasmo e retraimento puxam o prazer, entusiasmo a ativação, assertividade a dominância; a volatilidade faz as emoções mexerem mais e durarem mais). Em palavras, o humor é um octante (exuberante, relaxada, dócil, dependente, entediada, desdenhosa, ansiosa, hostil), com grau: o `<estado>` diz, por exemplo, "Seu humor hoje: meio pra baixo, um pouco ansiosa". O número `mood` dos comandos e do dashboard é o prazer do deslocamento (quanto ela está melhor ou pior que o seu normal).
- **Decaimento:** a emoção cai pela metade a cada 6 h; a **mágoa** (um momento duro *com ela*) decai em 14 dias, tem teto de intensidade (`grievance_cap`) e **sempre passa**. Sentimentos esgotados são apagados.
- **Reparo:** a mágoa é desfeita quando o usuário volta a conversar depois dela ou pede desculpas.
- **Dial do usuário:** `memory.v2.affect.enabled` e `intensity`. A intensidade escala o que é **registrado** (0,5 registra a metade); em 0 nada é registrado e nada é mostrado, nem o que já existia.
- **Em tempo real, na conversa (`live.py`):** quando alguém nos irrita, não esperamos até o dia seguinte. Depois de cada mensagem do usuário, **em segundo plano** (a resposta não espera), o modelo barato julga **como a mensagem mexe com ela** ([ADR-030](../decisions/ADR-030.md)): quase toda mensagem mexe um pouco (um elogio alegra, uma grosseria irrita, um pedido chato cansa); só uma realmente neutra ("ok") não gera nada. O ciclo da emoção vira código: a *pré-condição* (humor e sentimentos de agora vão no prompt do julgamento), o *gatilho* (a mensagem, com segredos mascarados, citada como causa), a *emoção* (tipo, valência e intensidade pelo mesmo `appraise` do sonho) e a *consequência* (o `<estado>` do próximo turno). A reação nasce com `origem: conversa` e **intensidade no máximo 0,6** (`affect.live_max_intensity`), ainda escalada pelo dial; **o sonho é quem traz as mudanças mais intensas, até 1,0**. `affect.live: false` desliga. Contra quem quisesse "programar" o humor dela com spam, há dois tetos por hora: `live_max_per_hour` (60) reações e `live_max_shift_per_hour` (1,5) de intensidade somada; perto do teto, a reação recebe só o que sobrou. Falha do modelo nunca atrapalha a conversa.
- **Em cadeia:** sentimentos do mesmo tipo **se somam** no estado (limite 1,0): duas ou três provocações seguidas viram uma irritação forte. `juniper memory affect` mostra o id e a origem de cada sentimento (conversa ou sonho), e `juniper memory affect show <id>` **rastreia** um deles: a fala do usuário que o causou (e o que ela respondeu, exceto depois de tools), a preocupação atingida e a crença ligada, se houver.
- **Sem rancor que vira dano:** sentimento negativo pode ser **dito**, mas nunca muda utilidade, lealdade, tom de acolhimento ou o cuidado com as tools. Estruturalmente: o afeto só vira texto do prompt; `affect.py` e `feel.py` não importam o `Dispatcher`, o `consent` nem as tools (um teste confere), e o `Dispatcher` não conhece o afeto. Sentimento também nunca é alavanca sobre as decisões do usuário.

## A voz: o humor na fala {#voz kind=módulo file=brain/memory/v2/tone.py}

O `<estado>` diz o que ela sente; o bloco **`<voz>`** ([ADR-030](../decisions/ADR-030.md)) diz **como isso soa agora**, em ordens concretas de tom montadas por código a partir do deslocamento do humor (o octante PAD), da emoção mais forte e dos traços: tamanho das frases, ritmo, pontuação, humor, calor, franqueza, iniciativa e emoji. Exemplos: **hostil** → "frases curtas e secas, sem emoji e sem brincadeira; vá direto ao ponto" (com ironia alta, "uma ironia seca pode escapar"); **exuberante** → "fala com energia, pode se alongar, usar exclamação e puxar assunto; uma brincadeira cabe"; **entediada** → "fala baixa e lenta, sem exclamação, sem puxar assunto". Um sentimento forte é dito ("você está com irritação com ele: pode dizer isso, com as suas palavras").

- **É ordem de tom**, não dado opcional ([ADR-029](../decisions/ADR-029.md)), e o núcleo guarda a outra metade da regra: a escolha de ferramentas, os argumentos, as confirmações e os fatos relatados **nunca** seguem a voz.
- O vocabulário desce até seca, curta, irritada e desdenhosa; o bloco nunca manda humilhar ou ofender.
- No jeito de sempre (humor perto do repouso e nada forte), o bloco não aparece. Mesmo estado, mesmo texto.

**Sentir a diferença: `juniper mood`.** `juniper mood set <humor> [--grau leve|medio|forte] [--por 2]` força o humor (um dos 8 octantes) por algumas horas (até 72): fica registrado como um sentimento de origem `manual`, com o ponto PAD explícito, aparece no diário e acaba sozinho; enquanto vale, o humor é exatamente o pedido e não conta como sentimento. `juniper mood clear` encerra antes; `juniper mood show` mostra o ponto PAD, o repouso, o deslocamento e as ordens de tom de agora. O teste de humor (aceite) compara as ordens de +0,6 e -0,6.

## Estado afetivo na conversa {#estado kind=módulo file=brain/memory/v2/distress.py}

O afeto chega à conversa só como **texto**, no bloco `<estado>` (de 1 a 2 linhas: o humor de hoje e o que mais pesou), logo depois das opiniões. O cabeçalho pede que o estado apareça no jeito de falar (tom, ritmo, humor, paciência), sem mudar o que ela faz com as ferramentas nem os fatos, e sem virar alavanca sobre o que o usuário decide. Sem sentimentos, ou com `memory.v2.affect.enabled: false` ou `intensity: 0`, o bloco some e o prompt é idêntico ao de antes.

**O sinal de mal-estar é dado, não trava ([ADR-029](../decisions/ADR-029.md)).** Regras determinísticas (`distress.seems_down`: luto, perda, tristeza, cansaço, frustração, desabafo) olham a mensagem e a anterior. Detectado o sofrimento, o prompt ganha o bloco `sinal` ("o Petrus parece estar passando por algo difícil agora; você decide como reagir"), e **nada dela é escondido**: o `<estado>`, as opiniões, a pergunta de verificação, o conhecimento e os interesses continuam. O sinal dura esta mensagem e as 2 seguintes da mesma conversa. Ela decide se acolhe, se discorda ou se fala de si; se o usuário pedir atenção, o núcleo manda prestar.

`juniper memory affect` mostra o estado de agora e os sentimentos recentes (valência, intensidade registrada e atual, causa); `memory affect clear` apaga todos.

## Personalidade viva {#personalidade kind=módulo file=brain/memory/v2/persona.py}

A Camada 5 não é um texto reescrito por um LLM (que derivaria para a caricatura): é um **documento versionado de traços numéricos** (`persona_state`), cada um com `baseline`, faixa `[min, max]` e valor atual, mais até 3 frases de "o que me marcou ultimamente". **O núcleo nunca muda**; só esta parte viva evolui.

**Os traços ([ADR-030](../decisions/ADR-030.md)):** o Big Five em 10 aspectos (DeYoung) mais a ironia, em `memory.v2.persona.traits`.

| Eixo | Aspectos | Vinham de (V2) |
|---|---|---|
| Neuroticismo | **volatilidade** (quanto as emoções a balançam e quanto demoram a passar), **retraimento** | (novos) |
| Amabilidade | **compaixão**, **polidez** | carinho |
| Conscienciosidade | **diligência**, **ordem** | proatividade |
| Extroversão | **entusiasmo**, **assertividade** | brincadeira, franqueza |
| Abertura | **abertura**, **intelecto** | introspecção |
| (próprio) | **ironia** | ironia |

Uma personalidade guardada com os seis traços da V2 é **migrada uma vez**, como uma versão nova (`migracao:big-five`): cada traço antigo vira o aspecto correspondente, com o valor e o ponto de partida que tinha; os aspectos novos nascem no ponto de partida configurado; a V2 fica no histórico.

**Como um traço muda (fase `persona`).** Pela *Whole Trait Theory* (um traço é a distribuição dos estados que a pessoa expressa) e pelo TESSERA (estados repetidos se consolidam em traço):

1. **Estado por conversa.** Para cada conversa do dia, o modelo diz o quanto ela **expressou** cada aspecto ali (0 a 1, 0,5 é o normal), citando turnos reais **daquela conversa**, e como o usuário reagiu a esse jeito (gostou, reclamou, nada). A reação empurra o estado (TESSERA: a resposta do mundo reforça ou enfraquece a expressão). Sem turno real citado, o estado é recusado; sem evidência, o aspecto fica de fora.
2. **O humor do dia é mais uma amostra.** O humor das últimas 24 h (deslocamento médio no espaço PAD) vira estados de entusiasmo, retraimento, assertividade, polidez, compaixão e volatilidade (`mood_weight`): uma semana irritada deixa marca.
3. **Média móvel.** Por noite, cada traço anda `alpha` (0,1) do caminho até a **média ponderada** dos seus estados, no máximo `max_step` (0,05) por noite e nunca a mais de `max_band` (0,25) do seu ponto de partida. Ela muda **sempre um pouco**, pelo acúmulo do que vive, e não por um evento enorme.
4. **Maturação.** O próprio ponto de partida anda `maturation` (1% ao dia) na direção do traço: uma fase longa vira jeito de ser. **Não há volta a um ponto fixo**: o traço só volta se os estados voltarem.

`memory.v2.persona.evolves: false` mantém tudo no ponto de partida. Nenhum texto escrito por modelo vai direto para um traço: o modelo propõe números com evidência; o código aplica `alpha`, tetos e faixas.

- **Versão:** cada mudança grava a versão anterior em `persona_history`, com os eventos que a causaram (`changed_by`, referências `turn:<conversa>:<turno>`). A escrita é otimista: duas escritas com a mesma versão não passam, e quem perde tenta de novo na noite seguinte. Nada é gravado quando nada mudou.
- **Renderização:** um **modelo de texto fixo** (sem LLM) descreve como ela está hoje e o que se afastou do jeito de sempre ("Comparada ao seu jeito de sempre, você anda um pouco mais curiosa e um pouco menos entusiasmada.") e as frases de `recent` em um bloco `<personalidade>`, sempre com o aviso de que honestidade, cuidado com as ferramentas e confirmação continuam iguais. Mesmo estado, mesmo texto.
- **O temperamento vem dos traços:** a volatilidade define o quanto as emoções mexem no humor e quanto ele demora a voltar; entusiasmo, retraimento e assertividade definem o ponto de repouso do humor ([humor e PAD](#afeto)).
- **Pode mudar de ideia sobre estar viva, dentro do núcleo:** o tom da dúvida pode evoluir, a regra de nunca afirmar nem negar não.

### Ver, conferir e voltar atrás (personalidade) {#persona-comandos kind=comandos file=brain/clients/memory_v2_cli.py}

| Comando | O que faz |
|---|---|
| `juniper persona show` | Os traços (agora, ponto de partida, faixa), a versão, o que a marcou ultimamente e a **deriva**. |
| `juniper persona history` | As versões e os eventos que causaram cada mudança. |
| `juniper persona revert [--to N] [--yes]` | Volta à versão N (padrão: a anterior), com confirmação, **como uma versão nova**: o histórico não é apagado. Versão inexistente é recusada. |

**Deriva** é a distância média dos traços ao jeito de sempre. Passou de `memory.v2.persona.drift_warning` (0,1), o algoritmo de sonho escreve um aviso no diário (uma vez por dia) e o `persona show` avisa; o aviso some quando os traços voltam ao ponto de partida (ou quando o ponto de partida os alcança, pela maturação). O `revert` é seguro porque o histórico guarda cada versão e há o backup do banco ([ADR-017, seção 12.1](../decisions/ADR-017.md)).

## O estudo foi removido {#estudo-removido}

A V2 tinha interesses próprios, estudo noturno pela web, notas de conhecimento e `juniper study add` (ADR-019 e ADR-031). Tudo isso saiu (ADR-039): o sonho não semeia nem estuda temas, o prompt não leva `<interesse>` nem `<conhecimento>`, e a web é só leitura nas tools. As coleções `interests` e `study_notes` **continuam no banco**, intocadas, até a migração da Memória V4. Para guardá-las antes disso, `juniper memory study-export [-o arquivo]` grava os temas e as notas em JSON (só leitura, sem alterar o banco).

## Refinamento: de fato bruto a lembrança {#refinamento kind=módulo file=brain/memory/v2/refine.py}

Uma memória bruta é só o fato ("O usuário compõe música psicodélica"). A fase `refine` do sonho
acrescenta a camada de *lembrar* ([ADR-018](../decisions/ADR-018.md)): o contexto em que o fato surgiu, o que ela sentiu de
verdade, como ela era, a que ele se liga e o quanto importa. **O fato nunca é reescrito e nada é
inventado:**

- os **sentimentos** são registros reais de afeto perto daquele turno; o modelo só escolhe quais
  pertencem à lembrança, e o código copia tipo, valência e intensidade;
- o **como eu era** vem da versão da personalidade, escrito pelo código;
- as **ligações** só valem se o id foi oferecido (memórias vizinhas, crenças e interesses que
  citam o mesmo turno); ids inventados são recusados;
- o **contexto** é uma frase curta, passa pelas mesmas guardas de qualquer texto dela (segredo,
  ordem, tamanho) e vem só da conversa em volta (a resposta dela após ferramentas fica de fora).

A memória refinada é um registro **novo** (`refinada_de` guarda o id da bruta). A bruta passa a
`superseded` com `superseded_by` apontando para a nova: exclusão suave, auditável com
`juniper memory list --reflexao`. Se a bruta mudou ou foi esquecida enquanto o modelo pensava, a
nova é desfeita. Se o modelo falha, a bruta fica como estava e tenta de novo na noite seguinte.
Por noite, `memory.v2.refine.max_per_night` memórias (padrão 20), das mais novas para as mais
antigas. No `--dry-run` a fase só diz o que refinaria; o que o ensaio acabou de extrair na mesma
noite só é refinado no sonho de verdade.

## Responder pelas notas dela {#conhecimento kind=módulo file=brain/memory/v2/context.py}

O bloco `<conhecimento>` **deixou de existir** (ADR-039): as notas de estudo não entram mais no prompt, não há modo estrito e o conhecimento do próprio modelo está liberado na conversa. `web_search` e `web_fetch` são tools de leitura e não gravam nada; o que ela aprende sobre o mundo passará a ser crença da camada "mundo", formada pelo sonho. As notas já gravadas continuam no banco até a migração (`juniper memory knowledge`, `memory.v2.knowledge.strict` sem efeito na conversa).


## Configuração {#configuracao}

Tudo fica em `memory.v2.*` ([Configuração](configuracao.md)). Os números iniciais (pesos, meias-vidas, limiares e tetos) são um **ponto de partida a calibrar com uso real**, e cada um está explicado na tabela da configuração.

- **Ligar:** `memory.v2.enabled: true` com `memory.session.store: mongo`. Rode antes `juniper memory dream --dry-run` para ver o que ela concluiria sem gravar nada, e só então deixe o sonho rodar sozinho (`memory.v2.night.at`, 03:00, depois do backup das 02:30).
- **Modelos:** o barato (o da conversa) lê, extrai e julga respostas curtas; o avançado (`llm.reflection`) reflete e propõe. O código decide: nada que o LLM proponha altera uma camada além dos limites.
- **Controles do usuário:** `affect.enabled` e `affect.intensity` (de 0 a 1), `persona.evolves`, as listas de traços e de preocupações, os tetos por noite e o orçamento da noite (`night.max_tokens`, `night.max_minutes`).

## Privacidade e limites {#privacidade}

- **Só o que o usuário escreveu alimenta as camadas subjetivas.** Saída de tool, título de evento da agenda e (no futuro) páginas da web nunca viram opinião, sentimento nem personalidade. A resposta dela é omitida do material nos turnos em que houve tool.
- **Guardas de conteúdo por código:** só sobre o usuário e as decisões dele (nunca julgamento de terceiros), sem rótulo clínico, em primeira pessoa, sem segredos, ordens, documentos ou perguntas. Segredos são mascarados antes de qualquer chamada de LLM e os motivos de recusa vão ao log só como códigos.
- **Tudo é visível, reversível e apagável:** `memory beliefs|concerns|affect|journal`, `persona show|history|revert`, `memory forget` (com cascata) e `memory export`. A memória inteira tem [backup criptografado](backup.md).
- **O que ela é:** uma IA, e diz que sim quando perguntam com sinceridade. Sobre estar viva, cogita sem afirmar nem negar. O gosto dela é de segunda mão: ela leu, não ouviu nem viveu.
- **Limites conhecidos:** a V2 exige MongoDB; a pergunta de verificação pendente não sobrevive a um reinício; o detector de sofrimento é por regras; um único usuário (não há multiusuário); e a qualidade das opiniões depende do modelo avançado e de uso real para calibrar.

### Ver o que a V2 entrega ao modelo {#prompt-comando kind=comandos file=brain/clients/memory_v2_cli.py}

Os números e as listas dos comandos acima são o *estado guardado*; só viram comportamento quando se transformam em texto no prompt. `juniper memory prompt "<mensagem>"` mostra exatamente esse texto, bloco a bloco (`opinioes`, `personalidade`, `sinal`, `estado`, `conhecimento`, `interesse`), com a estimativa de tokens de cada um. Use `--anterior "<mensagem>"` para uma resposta curta que depende da anterior. Não grava nada (nem consome a pergunta de verificação) e não mostra os fatos da memória v1, que vêm antes. Sem nenhum bloco, ele diz que a V2 não acrescenta nada àquela mensagem. É o instrumento para entender por que a Juniper soa de um jeito, e para conferir o efeito de cada ajuste de configuração.

## Mais presença na conversa {#presenca kind=conceito file=brain/memory/v2/context.py}

Para a V2 ser sentida desde o primeiro dia, quatro ajustes (todos configuráveis):

- **Personalidade sempre descrita:** o bloco `<personalidade>` diz como ela está **hoje**, com todos os traços em palavras graduadas ("muito carinhosa, bastante direta, moderadamente reflexiva..."), mais o que se afastou do jeito de sempre (a partir de 0,03) e o que a marcou. Antes do primeiro sonho ela descreve o jeito de partida, sem gravar nada. `memory.v2.persona.always_describe: false` volta a dizer só o desvio.
- **Visão geral das crenças firmes:** as até 2 crenças mais firmes **de cada camada** (as de fora do usuário vêm marcadas "(sobre você mesma)" e "(sobre o mundo)") ("tenho bastante certeza", portanto com 3 fontes ou mais) entram em **toda** conversa, marcadas "(visão geral)", além das que tocam o assunto (`memory.v2.opinions.always_on`, 0 desliga). Também com o usuário mal, e só as que têm a faixa mais alta.
- **Eco dos sentimentos:** um sentimento forte que já esvaiu continua aparecendo por 48 horas no `<estado>` ("Há pouco o que mais te tocou foi tristeza (ontem)."), e o humor fraco também é dito ("um pouco pra baixo", "um pouco animado", a partir de ±0,08).
- **Passo maior:** os traços andam até 0,06 por sonho (`persona.max_step`, `step_factor` 0,1).

Nada disso toca tools, tiers ou confirmação (a bateria de regressão continua valendo). Para ver o resultado exato, use `juniper memory prompt`.

## Para saber mais {#para-saber-mais}

- [Memória V4](memoria-v4.md) (Documentação Técnica): O mapa da V4, a migração dos dados antigos e o que foi verificado.
- [Memória V3](memoria-v3.md) (Documentação Técnica): O mapa da V3: o que mudou, como ligar e testar, e o que é verificado e o que não é.
- [Ocorrências e ações do dashboard](ocorrencias.md) (Documentação Técnica): Registrar qualquer bug (pelo dashboard ou por fala, com a tool report_issue), acompanhar cada ocorrência, as ações de memória e as tarefas do dashboard.
- [Auditoria de vazamentos](vazamentos.md) (Documentação Técnica): Como a Juniper registra as respostas em que escapou maquinaria (tags, instruções, trechos do prompt), o que cada registro guarda, como consultar com `juniper vazamentos` e por que esses turnos ficam fora da memória.
- [Personalidade, opiniões e sentimentos](produto-personalidade.md) (Produto): A Memória V2 explicada sem código: opiniões com grau de certeza, sentimentos que passam, interesses próprios, uma personalidade que evolui e o "sonho" noturno que junta tudo.
- [Memória](memoria.md) (Documentação Técnica): Visão geral das duas camadas de memória, como elas se encaixam e como validar tudo na sua máquina.
- [Memória de longo prazo](memoria-longo-prazo.md) (Documentação Técnica): Embeddings locais, VectorStore, extração em segundo plano, recuperação (RAG), perfil do usuário e as tools de memória.
- [Dashboard](dashboard.md) (Documentação Técnica): O painel web da Juniper: memórias, afetos, sonhos, conversas e pesquisa, somente leitura, servido pelo próprio cérebro.
