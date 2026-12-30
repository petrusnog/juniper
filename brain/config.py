"""Configuração centralizada da Juniper.

Ponto único de acesso a preferências, credenciais e paths.

Precedência (maior vence):
    1. Variáveis de ambiente (prefixo JUNIPER_)
    2. config.yaml (na raiz do projeto)
    3. Defaults no código

Uso:
    from brain.config import settings
    print(settings.llm.priority)
    print(settings.paths.home)

Ver ADR-003 (docs/decisions/ADR-003-configuracao.md).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from brain.tools.url_policy import normalise_domain

# --- Submodelos -------------------------------------------------------


class LLMDeepInfraSettings(BaseModel):
    """Configuração do provider DeepInfra (API compatível com a da OpenAI)."""

    # Modelo usado nos exemplos de tool calling da própria documentação da DeepInfra.
    model: str = "deepseek-ai/DeepSeek-V4-Flash-0731"
    timeout: int = Field(default=30, ge=1, le=600)
    # Reasoning models (e.g. GLM-5.x) think by default: slower and billed as output.
    # "none" turns thinking off. None = send nothing (the model's own default).
    reasoning_effort: Literal["none", "low", "medium", "high"] | None = None


class LLMGroqSettings(BaseModel):
    """Configuração do provider Groq."""

    model: str = "openai/gpt-oss-20b"
    timeout: int = Field(default=30, ge=1, le=600)
    # gpt-oss only: "low" cuts the (billed) reasoning tokens. None = provider default.
    reasoning_effort: Literal["low", "medium", "high"] | None = None


class LLMOllamaSettings(BaseModel):
    """Configuração do provider Ollama."""

    url: str = "http://localhost:11434"
    model: str = "llama3.1"
    timeout: int = Field(default=120, ge=1, le=3600)

    @field_validator("url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")


class LLMReflectionSettings(BaseModel):
    """O modelo da reflexão e do estudo do algoritmo de sonho (ADR-017, seção 11).

    Vazio = o mesmo do chat. A reflexão roda uma vez por dia, então um modelo mais capaz custa
    pouco no total; o modelo barato continua conversando.
    """

    provider: str | None = None
    model: str | None = None

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, v: str | None) -> str | None:
        if v is not None and v not in {"deepinfra", "groq", "ollama"}:
            raise ValueError(
                f"llm.reflection.provider desconhecido: {v!r} (use deepinfra, groq ou ollama)"
            )
        return v


class LLMSettings(BaseModel):
    """Configuração agregada dos providers de LLM."""

    reflection: LLMReflectionSettings = Field(default_factory=LLMReflectionSettings)
    priority: list[str] = Field(default_factory=lambda: ["deepinfra", "groq", "ollama"])
    deepinfra: LLMDeepInfraSettings = Field(default_factory=LLMDeepInfraSettings)
    groq: LLMGroqSettings = Field(default_factory=LLMGroqSettings)
    ollama: LLMOllamaSettings = Field(default_factory=LLMOllamaSettings)

    @field_validator("priority")
    @classmethod
    def _validate_priority(cls, v: list[str]) -> list[str]:
        allowed = {"deepinfra", "groq", "ollama"}
        if not v:
            raise ValueError("llm.priority não pode ser vazio")
        unknown = set(v) - allowed
        if unknown:
            raise ValueError(
                f"llm.priority contém providers desconhecidos: {sorted(unknown)}. "
                f"Permitidos: {sorted(allowed)}"
            )
        return v


class AgentSettings(BaseModel):
    """Configuração do loop agentic."""

    max_iterations: int = Field(default=5, ge=1, le=50)
    language: str = "pt-BR"
    timezone: str = "America/Sao_Paulo"
    # Mostra no terminal quanto cada etapa de cada resposta levou (memória, LLM, ferramentas).
    # Os tempos vão para o log estruturado de qualquer jeito (evento `timing`).
    show_timing: bool = False
    # Pedir um "sim" antes de ações WRITE e DESTRUCTIVE (ADR-006, ADR-010). Desligado (ADR-038):
    # pediu, ela faz. Continuam valendo a tool FORBIDDEN, o precheck, o conteúdo lido de fora e a
    # leitura pedida por outro canal. Ligar devolve o comportamento antigo, para todas as tools.
    confirm_actions: bool = False

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"agent.timezone inválido: {v!r}") from exc
        return v


class ServerSettings(BaseModel):
    """Configuração do servidor HTTP/WS (Sprint 2+)."""

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)


class AuthSettings(BaseModel):
    """Configuração de autenticação (Sprint 2+; usuários e credenciais, ADR-027)."""

    token_file: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "token")
    # No cliente: a credencial `client_id.client_secret` salva por `juniper login` (modo 600).
    # Sem ela, vale o `token_file` (token estático, ADR-007).
    credential_file: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "credential")
    # Chave do hash dos segredos: fica fora do banco (ADR-027 §4).
    pepper_file: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "auth" / "pepper")
    # Espelho do dono, para ele entrar com o MongoDB fora (ADR-027 §5).
    owner_mirror_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "auth" / "owner.json"
    )
    # Enquanto true, o token estático do ADR-007 segue valendo como o do dono (ADR-027 §7).
    legacy_token: bool = True
    # Cadastrar usuários `tester` (eles ainda veem o mesmo cérebro: ADR-027 §9).
    allow_testers: bool = False


class DashboardSettings(BaseModel):
    """O dashboard web da Juniper (ADR-020): somente leitura, dentro do processo do servidor."""

    enabled: bool = True
    # None = o mesmo endereço do servidor (deployment.server.host).
    host: str | None = None
    port: int = Field(default=8766, ge=1, le=65535)
    # Mostra as conversas (transcrições, com segredos mascarados).
    transcripts: bool = True
    # Quanto tempo vale o login (cookie) antes de pedir o token de novo.
    session_hours: int = Field(default=12, ge=1, le=720)
    # Nomes de host aceitos além de IPs, localhost e *.ts.net (defesa contra DNS rebinding).
    allowed_hosts: list[str] = Field(default_factory=list)


class AppUpdateSettings(BaseModel):
    """De onde o cérebro serve o APK do app Android (ADR-026); só leitura."""

    # Pasta com `app-release.apk` e `latest.json`. Na VPS, o diretório do host montado no
    # container (JUNIPER_APP_DIR no compose).
    dir: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "app")


class DeploymentSettings(BaseModel):
    """Modo de deployment do brain."""

    mode: Literal["local", "server"] = "local"
    server: ServerSettings = Field(default_factory=ServerSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)


class SecuritySettings(BaseModel):
    """Política de segurança de execução de tools (ver ADR-006)."""

    shell_allowlist: list[str] = Field(
        default_factory=lambda: [
            "git",
            "ls",
            "cat",
            "grep",
            "rg",
            "fd",
            "jq",
            "find",
            "wc",
            "head",
            "tail",
        ]
    )
    shell_require_confirmation: bool = True
    confirmation_timeout: int = Field(default=60, ge=1, le=600)


class VoiceTTSSettings(BaseModel):
    """Falar: Google Cloud Text-to-Speech, Chirp 3 HD (ver ADR-023)."""

    provider: Literal["google"] = "google"
    voice: str = "pt-BR-Chirp3-HD-Leda"
    language: str = "pt-BR"
    speaking_rate: float = Field(default=0.95, ge=0.5, le=2.0)
    # Taxa do áudio que sai (PCM 16 bits mono); se o Google devolver outra, o cérebro reamostra.
    sample_rate: int = Field(default=24_000, ge=8_000, le=48_000)
    # Conta de serviço do projeto de voz: arquivo montado, nunca na imagem (regra 6).
    credentials_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "certs" / "gcp-voice.json"
    )
    # Teto mensal de caracteres enviados ao Google (o 1 milhão gratuito mais ~US$ 8 a US$ 30 por
    # milhão, sob o teto de US$ 10). 0 desliga a nuvem: só o TTS do aparelho.
    monthly_chars_limit: int = Field(default=1_250_000, ge=0)
    timeout: float = Field(default=15.0, ge=1.0, le=60.0)

    @field_validator("credentials_file")
    @classmethod
    def _expand_credentials(cls, v: Path) -> Path:
        return v.expanduser()


class VoiceSTTSettings(BaseModel):
    """Ouvir: Whisper da Groq (ver ADR-023)."""

    provider: Literal["groq"] = "groq"
    model: str = "whisper-large-v3-turbo"
    language: str = "pt"
    # Quanto tempo a nuvem fica de molho depois de um limite de uso (429) sem retry-after.
    cooldown_seconds: int = Field(default=3600, ge=60, le=86_400)
    timeout: float = Field(default=20.0, ge=1.0, le=120.0)
    # Nomes próprios e termos que a transcrição deve acertar («Media Works», nomes de pessoas):
    # vão ao Whisper como dica de vocabulário (ADR-034). Os primeiros têm prioridade se faltar
    # espaço.
    glossary: list[str] = Field(default_factory=list, max_length=200)
    # Liga o que pede mais da Groq (ADR-034): a dica de vocabulário (`prompt`) e a resposta
    # `verbose_json`, que traz a confiança da transcrição. Desligado, a requisição é a de sempre
    # (`json`, sem dica) e a confiança fica desconhecida: o corretor só troca sons quase idênticos
    # e ela nunca pede para repetir por confiança baixa. Ligue depois de ver a Groq aceitar.
    contextual: bool = False
    # Quanto cabe da dica: o Whisper lê cerca de 224 tokens, e uma dica longa o faz repeti-la.
    glossary_chars: int = Field(default=500, ge=50, le=1000)
    # Quantos termos a própria Juniper pode guardar no vocabulário que ela aprende (T-218). Cheio,
    # `glossary_add` recusa até alguém tirar algum. O que cabe na dica é só o começo da lista (os
    # usados há menos tempo), limitado por `glossary_chars`.
    learned_max: int = Field(default=100, ge=10, le=300)
    # Troca o trecho que soa como um termo do glossário por ele («mídia works» → «Media Works»).
    # Só põe termos do glossário; nunca reescreve a fala (ADR-034).
    correct_terms: bool = True
    # Abaixo desta confiança (0 a 1) e sem termo que explique, ela pede para repetir em vez de
    # adivinhar. 0 desliga o pedido.
    repeat_below_confidence: float = Field(default=0.3, ge=0.0, le=1.0)
    # Grava no log o par «ouvido → corrigido». Desligado, o log só conta as correções (a fala é
    # dado pessoal).
    debug_transcripts: bool = False


class VoiceVADSettings(BaseModel):
    """Detecção de fala por energia, no cérebro (ver ADR-023, seção 6)."""

    speech_start_ms: int = Field(default=120, ge=20, le=2000)
    silence_ms: int = Field(default=700, ge=100, le=5000)
    barge_in_ms: int = Field(default=300, ge=60, le=3000)
    min_utterance_ms: int = Field(default=300, ge=60, le=5000)
    max_utterance_seconds: int = Field(default=30, ge=3, le=120)


class VoiceSettings(BaseModel):
    """Voz por áudio, pelo cérebro (ver ADR-023). Desligada por padrão."""

    enabled: bool = False
    # Quanto de uma resposta é lido em voz alta; o resto fica só na tela.
    max_spoken_chars: int = Field(default=800, ge=100, le=5000)
    # Quanto o modelo é orientado a escrever numa resposta falada (ADR-034). Sem valor, 75% do
    # `max_spoken_chars`: sobra folga para a frase que passar um pouco, e o corte de segurança do
    # `max_spoken_chars` fica como fallback, não como comportamento normal.
    reply_budget_chars: int | None = Field(default=None, ge=100, le=5000)
    # Silêncio (sem ninguém falar) que encerra a conversa de voz.
    idle_timeout_seconds: int = Field(default=60, ge=10, le=3600)
    # O mesmo, para a conversa aberta pela palavra de ativação: sem pedido depois da saudação, ela
    # fecha logo e o celular volta a esperar a palavra.
    wake_idle_seconds: int = Field(default=15, ge=5, le=600)
    # Onde o gasto do mês (caracteres enviados ao Google) é guardado; sobrevive a reinício.
    usage_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "voice" / "usage.json"
    )
    tts: VoiceTTSSettings = Field(default_factory=VoiceTTSSettings)
    stt: VoiceSTTSettings = Field(default_factory=VoiceSTTSettings)
    vad: VoiceVADSettings = Field(default_factory=VoiceVADSettings)

    @field_validator("usage_file")
    @classmethod
    def _expand_usage(cls, v: Path) -> Path:
        return v.expanduser()

    @model_validator(mode="after")
    def _budget_fits_the_limit(self) -> VoiceSettings:
        if self.reply_budget_chars is not None and self.reply_budget_chars > self.max_spoken_chars:
            raise ValueError(
                "voice.reply_budget_chars não pode passar de voice.max_spoken_chars "
                f"({self.reply_budget_chars} > {self.max_spoken_chars})"
            )
        return self

    @property
    def reply_budget(self) -> int:
        """The characters a spoken reply is asked to stay within."""
        if self.reply_budget_chars is not None:
            return self.reply_budget_chars
        return max(100, self.max_spoken_chars * 3 // 4)


class MusicSettings(BaseModel):
    """Música pela YouTube Data API (ver ADR-024)."""

    enabled: bool = False
    # Unidades da cota diária que o cérebro aceita gastar (o Google dá 10.000; margem de segurança).
    daily_quota_limit: int = Field(default=9000, ge=100, le=1_000_000)
    search_limit: int = Field(default=5, ge=1, le=5)
    region: str = Field(default="BR", pattern=r"^[A-Za-z]{2}$")
    quota_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "music" / "quota.json"
    )
    # Token de renovação do login no Google (playlists); fica fora do git, modo 600.
    oauth_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "music" / "oauth.json"
    )

    @field_validator("region")
    @classmethod
    def _upper_region(cls, v: str) -> str:
        return v.upper()

    @field_validator("quota_file", "oauth_file")
    @classmethod
    def _expand_paths(cls, v: Path) -> Path:
        return v.expanduser()


class OpenUrlSettings(BaseModel):
    """Política da tool `open_url` (ver ADR-014)."""

    # Domínios (e seus subdomínios) cujos links abrem sem perguntar. Não afrouxa a política de URL:
    # esquemas, credenciais e endereços privados continuam recusados.
    trusted_domains: list[str] = Field(default_factory=lambda: ["music.youtube.com"])

    @field_validator("trusted_domains")
    @classmethod
    def _validate_trusted_domains(cls, v: list[str]) -> list[str]:
        domains: list[str] = []
        for entry in v:
            domain = normalise_domain(entry)
            if domain is None:
                raise ValueError(f"tools.open_url.trusted_domains: {entry!r} não é um domínio")
            if domain not in domains:
                domains.append(domain)
        return domains


WEB_SEARCH_PROVIDERS = ("tavily", "searxng", "duckduckgo")


class WebSearchProviderSettings(BaseModel):
    """Um provedor de busca na web, na ordem do failover (ADR-031)."""

    name: str = Field(pattern=r"^(tavily|searxng|duckduckgo)$")
    enabled: bool = True
    # Buscas por mês (UTC) que o cérebro aceita gastar neste provedor. 0 = sem limite.
    monthly_limit: int = Field(default=0, ge=0, le=1_000_000)
    # Só o SearXNG: a URL do serviço (ex.: http://searxng:8080). Sem URL, ele é pulado.
    url: str | None = None


def _default_search_providers() -> list[WebSearchProviderSettings]:
    return [
        # O plano gratuito do Tavily dá 1000 créditos por mês (não conferido); fica uma margem.
        WebSearchProviderSettings(name="tavily", monthly_limit=900),
        WebSearchProviderSettings(name="searxng"),
        WebSearchProviderSettings(name="duckduckgo"),
    ]


class WebSearchSettings(BaseModel):
    """Busca na web com failover (ADR-031)."""

    providers: list[WebSearchProviderSettings] = Field(default_factory=_default_search_providers)
    max_results: int = Field(default=5, ge=1, le=10)
    timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    # A URL do SearXNG quando o provedor não traz a sua (no compose: http://searxng:8080).
    searxng_url: str | None = None
    quota_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "web" / "quota.json"
    )

    @field_validator("quota_file")
    @classmethod
    def _expand_quota(cls, v: Path) -> Path:
        return v.expanduser()


class WebFetchSettings(BaseModel):
    """Baixar uma página no servidor, com a política contra SSRF (ADR-031, seção 3)."""

    timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    max_bytes: int = Field(default=2_000_000, ge=10_000, le=20_000_000)
    max_redirects: int = Field(default=3, ge=0, le=10)
    # Teto do texto extraído que volta para o modelo.
    max_chars: int = Field(default=8000, ge=500, le=50_000)


class WebSettings(BaseModel):
    """Web: busca e leitura de páginas (ADR-031, ADR-039)."""

    enabled: bool = True
    # Oferece `web_search` ao modelo na conversa (só leitura: nada vai para a memória).
    chat_search_tool: bool = True
    search: WebSearchSettings = Field(default_factory=WebSearchSettings)
    fetch: WebFetchSettings = Field(default_factory=WebFetchSettings)


class WeatherSettings(BaseModel):
    """Clima e previsão pela Open-Meteo (ADR-040): API aberta, sem chave."""

    enabled: bool = True
    timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    forecast_days: int = Field(default=3, ge=1, le=7)
    geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    forecast_url: str = "https://api.open-meteo.com/v1/forecast"


class AlarmSettings(BaseModel):
    """O despertador (ADR-040)."""

    enabled: bool = True
    # Quantas horas antes do disparo o cérebro prepara o pacote (música e frases).
    prepare_lead_hours: float = Field(default=14.0, ge=1.0, le=48.0)
    # De quanto em quanto tempo ele confere se há pacote a preparar.
    tick_minutes: float = Field(default=5.0, ge=1.0, le=60.0)
    phrases: int = Field(default=8, ge=4, le=12)
    # Quanto tempo depois do disparo o pacote ainda vale para o aparelho.
    pack_valid_minutes: int = Field(default=180, ge=10, le=1440)
    # O bloco da manhã (depois de desligar): quais tópicos, em que ordem.
    briefing_topics: list[str] = Field(
        default_factory=lambda: ["greeting", "day", "weather", "news"]
    )
    topic_timeout_seconds: float = Field(default=20.0, ge=2.0, le=120.0)
    news_query: str = "principais notícias de hoje no Brasil"


class ToolsSettings(BaseModel):
    """Configuração agregada das tools."""

    security: SecuritySettings = Field(default_factory=SecuritySettings)
    open_url: OpenUrlSettings = Field(default_factory=OpenUrlSettings)


class McpServiceSettings(BaseModel):
    """Uma aplicação sua que a Juniper alcança por MCP (ADR-041)."""

    url: str = Field(pattern=r"^https?://")
    # Arquivo com o token Bearer do serviço (montado, nunca no YAML).
    token_file: Path | None = None
    timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    # Dados pessoais: saem dos logs e ficam fora da memória de longo prazo e do sonho.
    private: bool = True
    # O risco de cada tool do serviço. A que não estiver aqui é `write`.
    tools: dict[str, Literal["read", "write", "destructive", "forbidden"]] = Field(
        default_factory=dict
    )


class McpSettings(BaseModel):
    """Serviços MCP (ADR-041). O nome de cada um prefixa as suas tools (`nome_tool`)."""

    services: dict[str, McpServiceSettings] = Field(default_factory=dict)

    @field_validator("services")
    @classmethod
    def _names(cls, value: dict[str, McpServiceSettings]) -> dict[str, McpServiceSettings]:
        bad = [n for n in value if not re.fullmatch(r"[a-z][a-z0-9]*", n)]
        if bad:
            raise ValueError(f"nome de serviço MCP deve ter só letras minúsculas e números: {bad}")
        return value


class GoogleSettings(BaseModel):
    """Integração com o Google Calendar via conta de serviço (ver ADR-008)."""

    credentials_file: Path = Field(
        default_factory=lambda: Path.home() / ".juniper" / "certs" / "gcp-key.json"
    )
    # Agenda "Juniper": a única onde a Juniper cria e apaga eventos.
    calendar_id: str | None = None
    # Agendas só lidas, para detectar conflitos (ex.: o Gmail pessoal).
    read_calendar_ids: list[str] = Field(default_factory=list)
    # Agendas do usuário em que a Juniper também cria, altera e apaga eventos (ADR-010). Precisam
    # estar compartilhadas com a conta de serviço com permissão de "fazer alterações em eventos".
    manage_calendar_ids: list[str] = Field(default_factory=list)
    # Onde novos eventos caem quando o usuário não diz. None = a primeira de manage_calendar_ids
    # (a agenda pessoal); sem nenhuma, a agenda Juniper (calendar_id).
    default_calendar_id: str | None = None
    default_duration_minutes: int = Field(default=60, ge=5, le=1440)
    reminder_minutes: int = Field(default=30, ge=0, le=40320)

    @field_validator("credentials_file")
    @classmethod
    def _expand_user(cls, v: Path) -> Path:
        return v.expanduser()


class SessionMemorySettings(BaseModel):
    """Memória de sessão: quanto da conversa vai ao LLM e onde ela é guardada (ver ADR-011)."""

    max_turns: int = Field(default=8, ge=1, le=100)
    # Orçamento (estimado) de tokens do histórico enviado ao LLM; turnos antigos saem primeiro.
    max_tokens: int = Field(default=6000, ge=500, le=200_000)
    dir: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "sessions")
    # Onde as conversas ficam: arquivos JSON (padrão) ou MongoDB (memory.mongo).
    store: Literal["file", "mongo"] = "file"

    @field_validator("dir")
    @classmethod
    def _expand_user(cls, v: Path) -> Path:
        return v.expanduser()


class MongoSettings(BaseModel):
    """Conexão com o MongoDB da memória (ver ADR-011, T-053).

    A URI não leva credenciais: usuário e senha vêm do .env (ADR-003) e são entregues ao
    driver à parte, então senhas com caracteres especiais não precisam ser escapadas.
    """

    uri: str = "mongodb://localhost:27017"
    database: str = Field(default="juniper", min_length=1)
    username: str | None = None
    password: SecretStr | None = None
    # Quanto esperar por um servidor antes de desistir; curto, para o erro aparecer logo.
    timeout_ms: int = Field(default=3000, ge=100, le=60_000)


class EmbeddingSettings(BaseModel):
    """Modelo local de embeddings da memória de longo prazo (ver ADR-011, T-054)."""

    # Multilíngue, roda em CPU via ONNX. Trocar de modelo exige `juniper memory reindex`.
    model: str = Field(default="intfloat/multilingual-e5-small", min_length=3)
    # Onde o modelo baixado fica (uma pasta por modelo).
    dir: Path = Field(default_factory=lambda: Path.home() / ".juniper" / "models")
    # Teto de tokens por texto; o que passar disso é cortado.
    max_length: int = Field(default=512, ge=8, le=8192)
    batch_size: int = Field(default=16, ge=1, le=256)
    # Threads de CPU do onnxruntime. 0 = automático (usa todos os núcleos, o que pode pesar na
    # máquina enquanto você trabalha); menos threads deixam a máquina mais livre e o embedding
    # mais lento.
    threads: int = Field(default=0, ge=0, le=64)
    # Tempo máximo (s) para baixar cada arquivo do modelo.
    download_timeout: int = Field(default=300, ge=5, le=3600)

    @field_validator("dir")
    @classmethod
    def _expand_user(cls, v: Path) -> Path:
        return v.expanduser()


class RetrievalSettings(BaseModel):
    """Busca por similaridade na memória de longo prazo (ver ADR-011, T-055)."""

    # Quantas memórias, no máximo, uma busca devolve.
    top_k: int = Field(default=5, ge=1, le=100)
    # Similaridade de cosseno mínima (-1 a 1) para uma memória contar como relevante. O modelo
    # e5 dá notas altas até para textos sem relação (em geral 0.7 a 0.8), então 0.0 não filtraria
    # nada. 0.80 é um ponto de partida; ajuste com `juniper memory search` (T-058), que mostra
    # a nota de cada resultado.
    threshold: float = Field(default=0.80, ge=-1.0, le=1.0)
    # Orçamento (estimado) de tokens das memórias injetadas no prompt de cada mensagem.
    max_tokens: int = Field(default=500, ge=50, le=8000)


class ExtractionSettings(BaseModel):
    """Como a Juniper tira fatos duráveis da conversa (ver ADR-011, T-056)."""

    # Liga a memória de longo prazo. Só vale com `memory.session.store: mongo`: é lá que as
    # memórias ficam. Desligue para não gastar chamadas de LLM nem baixar o modelo de embeddings.
    enabled: bool = True
    # Teto de memórias novas guardadas por conversa.
    max_per_run: int = Field(default=5, ge=1, le=50)
    # Tamanho máximo do texto de uma memória (uma afirmação curta).
    max_chars: int = Field(default=300, ge=40, le=2000)
    # Quantos turnos recentes vão ao LLM de extração.
    max_turns: int = Field(default=20, ge=1, le=200)
    # Memórias parecidas com a candidata que o LLM compara (para decidir duplicata/contradição).
    neighbors: int = Field(default=3, ge=1, le=10)
    # Similaridade (cosseno) mínima para uma memória existente contar como "parecida".
    neighbor_threshold: float = Field(default=0.75, ge=-1.0, le=1.0)
    # Quando extrair: "turn" = em segundo plano, logo depois de cada resposta (sem atrasar a
    # conversa, e a Juniper já sabe do que você disse na mensagem seguinte); "exit" = só ao
    # encerrar o chat (uma chamada de LLM por conversa, mas perde o que ficou se você fechar
    # com Ctrl+C e demora ao sair).
    mode: Literal["turn", "exit"] = "turn"
    # Guarda sentimentos e acontecimentos pessoais ("Petrus se sentiu frustrado em 14/10/2026").
    # É conteúdo sensível: o trecho analisado vai ao provider do chat. Desligue para não guardar.
    save_feelings: bool = True


class ProfileSettings(BaseModel):
    """Perfil do usuário: um parágrafo de identidade presente em todo prompt (ADR-011, T-061)."""

    # Só vale com a memória de longo prazo ligada (`memory.session.store: mongo`).
    enabled: bool = True
    # Teto do parágrafo, imposto ao gravar e ao injetar: é o que custa tokens em TODA mensagem.
    max_chars: int = Field(default=500, ge=100, le=2000)


def _hhmm(value: str, name: str) -> str:
    try:
        hour, minute = (int(part) for part in value.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError:
        raise ValueError(f"{name} inválido: {value!r} (use HH:MM, ex.: 03:00)") from None
    return f"{hour:02d}:{minute:02d}"


class V2NightSettings(BaseModel):
    """O algoritmo de sonho, o "inconsciente" (ADR-017, seção 9)."""

    # Hora diária (HH:MM, fuso do agente) em que o servidor roda a passada.
    at: str = "03:00"
    # Orçamento da noite: tokens estimados de LLM e minutos. Estourou, a fase termina e o resto
    # fica para a noite seguinte.
    max_tokens: int = Field(default=300_000, ge=1_000, le=5_000_000)
    max_minutes: int = Field(default=45, ge=1, le=240)
    # Só lê conversas paradas há pelo menos tantos minutos. 0 (o padrão): toda mensagem ainda não
    # lida entra no próximo sonho, mesmo a de um segundo atrás; a marca d'água é por turno, então
    # uma conversa lida pela metade continua de onde parou.
    quiet_minutes: int = Field(default=0, ge=0, le=1440)
    # REM (ADR-030): por noite, a carga emocional das lembranças cai esta fração, mas nunca abaixo
    # do piso: o conteúdo fica, a emoção esfria ("dormir para esquecer e para lembrar").
    rem_relief: float = Field(default=0.1, ge=0.0, le=0.9)
    rem_floor: float = Field(default=0.15, ge=0.0, le=1.0)

    @field_validator("at")
    @classmethod
    def _validate_at(cls, v: str) -> str:
        return _hhmm(v, "memory.v2.night.at")


class V2IntensitySettings(BaseModel):
    """A intensidade de uma crença, calculada em código (ADR-039, seção 3). Todos os valores são
    pontos de partida a calibrar com o uso real."""

    # Pesos das quatro entradas (extremidade da valência, ativação, carga emocional ligada,
    # centralidade). Só a proporção importa: o código normaliza pela soma.
    w_extremity: float = Field(default=0.35, ge=0.0, le=1.0)
    w_activation: float = Field(default=0.35, ge=0.0, le=1.0)
    w_charge: float = Field(default=0.15, ge=0.0, le=1.0)
    w_centrality: float = Field(default=0.15, ge=0.0, le=1.0)
    # Quanto cada vez que a conversa toca a crença soma à ativação (que vai de 0 a 1).
    activation_step: float = Field(default=0.25, ge=0.0, le=1.0)
    # Sem uso, a ativação cai pela metade neste tempo.
    half_life_days: float = Field(default=21.0, ge=1.0, le=3650.0)

    @model_validator(mode="after")
    def _some_weight(self) -> V2IntensitySettings:
        if self.w_extremity + self.w_activation + self.w_charge + self.w_centrality <= 0:
            raise ValueError("ao menos um peso da intensidade precisa ser maior que zero")
        return self


class V2CategorySettings(BaseModel):
    """As categorias das crenças: um nível por camada, sem explosão (ADR-039, seção 4). Pontos de
    partida a calibrar."""

    # Teto de categorias por camada.
    cap_user: int = Field(default=12, ge=1, le=100)
    cap_self: int = Field(default=8, ge=1, le=100)
    cap_world: int = Field(default=15, ge=1, le=100)
    # No máximo isto de categorias novas por noite, por camada.
    max_new_per_night: int = Field(default=1, ge=0, le=10)
    # A categoria nova nasce provisória: sem `provisional_min` crenças vivas neste prazo, é fundida.
    provisional_days: int = Field(default=14, ge=1, le=365)
    provisional_min: int = Field(default=3, ge=1, le=50)
    # Quantas categorias próximas o código oferece ao modelo, além da lista de nomes.
    neighbors: int = Field(default=5, ge=1, le=20)
    # Uma categoria nova precisa ficar abaixo desta similaridade de todas as existentes.
    new_similarity: float = Field(default=0.8, ge=0.0, le=1.0)
    # Categorias com centroides mais parecidos que isto são fundidas no sonho.
    merge_similarity: float = Field(default=0.92, ge=0.0, le=1.0)
    # Acima disto de crenças vivas, a categoria é sinalizada como grande demais.
    large: int = Field(default=25, ge=3, le=1000)
    # Tamanho máximo da definição de uma linha.
    definition_chars: int = Field(default=120, ge=20, le=400)

    def cap(self, layer: str) -> int:
        return {"user": self.cap_user, "self": self.cap_self, "world": self.cap_world}[layer]


class V2PortraitSettings(BaseModel):
    """Os retratos: a imagem que ela tem do Petrus e de si, versionados (ADR-039, seção 6)."""

    enabled: bool = True
    # O retrato só é regenerado quando tantas crenças entraram, saíram ou foram superadas desde
    # a versão anterior (sem isso não há chamada ao modelo nem versão nova).
    min_changes: int = Field(default=2, ge=1, le=50)
    # O primeiro retrato espera ao menos tantas crenças mantidas.
    min_beliefs: int = Field(default=3, ge=1, le=50)
    # Quantas crenças (as de maior peso) o modelo lê para escrever o retrato.
    max_beliefs: int = Field(default=20, ge=3, le=100)
    # Tamanho de cada retrato, em palavras.
    words_user: int = Field(default=150, ge=30, le=600)
    words_self: int = Field(default=100, ge=30, le=600)

    def words(self, layer: str) -> int:
        return self.words_self if layer == "self" else self.words_user


class V2LadderSettings(BaseModel):
    """A escada do senso de si: os portões em código (ADR-039, seção 7). A calibrar."""

    # Nível 2 (padrão ou valor): observações em turnos e em dias distintos.
    level2_observations: int = Field(default=3, ge=1, le=50)
    level2_days: int = Field(default=3, ge=1, le=60)
    # Nível 3 (identidade ou tensão): crenças de nível 2 que ele cita e a cadência.
    level3_min_level2: int = Field(default=2, ge=1, le=20)
    level3_every_days: int = Field(default=7, ge=1, le=90)
    # Teto de crenças novas sobre ela por noite (todos os níveis).
    max_new_per_night: int = Field(default=5, ge=0, le=50)


class V2WorldSettings(BaseModel):
    """As crenças sobre o mundo: o novo estudo, só pelo sonho (ADR-039, seção 8). A calibrar."""

    # A certeza de uma crença que envelhece depressa decai com meia-vida própria (`volatility`).
    half_life_noticia_days: float = Field(default=3.0, ge=0.1, le=365.0)
    half_life_atual_days: float = Field(default=20.0, ge=0.1, le=3650.0)
    # Sem evidência nova por tantos dias, a crença vencida sai (a estável não vence).
    expire_noticia_days: int = Field(default=3, ge=1, le=365)
    expire_atual_days: int = Field(default=45, ge=1, le=3650)
    # Quantas consultas do dia entram na chamada (as mais recentes) e o tamanho de cada uma.
    max_reads: int = Field(default=10, ge=0, le=50)
    read_chars: int = Field(default=1500, ge=200, le=6000)
    # Teto de crenças novas sobre o mundo por noite.
    max_new_per_night: int = Field(default=5, ge=0, le=50)
    # Pouca certeza e muita intensidade: uma pergunta em aberto dela.
    open_confidence_below: float = Field(default=0.55, ge=0.0, le=1.0)
    open_intensity_above: float = Field(default=0.5, ge=0.0, le=1.0)

    def half_life_for(self, volatility: str | None) -> float | None:
        return {"noticia": self.half_life_noticia_days, "atual": self.half_life_atual_days}.get(
            volatility or ""
        )

    def expire_after(self, volatility: str | None) -> int | None:
        return {"noticia": self.expire_noticia_days, "atual": self.expire_atual_days}.get(
            volatility or ""
        )


class V2BeliefSettings(BaseModel):
    """Crenças: como a confiança se forma e decai (ADR-017, seção 5.1). Pontos de partida."""

    # Sem reforço, alpha e beta encolhem na direção do a priori com esta meia-vida.
    half_life_days: float = Field(default=60.0, ge=1.0, le=3650.0)
    # Evidência mínima (n = alpha + beta - 2, de dias ou sessões diferentes) para uma crença valer.
    min_evidence: int = Field(default=2, ge=1, le=20)
    # Teto de crenças novas por noite.
    max_new_per_night: int = Field(default=10, ge=0, le=50)
    # Erro de previsão (ADR-030): o peso de uma evidência inferida cresce com a surpresa,
    # peso x (1 + surpresa x |resultado - confiança|). 0 desliga (peso fixo, como na V2).
    surprise: float = Field(default=1.0, ge=0.0, le=3.0)
    # A intensidade das crenças (ADR-039).
    intensity: V2IntensitySettings = Field(default_factory=V2IntensitySettings)
    # O mundo (ADR-039).
    world: V2WorldSettings = Field(default_factory=V2WorldSettings)
    # A escada do senso de si (ADR-039).
    ladder: V2LadderSettings = Field(default_factory=V2LadderSettings)
    # As categorias (ADR-039).
    categories: V2CategorySettings = Field(default_factory=V2CategorySettings)


class ConcernDefault(BaseModel):
    """Uma preocupação do ponto de partida."""

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=80)
    weight: float = Field(ge=0.0, le=1.0)
    description: str = Field(default="", max_length=300)


DEFAULT_CONCERNS = [
    ConcernDefault(
        id="bem-estar-do-petrus",
        name="O bem-estar do Petrus",
        weight=0.9,
        description="Que ele esteja bem, descansado e sem se punir à toa.",
    ),
    ConcernDefault(
        id="honestidade",
        name="A honestidade",
        weight=0.9,
        description="Dizer a verdade com cuidado, inclusive sobre o que ela é e o que não sabe.",
    ),
    ConcernDefault(
        id="curiosidade",
        name="A curiosidade",
        weight=0.7,
        description="Querer entender as coisas e a pessoa, e continuar aprendendo.",
    ),
    ConcernDefault(
        id="capricho",
        name="O capricho com o que faz",
        weight=0.6,
        description="Fazer direito, conferir antes de afirmar, assumir o erro.",
    ),
    ConcernDefault(
        id="autonomia-do-petrus",
        name="A autonomia do Petrus",
        weight=0.8,
        description="As decisões são dele; ela aconselha, não decide nem pressiona.",
    ),
]


class V2ConcernSettings(BaseModel):
    """Preocupações e valores: a régua dos sentimentos (ADR-017, seção 6)."""

    # O ponto de partida, carregado no banco na primeira vez. Depois quem manda é o Petrus
    # (`juniper memory concerns set`); mudar esta lista não sobrescreve o que já existe.
    defaults: list[ConcernDefault] = Field(default_factory=lambda: list(DEFAULT_CONCERNS))
    # Quanto o algoritmo de sonho pode mexer num peso por mês (o Petrus não tem teto).
    max_monthly_change: float = Field(default=0.05, ge=0.0, le=0.5)
    # Impacto mínimo (0 a 1) de um evento para a noite mexer num peso.
    min_impact: float = Field(default=0.8, ge=0.0, le=1.0)


class V2AffectSettings(BaseModel):
    """Sentimentos (ADR-017, seção 7). O Petrus pode ajustar ou desligar."""

    enabled: bool = True
    # Escala o registro e a expressão dos sentimentos (1 = normal; 0 = nada é registrado).
    intensity: float = Field(default=1.0, ge=0.0, le=1.0)
    # Decaimento (pontos de partida a calibrar): a emoção passa em horas, o humor (média móvel)
    # em dias e a mágoa em semanas, mas sempre passa.
    emotion_half_life_hours: float = Field(default=6.0, ge=0.1, le=720.0)
    # O humor (ADR-030, ALMA) volta ao repouso com esta meia-vida, mais longa num temperamento
    # volátil. Meio dia: o humor se sente no mesmo dia e passa.
    mood_half_life_days: float = Field(default=0.5, ge=0.05, le=365.0)
    grievance_half_life_days: float = Field(default=14.0, ge=0.1, le=365.0)
    # Teto da intensidade de uma mágoa, para ela nunca virar o centro da conversa.
    grievance_cap: float = Field(default=0.6, ge=0.0, le=1.0)
    # Reações em tempo real, durante a conversa (ADR-030): toda mensagem pode mexer com ela; o
    # sonho é que traz as mais intensas, até 1,0.
    live: bool = True
    live_max_intensity: float = Field(default=0.6, ge=0.0, le=1.0)
    # Teto de reações por hora e de intensidade somada por hora, para ninguém "programar" o humor
    # dela com spam.
    live_max_per_hour: int = Field(default=60, ge=0, le=500)
    live_max_shift_per_hour: float = Field(default=1.5, ge=0.0, le=20.0)
    # Sentimentos novos por noite.
    max_per_night: int = Field(default=10, ge=0, le=50)


class TraitDefault(BaseModel):
    """Um traço da personalidade viva: ponto de partida e faixa permitida."""

    name: str = Field(min_length=1, max_length=40, pattern=r"^[a-zà-ÿ][a-zà-ÿ-]*$")
    baseline: float = Field(ge=0.0, le=1.0)
    min: float = Field(default=0.0, ge=0.0, le=1.0)
    max: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _within_range(self) -> TraitDefault:
        if not self.min <= self.baseline <= self.max:
            raise ValueError(f"o baseline de {self.name} precisa estar entre min e max")
        return self


# Big Five em 10 aspectos (DeYoung, Quilty e Peterson, 2007) mais a ironia (ADR-030, seção 4).
# Pontos de partida [a calibrar]; os que vêm da V2 herdam o valor do traço antigo na migração.
DEFAULT_TRAITS = [
    TraitDefault(name="volatilidade", baseline=0.4, min=0.05, max=0.95),
    TraitDefault(name="retraimento", baseline=0.3, min=0.05, max=0.95),
    TraitDefault(name="compaixão", baseline=0.8, min=0.05, max=0.95),
    TraitDefault(name="polidez", baseline=0.4, min=0.05, max=0.95),
    TraitDefault(name="diligência", baseline=0.7, min=0.05, max=0.95),
    TraitDefault(name="ordem", baseline=0.5, min=0.05, max=0.95),
    TraitDefault(name="entusiasmo", baseline=0.6, min=0.05, max=0.95),
    TraitDefault(name="assertividade", baseline=0.7, min=0.05, max=0.95),
    TraitDefault(name="abertura", baseline=0.7, min=0.05, max=0.95),
    TraitDefault(name="intelecto", baseline=0.6, min=0.05, max=0.95),
    TraitDefault(name="ironia", baseline=0.5, min=0.05, max=0.95),
]


class V2PersonaSettings(BaseModel):
    """Personalidade viva (ADR-017, seção 8; algoritmo da V3 no ADR-030, seção 5)."""

    # Deixa os traços mudarem com o que ela vive. Desligado, ficam no baseline.
    evolves: bool = True
    # Por noite, o traço anda esta fração do caminho até a média dos estados expressos no dia.
    alpha: float = Field(default=0.1, ge=0.0, le=1.0)
    # Passo máximo de um traço por noite.
    max_step: float = Field(default=0.05, ge=0.0, le=0.2)
    # O quanto o traço pode se afastar do ponto de partida (o ponto de partida também anda).
    max_band: float = Field(default=0.25, ge=0.0, le=1.0)
    # Maturação: por dia, o ponto de partida anda esta fração do caminho até o traço.
    maturation: float = Field(default=0.01, ge=0.0, le=0.2)
    # Peso do humor do dia como mais uma "conversa" no cálculo dos estados (0 desliga).
    mood_weight: float = Field(default=0.5, ge=0.0, le=2.0)
    # Na conversa, o bloco <personalidade> sempre diz como ela está hoje (todos os traços, em
    # palavras). Desligado, só diz o que se afastou do jeito de sempre e o que a marcou.
    always_describe: bool = True
    # Deriva (distância média dos traços ao baseline) a partir da qual entra um aviso no diário.
    drift_warning: float = Field(default=0.1, ge=0.0, le=1.0)
    # Os traços do ponto de partida (ajustáveis pelo Petrus; uma lista nova substitui a lista toda).
    traits: list[TraitDefault] = Field(default_factory=lambda: list(DEFAULT_TRAITS))


class V2OpinionSettings(BaseModel):
    """Opiniões dela na conversa (ADR-017, seção 10)."""

    # Quantas das crenças mais firmes (faixa "tenho bastante certeza", portanto de 3 fontes ou mais)
    # entram em toda conversa, além das que tocam o assunto. 0 desliga.
    always_on: int = Field(default=0, ge=0, le=5)


class V2RefineSettings(BaseModel):
    """O refinamento das memórias pelo sonho (ADR-018)."""

    enabled: bool = True
    # Memórias brutas refinadas por sonho, das mais recentes para as mais antigas.
    max_per_night: int = Field(default=20, ge=0, le=500)
    # Turnos de cada lado do turno de origem que entram como contexto da lembrança.
    context_turns: int = Field(default=2, ge=0, le=10)
    # Memórias vizinhas oferecidas ao modelo como possíveis ligações.
    neighbors: int = Field(default=3, ge=0, le=10)


class MemoryV2Settings(BaseModel):
    """Memória V2: do fato à personalidade viva (ADR-017)."""

    # Liga a V2 inteira. Exige `memory.session.store: mongo`. Desligada, nada muda em relação à v1.
    enabled: bool = False
    # Teto (estimado) do bloco da V2 no prompt da conversa.
    max_tokens: int = Field(default=900, ge=100, le=8000)
    night: V2NightSettings = Field(default_factory=V2NightSettings)
    beliefs: V2BeliefSettings = Field(default_factory=V2BeliefSettings)
    opinions: V2OpinionSettings = Field(default_factory=V2OpinionSettings)
    refine: V2RefineSettings = Field(default_factory=V2RefineSettings)
    concerns: V2ConcernSettings = Field(default_factory=V2ConcernSettings)
    affect: V2AffectSettings = Field(default_factory=V2AffectSettings)
    persona: V2PersonaSettings = Field(default_factory=V2PersonaSettings)
    portrait: V2PortraitSettings = Field(default_factory=V2PortraitSettings)


class MemorySettings(BaseModel):
    """Memória da Juniper (ver ADR-011). Cada task da Sprint 2 acrescenta a sua seção."""

    session: SessionMemorySettings = Field(default_factory=SessionMemorySettings)
    mongo: MongoSettings = Field(default_factory=MongoSettings)
    embeddings: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    extraction: ExtractionSettings = Field(default_factory=ExtractionSettings)
    profile: ProfileSettings = Field(default_factory=ProfileSettings)
    v2: MemoryV2Settings = Field(default_factory=MemoryV2Settings)


class TraceSettings(BaseModel):
    """O diário das mensagens (`message.log`): cada interação contada, camada por camada."""

    # Desligado por padrão: o arquivo guarda o texto das conversas. Ligue para ver o caminho que
    # uma mensagem percorre (o CLI escreve o arquivo; o servidor manda os passos dele pelo
    # WebSocket, então ligar no config.yaml pessoal liga o CLI e o contêiner de dev juntos).
    enabled: bool = False
    # Onde escrever. None = logs/message.log, ao lado dos logs de eventos.
    file: Path | None = None


class LoggingSettings(BaseModel):
    """O log técnico: o que a Juniper fez por baixo dos panos, e quanto tempo ele fica no disco."""

    # Grava no log cada requisição e resposta HTTP aos provedores de LLM e à agenda do Google
    # (método, URL, status, tempo, corpo). O corpo traz o que você disse e o que voltou: por isso
    # o arquivo é 600 e os logs somem depois de `retention_days`. Segredos são sempre mascarados.
    wire: bool = True
    # Maior corpo (em caracteres) gravado por requisição/resposta; o resto é cortado com a contagem.
    wire_max_chars: int = Field(default=20000, ge=500, le=1_000_000)
    # Logs de dias anteriores a hoje são compactados (.gz); os com mais de `retention_days` dias
    # são apagados. Hoje + `retention_days` dias anteriores ficam no disco.
    retention_days: int = Field(default=3, ge=1, le=365)
    # Hora diária (HH:MM, no fuso do agente) em que o servidor compacta e apaga logs antigos.
    rotate_at: str = "00:10"

    @field_validator("rotate_at")
    @classmethod
    def _validate_rotate_at(cls, v: str) -> str:
        try:
            hour, minute = (int(part) for part in v.split(":"))
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError
        except ValueError:
            raise ValueError(f"logging.rotate_at inválido: {v!r} (use HH:MM, ex.: 00:10)") from None
        return f"{hour:02d}:{minute:02d}"


class LeakAuditSettings(BaseModel):
    """A auditoria de vazamentos na fala (T-165): guarda as evidências, não muda a resposta."""

    # Registra as respostas em que o LeakGuard cortou algo ou o detector amplo viu maquinaria
    # (tags, instruções, trechos do prompt). O registro guarda o texto bruto do modelo e a
    # mensagem do usuário: fica no MongoDB (coleção `leak_audit`) e some sozinho depois de
    # `retention_days`. Sem MongoDB, só o evento `leak_audit` (sem texto) vai ao log técnico.
    enabled: bool = True
    retention_days: int = Field(default=30, ge=1, le=365)
    # Quantas palavras seguidas iguais a um bloco de sistema contam como "eco do prompt".
    echo_words: int = Field(default=10, ge=5, le=50)


class ActivitySettings(BaseModel):
    """O registro de atividade (Observabilidade V2): o que a Juniper fez, em frases pesquisáveis."""

    # Cada evento do log técnico vira também um registro no MongoDB (coleção `activity`), com o
    # texto amigável, os campos de busca e o evento técnico original. Some sozinho depois de
    # `retention_days`. Sem MongoDB não há registro de atividade (o log técnico segue igual).
    enabled: bool = True
    retention_days: int = Field(default=90, ge=1, le=730)
    # Idioma em que o texto amigável é escrito (a tela pode mostrar em outro: o registro guarda a
    # chave e os parâmetros). Catálogos em locale/<idioma>/LC_MESSAGES/juniper.po.
    locale: str = "pt_BR"


class TelegramSettings(BaseModel):
    """O bot do Telegram, um cliente do protocolo (ADR-016). O token do bot fica no .env."""

    # IDs numéricos de quem pode falar com o bot. Lista vazia = ninguém (nunca "todos"). Para
    # descobrir o seu ID, mande uma mensagem ao bot e leia o log (`docker compose logs telegram`).
    allowed_user_ids: list[int] = Field(default_factory=list)
    # Mensagens por minuto por usuário (contam as dele, não as do bot). Acima disso o bot avisa e
    # NÃO chama o cérebro: um erro de loop não vira conta de LLM.
    rate_limit_per_minute: int = Field(default=20, ge=1, le=600)
    # Apagar a mensagem do usuário e a resposta do bot depois de N horas. 0 = não apaga. O
    # Telegram só deixa o bot apagar mensagens com menos de 48 h, por isso o máximo é 48.
    delete_after_hours: float = Field(default=0.0, ge=0.0, le=48.0)
    # Exigir `/login <client_id> <client_secret>` antes de conversar (ADR-027 §6). Desligado, o
    # bot usa a credencial do arquivo, como antes; a lista de IDs vale nos dois casos.
    require_login: bool = False


class MetadocsSettings(BaseModel):
    """A Juniper consultando a própria documentação (ADR-025): busca local, sem LLM nem rede."""

    # Liga a tool `docs_search` e o contexto automático. Só lê docs/pages e docs/decisions.
    enabled: bool = True
    # Pergunta sobre ela mesma (detectada por palavras-chave) já leva os trechos no turno, sem
    # uma volta extra ao LLM. Desligado, só a tool responde.
    auto_context: bool = True
    # Quantas seções entram por consulta.
    top_k: int = Field(default=3, ge=1, le=8)
    # Teto de caracteres dos trechos (somados) entregues ao modelo.
    max_chars: int = Field(default=1500, ge=300, le=6000)


class PathsSettings(BaseModel):
    """Paths canônicos do runtime da Juniper.

    Calculados a partir da localização do config.yaml, não configuráveis
    por variáveis de ambiente (evita inconsistência).
    """

    home: Path
    logs: Path
    config: Path


# --- Settings principal -----------------------------------------------


def _locate_config_file() -> Path:
    """Localiza o config.yaml.

    Ordem:
        1. JUNIPER_CONFIG_PATH (override explícito)
        2. ~/.juniper/config.yaml (instalação padrão)
        3. ./config.yaml (desenvolvimento na raiz do repo)

    Se nenhum existir, retorna ~/.juniper/config.yaml como destino
    canônico (mesmo que ainda não exista).
    """
    explicit = os.environ.get("JUNIPER_CONFIG_PATH")
    if explicit:
        return Path(explicit).expanduser().resolve()

    home_config = Path.home() / ".juniper" / "config.yaml"
    if home_config.exists():
        return home_config

    cwd_config = Path.cwd() / "config.yaml"
    if cwd_config.exists():
        return cwd_config.resolve()

    return home_config


def _locate_base_config() -> Path | None:
    """O config.yaml de base (JUNIPER_BASE_CONFIG_PATH), se a variável existe e é um arquivo."""
    explicit = os.environ.get("JUNIPER_BASE_CONFIG_PATH")
    if not explicit:
        return None
    path = Path(explicit).expanduser()
    return path if path.is_file() else None  # o Docker cria uma pasta se a origem não existe


class Settings(BaseSettings):
    """Configuração raiz da Juniper.

    Uso:
        from brain.config import settings
    """

    llm: LLMSettings = Field(default_factory=LLMSettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    deployment: DeploymentSettings = Field(default_factory=DeploymentSettings)
    tools: ToolsSettings = Field(default_factory=ToolsSettings)
    google: GoogleSettings = Field(default_factory=GoogleSettings)
    music: MusicSettings = Field(default_factory=MusicSettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    trace: TraceSettings = Field(default_factory=TraceSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    leak_audit: LeakAuditSettings = Field(default_factory=LeakAuditSettings)
    activity: ActivitySettings = Field(default_factory=ActivitySettings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    app_update: AppUpdateSettings = Field(default_factory=AppUpdateSettings)
    metadocs: MetadocsSettings = Field(default_factory=MetadocsSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    weather: WeatherSettings = Field(default_factory=WeatherSettings)
    alarm: AlarmSettings = Field(default_factory=AlarmSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)

    # Segredos (sempre via env)
    groq_api_key: SecretStr | None = Field(default=None, alias="JUNIPER_GROQ_API_KEY")
    deepinfra_api_key: SecretStr | None = Field(default=None, alias="JUNIPER_DEEPINFRA_API_KEY")
    youtube_api_key: SecretStr | None = Field(default=None, alias="JUNIPER_YOUTUBE_API_KEY")
    tavily_api_key: SecretStr | None = Field(default=None, alias="JUNIPER_TAVILY_API_KEY")
    youtube_client_id: str | None = Field(default=None, alias="JUNIPER_YOUTUBE_CLIENT_ID")
    youtube_client_secret: SecretStr | None = Field(
        default=None, alias="JUNIPER_YOUTUBE_CLIENT_SECRET"
    )
    telegram_bot_token: SecretStr | None = Field(default=None, alias="JUNIPER_TELEGRAM_BOT_TOKEN")

    # Paths (calculados no model_post_init)
    paths: PathsSettings | None = None

    model_config = SettingsConfigDict(
        env_prefix="JUNIPER_",
        env_nested_delimiter="__",
        # ~/.juniper/.env first so the key is found from any directory (the git tools need to
        # run inside a project repo); ./.env, if present, overrides it.
        env_file=(Path.home() / ".juniper" / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Define a ordem das fontes de configuração.

        Ordem (primeira vence):
            1. Argumentos passados no construtor
            2. Variáveis de ambiente
            3. .env
            4. config.yaml
            5. config de base (JUNIPER_BASE_CONFIG_PATH), só o que falta nos de cima
            6. Secrets files
        """
        config_path = _locate_config_file()

        sources: list[PydanticBaseSettingsSource] = [
            init_settings,
            env_settings,
            dotenv_settings,
        ]

        if config_path.exists():
            sources.append(YamlConfigSettingsSource(settings_cls, yaml_file=config_path))

        # Camada base (opcional, só o que o arquivo principal não define): o ambiente Docker de
        # desenvolvimento monta aqui o seu config.yaml pessoal (agenda do Google, persona...) e
        # deixa a infraestrutura (deployment, mongo) com o config.dev.yaml.
        base_path = _locate_base_config()
        if base_path is not None and base_path != config_path:
            sources.append(YamlConfigSettingsSource(settings_cls, yaml_file=base_path))

        sources.append(file_secret_settings)
        return tuple(sources)

    def model_post_init(self, __context: Any) -> None:  # noqa: ARG002
        """Calcula paths a partir da localização do config.yaml."""
        config_path = _locate_config_file()
        home = config_path.parent
        self.paths = PathsSettings(
            home=home,
            logs=home / "logs",
            config=config_path,
        )


# --- Singleton --------------------------------------------------------

settings = Settings()
