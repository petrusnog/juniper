---
title: Despertador
group: Documentação Técnica
section: Clientes
order: 25
description: Como a Juniper acorda você: configurar o alarme por conversa, o que o cérebro prepara na véspera, o que o app faz no disparo, o bloco da manhã com tópicos e como acrescentar um tópico novo.
status: proposto
tags: despertador alarme acordar good morning bom dia alarm_set alarm_list alarm_cancel pacote música frases bloco da manhã tópicos briefing clima open-meteo notícias app android alarm.schedule alarm.pack alarm.briefing
---

> **Nota:** esta página detalha o [ADR-040](../decisions/ADR-040.md). O cérebro (`brain/alarm/`, `brain/memory/alarms.py`, `brain/tools/alarms.py`) está coberto por testes; o **lado do aparelho** (`mobile/src/alarm/`, `mobile/android/.../alarm/`) tem a lógica testada em Jest, mas o **Kotlin nunca foi compilado nem rodou num aparelho**: veja o [roteiro de aceite](#aceite).

## Como funciona {#como-funciona}

O cérebro guarda a recorrência e prepara o que o alarme traz; **o relógio do aparelho é quem dispara**. Assim ele toca com o celular sem rede, em Doze e com o app fechado.

1. **Configurar.** Por conversa, em qualquer canal: «me acorda às 7 de segunda a sexta». A Juniper usa `alarm_set` (cria ou muda), `alarm_list` e `alarm_cancel`, na hora e sem confirmar ([ADR-038](../decisions/ADR-038.md)). Os alarmes ficam na coleção `alarms` do MongoDB (precisa dele), por dono, até 20.
2. **Avisar o aparelho.** A cada mudança o cérebro manda o agendamento inteiro (`alarm.schedule`) aos aparelhos abertos do dono que anunciam a capacidade `alarm`; o app também o pede ao conectar (`alarm.sync`). O app guarda a cópia e mantém **um** alarme do sistema, o mais próximo (`setAlarmClock`); ele é refeito depois de um reinício, de uma atualização do app e de uma troca de hora ou fuso.
3. **Preparar o pacote.** Até 14 horas antes (`alarm.prepare_lead_hours`) o cérebro faz o pacote da próxima ocorrência: **a música** (o modelo escolhe candidatas pelo humor, pela personalidade, pelas crenças e pelo gosto musical; vale a primeira que a busca do YouTube acha) e **as frases** de despertar, curtas, com o nome do usuário e em crescendo, no tom do humor do momento. O pacote vai ao aparelho (`alarm.pack`) e fica só em memória no cérebro. Se o modelo cai, o cérebro tenta de novo a cada ciclo e, na última hora, manda as frases fixas.
4. **Disparar** (só no aparelho). O serviço toca **o toque de alarme do sistema e vibra na hora** (nunca espera rede nem música) e fala as frases do pacote, uma a cada 9 segundos, com a voz do aparelho. A notificação abre o app por cima do bloqueio de tela, com o horário em tamanho grande e um botão redondo só com ícone. O app tenta tocar a música (o mesmo caminho do [autoplay](musica.md), depois da **mesma política de URL** do `open_url` e só para links do YouTube); se ela realmente toca, o toque é silenciado e a tela volta para a frente. Sem pacote, vale o último ou as frases fixas do app. Sem soneca.
5. **Desligar e o bloco da manhã.** O botão para tudo e manda `alarm.dismissed`. O cérebro desliga um alarme de uma vez só e responde com **um** `alarm.briefing`; o app fala cada tópico com a voz do aparelho e o mostra na tela. Se o cérebro não responde em 45 segundos, ela só diz «Bom dia!» (e, se o bloco chegar depois, para e o diz de verdade, sem repetir o cumprimento). Fechar o bloco devolve a tela ao normal: deixa de aparecer por cima do bloqueio, de ficar acesa, e, com o aparelho bloqueado, pede o desbloqueio antes de mostrar o resto do app.

## O bloco da manhã {#bloco}

É uma lista **ordenada** de tópicos (`alarm.briefing_topics`, [Configuração](configuracao.md#despertador)). Hoje: `greeting` (cumprimento com o nome, o dia e a hora), `day` (a agenda do Google de hoje), `weather` (a tool `weather`, [Open-Meteo](#clima), no lugar onde o celular está) e `news` (a `web_search` com `alarm.news_query`; o texto da web entra como dado, nunca como ordem). Cada tópico só junta **fatos**; uma chamada do modelo os diz no humor dela. Sem modelo, os próprios fatos são o texto. Um tópico que falha ou passa de `alarm.topic_timeout_seconds` vira uma frase honesta («Não consegui a previsão do tempo agora.») e o bloco segue.

**Para acrescentar um tópico:** em `brain/alarm/briefing.py`, escreva uma classe com `id`, `title` e `async build(ctx) -> str` (os fatos), ponha uma instância em `TOPICS` e o `id` em `alarm.briefing_topics`. Nada mais muda: o protocolo e o app tratam qualquer tópico igual.

## Clima {#clima}

A tool `weather` (READ) responde **sempre** que se pede clima ou previsão, pela Open-Meteo (sem chave): `geocoding-api.open-meteo.com` e `api.open-meteo.com` precisam estar liberados na saída de rede da produção. Sem cidade no pedido, usa a posição do aparelho, que vem em `alarm.sync` (permissão de localização aproximada, pedida uma vez), arredondada e guardada **só na memória do processo**: nunca em log, banco ou memória de longo prazo, e o cliente do clima não passa pelo registro de HTTP para a URL não levar as coordenadas ao log. Depois de reiniciar o cérebro, a posição só volta no próximo `alarm.sync`.

## Roteiro de aceite no aparelho {#aceite}

Nada disto foi executado (não há Android SDK no ambiente de desenvolvimento do cérebro); é o que falta antes de aceitar o [ADR-040](../decisions/ADR-040.md):

1. Compilar o app (`./gradlew assembleDebug`) e instalar; conceder «Exibir sobre outros apps» e a localização aproximada.
2. «Me acorda daqui a 2 minutos» → o app recebe o agendamento; **tela apagada e app fechado**, o alarme dispara na hora, acende a tela por cima do bloqueio e toca o toque, vibra e fala as frases.
3. Com pacote: a música abre e toca sozinha, o toque some e a tela de alarme volta para a frente do YouTube Music (**foco de áudio entre a música e a fala; autoplay com a tela de alarme na frente**). Sem internet no disparo: toca o toque e as frases do último pacote ou as fixas.
4. O botão desliga tudo e a Juniper cumprimenta e fala o resumo, o tempo e as notícias; alarme de uma vez só aparece desligado depois. Cortar a rede antes de desligar: ela diz «Bom dia!».
5. Reiniciar o aparelho, trocar o fuso e atualizar o app: o alarme continua marcado.
6. Fabricantes que matam apps em segundo plano (Xiaomi, Samsung, Huawei): conferir se o alarme ainda dispara com o app «dormindo»; Android 14+: a permissão de **intent de tela cheia**.

## Segurança {#seguranca}

- As tools `alarm_set` e `alarm_cancel` **recusam** numa conversa em que ela leu a web (`blocked_when_web_read`): um texto de fora não pode mexer no seu despertador. Peça numa conversa nova.
- `alarm.dismissed` exige a capacidade `alarm`, só gera o bloco para um alarme **do dono** e responde uma vez por alarme a cada 60 segundos (cada bloco custa uma chamada ao modelo).
- Manchetes e agenda entram no texto do modelo como dado; as manchetes perdem `<` e `>` antes, para nada fechar o marcador de conteúdo da web.
- A tela de alarme só aparece por cima do bloqueio enquanto há alarme tocando ou o bloco aberto; a marca de «tocando» expira em 30 minutos.

## Limites {#limites}

- Se o app morrer entre desligar o alarme e avisar o cérebro (sem rede), o aviso se perde e um alarme de uma vez só volta a aparecer ligado no próximo agendamento.
- Os pacotes ficam em memória: depois de reiniciar o cérebro, o ciclo seguinte (até 5 minutos) os refaz.
- O alarme só existe no app Android; os outros clientes só configuram por conversa.
- A hora é interpretada no fuso do agente (`agent.timezone`); um dono, um fuso.
- A antecedência do pacote, o número e o espaçamento das frases e o volume do toque são pontos de partida **[a calibrar]** com uso real.

## Para saber mais {#para-saber-mais}

- [App mobile](mobile.md) (Documentação Técnica): O app Android da Juniper (React Native): conexão, chat de texto, chat de voz contínuo, executor open_url com autoplay de música e o roteiro de aceite no aparelho.
- [API WebSocket](protocolo.md#despertador) (Referência): as mensagens `alarm.*`, campo a campo.
- [Música](musica.md) (Documentação Técnica): Achar e tocar músicas pelo YouTube Music do celular, criar playlists e aprender o gosto musical, pela YouTube Data API oficial.
- [Configuração](configuracao.md#despertador) (Referência): as opções `alarm.*` e `weather.*`.
- [Tools](tools.md) (Documentação Técnica): O registro de tools, os tiers e a confirmação; `alarm_*` e `weather` estão na tabela.
