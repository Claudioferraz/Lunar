"""
╔══════════════════════════════════════════════════════════════╗
║         PORTARIA INTELIGENTE — Praça Capital  v3             ║
║                                                              ║
║  Melhorias v3:                                               ║
║  - Coleta sequencial obrigatória: nome → torre → sala        ║
║  - STT corrigido: pause_threshold alto, sem corte prematuro  ║
║  - Removida frase "ouvindo" que vazava no áudio              ║
║  - Código deduplicado (estava colado duas vezes)             ║
║  - Documentação completa em todas as funções                 ║
║  - Tratamento de erros mais robusto                          ║
╚══════════════════════════════════════════════════════════════╝

Dependências:
    pip install edge-tts pygame SpeechRecognition pyaudio ollama
"""

# ── Imports padrão ─────────────────────────────────────────────
import json
import os
import asyncio
import tempfile
import threading
from datetime import datetime, timedelta

# ── Imports opcionais (TTS / STT / áudio) ──────────────────────
try:
    import edge_tts
    TTS_DISPONIVEL = True
except ImportError:
    TTS_DISPONIVEL = False
    print("  [AVISO] edge-tts não instalado — voz desativada.")

try:
    import speech_recognition as sr
    STT_DISPONIVEL = True
except ImportError:
    STT_DISPONIVEL = False
    print("  [AVISO] SpeechRecognition não instalado — microfone desativado.")

try:
    import pygame
    PYGAME_DISPONIVEL = True
except ImportError:
    PYGAME_DISPONIVEL = False
    print("  [AVISO] pygame não instalado — reprodução de áudio desativada.")

try:
    import ollama
    OLLAMA_DISPONIVEL = True
except ImportError:
    OLLAMA_DISPONIVEL = False
    print("  [ERRO] ollama não instalado. Execute: pip install ollama")

# ── Criação de diretórios necessários ──────────────────────────
os.makedirs("logs", exist_ok=True)
os.makedirs("cache_audio", exist_ok=True)


# ══════════════════════════════════════════════════════════════
#  CONFIGURAÇÕES GLOBAIS
# ══════════════════════════════════════════════════════════════

MODELO = "gemma2:2b"

TORRES = [
    "Chicago", "Tokyo", "Sidney", "Frankfurt", "Moscou",
    "Madri", "Londres", "Nova York", "Milão", "Roma",
    "São Paulo", "Paris", "Toronto",
]

GRUPO_ACESSO_VISITANTE = "Visitantes"
VALIDADE_DIAS          = 1

# Voz neural Microsoft — troque por "pt-BR-AntonioNeural" para masculino
VOZ_NEURAL = "pt-BR-FranciscaNeural"

# Frases fixas pré-geradas em cache para resposta imediata
# ATENÇÃO: "ouvindo" foi removido — não deve haver frase de "pode falar"
#          pois o sistema já fica aguardando silenciosamente.
FRASES_CACHE: dict[str, str] = {
    "abertura":      "Olá! Bem-vindo ao Praça Capital. Vamos iniciar seu cadastro.",
    "aguarde":       "Um momento, por favor.",
    "nao_entendi":   "Não entendi bem. Pode repetir?",
    "ramal":         "Vou acionar o ramal da sala para autorização.",
    "acesso_negado": "Acesso não autorizado. Entre em contato com quem você vai visitar.",
}

# ── Prompt do modelo ───────────────────────────────────────────
# O prompt instrui o modelo a coletar UMA informação por vez,
# na ordem fixa: nome → torre → sala.
PROMPT_SISTEMA = f"""
Você é o Totem de Autoatendimento do Praça Capital, um condomínio empresarial.
Torres disponíveis: {', '.join(TORRES)}.

REGRAS OBRIGATÓRIAS:
- Seja cordial, objetivo e profissional.
- Colete as informações UMA POR VEZ, nesta ordem fixa:
    1. Nome completo
    3. Torre (escolha da lista disponível)
    4. Número da sala
- Só passe para o próximo campo depois de confirmar o atual.
- Nunca pergunte dois campos ao mesmo tempo.
- Respostas CURTAS (máximo 2 frases).
- Quando tiver nome, torre E sala preenchidos: use status "completo".

RESPONDA SOMENTE com JSON válido, sem markdown, sem texto extra fora do JSON.

FORMATO OBRIGATÓRIO:
{{
  "nome":    "string ou null",
  "torre":   "string ou null",
  "sala":    "string ou null",
  "status":  "coletando | completo",
  "mensagem": "resposta curta e cordial ao visitante"
}}
""".strip()


# ══════════════════════════════════════════════════════════════
#  MOTOR DE VOZ (TTS — Text-to-Speech)
# ══════════════════════════════════════════════════════════════

class MotoVoz:
    """
    Gerencia síntese de voz via edge-tts (Microsoft Neural TTS)
    e reprodução via pygame.mixer.

    Estratégias de desempenho:
    - Frases fixas são pré-geradas em cache_audio/ na inicialização.
    - Frases dinâmicas são geradas em arquivo temporário e descartadas.
    - Um threading.Lock garante que apenas um áudio toca por vez.
    """

    def __init__(self):
        self._cache: dict[str, str] = {}   # texto → caminho do arquivo
        self._lock  = threading.Lock()
        if PYGAME_DISPONIVEL:
            pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)

    # ── Síntese assíncrona ──────────────────────────────────────

    async def _sintetizar(self, texto: str, destino: str) -> None:
        """Gera arquivo MP3 a partir de texto usando edge-tts."""
        comunicar = edge_tts.Communicate(texto, VOZ_NEURAL)
        await comunicar.save(destino)

    async def _pre_cache_async(self) -> None:
        """Gera em paralelo todos os áudios de FRASES_CACHE."""
        tarefas = []
        for chave, frase in FRASES_CACHE.items():
            path = f"cache_audio/{chave}.mp3"
            self._cache[frase] = path
            if not os.path.exists(path):
                tarefas.append(self._sintetizar(frase, path))
        if tarefas:
            await asyncio.gather(*tarefas)

    def pre_cache(self) -> None:
        """Chamada síncrona para pré-gerar todos os áudios do cache."""
        if TTS_DISPONIVEL:
            asyncio.run(self._pre_cache_async())

    # ── Reprodução ──────────────────────────────────────────────

    def _reproduzir(self, path: str) -> None:
        """Reproduz um arquivo MP3 e aguarda o fim antes de retornar."""
        if not PYGAME_DISPONIVEL:
            return
        try:
            with self._lock:
                pygame.mixer.music.load(path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.wait(50)
        except Exception as e:
            print(f"  [VOZ] Erro na reprodução: {e}")

    def falar(self, texto: str) -> None:
        """
        Fala um texto qualquer.
        - Se o texto estiver em cache, usa o arquivo salvo.
        - Caso contrário, sintetiza em arquivo temporário e descarta após uso.
        """
        if not TTS_DISPONIVEL or not PYGAME_DISPONIVEL:
            return

        # Tenta usar cache
        if texto in self._cache and os.path.exists(self._cache[texto]):
            self._reproduzir(self._cache[texto])
            return

        # Geração temporária para frases dinâmicas
        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            asyncio.run(self._sintetizar(texto, path))
            self._reproduzir(path)
        except Exception as e:
            print(f"  [VOZ] Erro TTS: {e}")
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def falar_cache(self, chave: str) -> None:
        """Fala uma frase pré-definida pelo nome da chave em FRASES_CACHE."""
        frase = FRASES_CACHE.get(chave, "")
        if frase:
            self.falar(frase)


# ══════════════════════════════════════════════════════════════
#  OUVIDOR DE VOZ (STT — Speech-to-Text)
# ══════════════════════════════════════════════════════════════

class OuvidorVoz:
    """
    Captura fala do microfone e converte para texto via Google Speech API.

    Parâmetros ajustados para evitar corte prematuro:
    - pause_threshold = 1.2s  → aguarda silêncio mais longo antes de encerrar
    - phrase_time_limit = 30s → permite frases longas sem corte forçado
    - dynamic_energy_threshold = True → ajusta automaticamente ao ruído ambiente
    """

    def __init__(self):
        self.rec: sr.Recognizer | None = None
        self.mic: sr.Microphone | None = None

        if not STT_DISPONIVEL:
            return
        try:
            self.rec = sr.Recognizer()
            # CORREÇÃO: pause_threshold mais alto evita corte no meio da frase
            self.rec.pause_threshold        = 1.2   # era 0.6 — muito curto
            self.rec.dynamic_energy_threshold = True
            self.rec.energy_threshold       = 300   # sensibilidade inicial

            self.mic = sr.Microphone()
            print("  [STT] Calibrando microfone (aguarde ~2s)...")
            with self.mic as fonte:
                self.rec.adjust_for_ambient_noise(fonte, duration=2)
            print("  [STT] Microfone pronto.\n")

        except Exception as e:
            print(f"  [STT] Falha na inicialização: {e}")
            self.rec = None
            self.mic = None

    def ouvir(self, timeout: int = 8) -> str | None:
        """
        Escuta o microfone e retorna o texto reconhecido, ou None se falhar.

        Args:
            timeout: Segundos aguardando o início da fala antes de desistir.

        Returns:
            Texto reconhecido em português, ou None em caso de falha/silêncio.
        """
        if not self.rec or not self.mic:
            return None
        try:
            with self.mic as fonte:
                # Reajusta ao ruído ambiente a cada captura
                self.rec.adjust_for_ambient_noise(fonte, duration=0.3)
                audio = self.rec.listen(
                    fonte,
                    timeout=timeout,
                    phrase_time_limit=30,   # CORREÇÃO: era 12s — agora 30s
                )
            return self.rec.recognize_google(audio, language="pt-BR")

        except sr.WaitTimeoutError:
            return None   # ninguém falou dentro do timeout
        except sr.UnknownValueError:
            return None   # fala não reconhecida
        except Exception as e:
            print(f"  [STT] Erro inesperado: {e}")
            return None


# ── Instâncias globais ─────────────────────────────────────────
motor_voz = MotoVoz()
ouvidor   = OuvidorVoz()


# ══════════════════════════════════════════════════════════════
#  UTILITÁRIOS
# ══════════════════════════════════════════════════════════════

def salvar_log(msg: str) -> None:
    """Grava mensagem no arquivo de log com timestamp e exibe no console."""
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open("logs/portaria.log", "a", encoding="utf-8") as f:
        f.write(f"[{agora}] {msg}\n")
    print(f"  LOG » {msg}")


def extrair_json(texto: str) -> dict | None:
    """
    Extrai e parseia o primeiro objeto JSON encontrado em uma string.

    Remove marcadores de markdown (```json) antes de tentar o parse.
    Retorna None se não encontrar JSON válido.
    """
    texto = texto.replace("```json", "").replace("```", "").strip()
    inicio = texto.find("{")
    fim    = texto.rfind("}") + 1
    if inicio == -1 or fim == 0:
        return None
    try:
        return json.loads(texto[inicio:fim])
    except json.JSONDecodeError:
        return None


def emitir(texto: str, modo: str) -> None:
    """Exibe a mensagem do totem no console e, se em modo voz, fala o texto."""
    print(f"\n  Totem: {texto}\n")
    if modo == "voz":
        motor_voz.falar(texto)


def obter_entrada(modo: str) -> str | None:
    """
    Obtém a entrada do visitante via voz ou teclado conforme o modo.

    Em modo voz:
    - Fica em escuta silenciosa (sem anunciar "pode falar").
    - Se não captar nada, cai automaticamente para entrada de texto.

    Returns:
        Texto digitado/falado, ou None se entrada vazia.
    """
    if modo == "voz":
        # CORREÇÃO: não anuncia "ouvindo" — escuta silenciosamente
        print("  [ouvindo...]")
        fala = ouvidor.ouvir()
        if fala:
            print(f"  Você (voz): {fala}")
            return fala
        # Fallback silencioso para texto se STT falhar
        motor_voz.falar_cache("nao_entendi")
        print("  [STT] Não captei. Digite:")
        texto = input("  Você (texto): ").strip()
        return texto or None

    texto = input("  Você: ").strip()
    return texto or None


# ══════════════════════════════════════════════════════════════
#  INTEGRAÇÃO COM O MODELO LLM
# ══════════════════════════════════════════════════════════════

def chamar_modelo(historico: list[dict]) -> str:
    """
    Envia o histórico de conversa ao modelo Ollama e retorna a resposta completa.

    Usa streaming para exibir progresso em tempo real (pontos no console).
    O sistema injeta o PROMPT_SISTEMA em cada chamada para manter o contexto.

    Args:
        historico: Lista de mensagens no formato [{"role": ..., "content": ...}].

    Returns:
        String com a resposta completa do modelo (esperado: JSON válido).
    """
    if not OLLAMA_DISPONIVEL:
        return '{"status": "coletando", "mensagem": "Erro: ollama não instalado."}'

    buffer = ""
    print("  [modelo] ", end="", flush=True)
    try:
        for chunk in ollama.chat(
            model=MODELO,
            messages=[{"role": "system", "content": PROMPT_SISTEMA}, *historico],
            stream=True,
        ):
            token  = chunk["message"]["content"]
            buffer += token
            print(".", end="", flush=True)
        print()
    except Exception as e:
        print(f"\n  [ERRO modelo] {e}")
        salvar_log(f"ERRO MODELO: {e}")
    return buffer


# ══════════════════════════════════════════════════════════════
#  MOCKS — INTEGRAÇÃO eCondos
#  (substitua pelo SDK real em produção)
# ══════════════════════════════════════════════════════════════

def verificar_econdos(nome: str, sala: str, torre: str) -> bool:
    """
    Consulta o eCondos para verificar se o visitante já tem cadastro ativo.

    Args:
        nome:  Nome completo do visitante.
        sala:  Número da sala de destino.
        torre: Nome da torre de destino.

    Returns:
        True se cadastro encontrado e válido, False caso contrário.
    """
    print(f"  [eCondos] Consultando: {nome} | Sala {sala} | Torre {torre}")
    # TODO: substituir por chamada real à API eCondos
    return False


def criar_cadastro_econdos(dados: dict, motivo: str) -> bool:
    """
    Cria um cadastro temporário de visitante no eCondos.

    O acesso tem validade de VALIDADE_DIAS dias e o visitante é
    adicionado ao grupo GRUPO_ACESSO_VISITANTE.

    Args:
        dados:  Dicionário com nome, torre, sala.
        motivo: Texto explicando o motivo da criação (ex: quem autorizou).

    Returns:
        True se criado com sucesso, False em caso de erro.
    """
    hoje      = datetime.now()
    validade  = hoje + timedelta(days=VALIDADE_DIAS)
    cpf       = dados.get("cpf", "N/D")

    print(
        f"  [eCondos] Cadastro: {dados['nome']} | CPF {cpf} | "
        f"Torre {dados['torre']} | Sala {dados['sala']}"
    )
    salvar_log(
        f"CADASTRO CRIADO | {dados['nome']} | CPF {cpf} | "
        f"Sala {dados['sala']} | Torre {dados['torre']} | "
        f"Grupo: {GRUPO_ACESSO_VISITANTE} | "
        f"Validade: {hoje:%d/%m/%Y} a {validade:%d/%m/%Y} | Motivo: {motivo}"
    )
    # TODO: substituir por chamada real à API eCondos
    return True


def ligar_ramal(sala: str, torre: str) -> None:
    """Aciona o ramal da sala para que o responsável autorize o acesso."""
    print(f"\n  [RAMAL] Ligando para Torre {torre} | Sala {sala}...")
    salvar_log(f"RAMAL ACIONADO: Sala {sala} | Torre {torre}")
    # TODO: integrar com sistema de ramais do condomínio


def aguardar_resposta_morador() -> bool:
    """
    Aguarda a confirmação manual do porteiro/morador (simulação).

    Returns:
        True se autorizado, False se negado.
    """
    while True:
        resposta = input("  [SIMULAÇÃO] Morador autorizou? (s/n): ").strip().lower()
        if resposta in ("s", "sim"):
            return True
        if resposta in ("n", "nao", "não"):
            return False
        print("  Digite 's' para sim ou 'n' para não.")


# ══════════════════════════════════════════════════════════════
#  FLUXO DE ACESSO
# ══════════════════════════════════════════════════════════════

def processar_acesso(dados: dict, modo: str) -> None:
    """
    Executa o fluxo completo de liberação de acesso após a coleta de dados.

    Ordem de tentativas:
    1. Verifica cadastro existente no eCondos → libera direto se encontrar.
    2. Liga para o ramal da sala.
    3. Aguarda autorização manual do morador/responsável.
    4. Cria cadastro temporário e libera, ou nega o acesso.

    Args:
        dados: Dicionário com nome, cpf, torre, sala.
        modo:  "voz" ou "texto".
    """
    nome  = dados.get("nome")
    sala  = dados.get("sala")
    torre = dados.get("torre")

    # Caminho 1: cadastro existente
    if verificar_econdos(nome, sala, torre):
        emitir(f"Acesso liberado! Bem-vindo, {nome}. Sala {sala}, torre {torre}.", modo)
        salvar_log(f"ACESSO LIBERADO (cadastro existente): {nome} | Sala {sala} | Torre {torre}")
        return

    # Caminho 2: acionar ramal e aguardar autorização
    emitir(FRASES_CACHE["ramal"], modo)
    ligar_ramal(sala, torre)

    if aguardar_resposta_morador():
        criado = criar_cadastro_econdos(
            dados,
            motivo=f"Autorizado por morador — {datetime.now():%d/%m/%Y %H:%M}",
        )
        if criado:
            emitir(f"Tudo certo! Acesso autorizado. Bem-vindo, {nome}!", modo)
            salvar_log(f"ACESSO LIBERADO (autorizado): {nome} | Sala {sala} | Torre {torre}")
        else:
            emitir("Erro ao criar cadastro. Por favor, chame a portaria.", modo)
    else:
        emitir(FRASES_CACHE["acesso_negado"], modo)
        salvar_log(f"ACESSO NEGADO: {nome} | Sala {sala} | Torre {torre}")


# ══════════════════════════════════════════════════════════════
#  LOOP PRINCIPAL DE ATENDIMENTO
# ══════════════════════════════════════════════════════════════

def atender_visitante(modo: str) -> None:
    """
    Conduz um atendimento completo do zero até a decisão de acesso.

    O loop conversa com o modelo LLM, que coleta os dados do visitante
    campo a campo (nome → torre → sala). Quando o modelo retorna
    status "completo", o fluxo de acesso é acionado.

    Args:
        modo: "voz" ou "texto".
    """
    historico:       list[dict] = []
    dados_coletados: dict       = {}

    print("\n" + "─" * 52)
    print(f"  Novo atendimento | {'VOZ' if modo == 'voz' else 'TEXTO'}")
    print("─" * 52)

    # Saudação inicial
    emitir(FRASES_CACHE["abertura"], modo)

    while True:
        # 1. Captura entrada do visitante
        entrada = obter_entrada(modo)
        if not entrada:
            # Sem entrada: pede para repetir e continua
            motor_voz.falar_cache("nao_entendi") if modo == "voz" else None
            continue

        salvar_log(f"VISITANTE: {entrada}")
        historico.append({"role": "user", "content": entrada})

        # 2. Enquanto o modelo processa, fala "aguarde" em paralelo (só no modo voz)
        if modo == "voz":
            threading.Thread(
                target=motor_voz.falar_cache,
                args=("aguarde",),
                daemon=True,
            ).start()

        # 3. Chama o modelo e extrai JSON
        conteudo = chamar_modelo(historico)
        dados    = extrair_json(conteudo)

        # 4. Falha no parse do JSON — exibe bruto e continua
        if dados is None:
            emitir(conteudo, modo)
            salvar_log(f"ERRO JSON: {conteudo[:120]}")
            historico.append({"role": "assistant", "content": conteudo})
            continue

        # 5. Acumula dados coletados até agora
        historico.append({
            "role":    "assistant",
            "content": json.dumps(dados, ensure_ascii=False),
        })
        for campo in ("nome", "cpf", "torre", "sala"):
            if dados.get(campo):
                dados_coletados[campo] = dados[campo]

        # 6. Fala/exibe a mensagem do totem ao visitante
        if mensagem := dados.get("mensagem", ""):
            emitir(mensagem, modo)

        # 7. Verifica se coleta foi concluída
        if dados.get("status") == "completo":
            salvar_log(f"DADOS COMPLETOS: {dados_coletados}")
            processar_acesso(dados_coletados, modo)
            break


# ══════════════════════════════════════════════════════════════
#  MENU DE SELEÇÃO DE MODO
# ══════════════════════════════════════════════════════════════

def escolher_modo() -> str:
    """
    Exibe menu interativo e retorna o modo escolhido ("voz" ou "texto").

    Verifica se todos os componentes de áudio estão disponíveis antes
    de permitir a seleção do modo voz.
    """
    voz_disponivel = (
        TTS_DISPONIVEL
        and PYGAME_DISPONIVEL
        and STT_DISPONIVEL
        and bool(ouvidor.rec)
    )

    print("\n┌──────────────────────────────────────┐")
    print("│     Como você quer ser atendido?     │")
    print("├──────────────────────────────────────┤")
    print("│  [T]  Texto  — digitando             │")
    print(f"│  [V]  Voz    — falando e ouvindo {'✓' if voz_disponivel else '✗'}  │")
    print("└──────────────────────────────────────┘")

    if not voz_disponivel:
        faltando = []
        if not TTS_DISPONIVEL:    faltando.append("edge-tts")
        if not PYGAME_DISPONIVEL: faltando.append("pygame")
        if not STT_DISPONIVEL:    faltando.append("SpeechRecognition pyaudio")
        if faltando:
            print(f"\n  Para ativar voz:  pip install {' '.join(faltando)}")

    while True:
        opcao = input("\n  Escolha [T/V]: ").strip().upper()
        if opcao == "T":
            return "texto"
        if opcao == "V":
            if voz_disponivel:
                return "voz"
            print("  Componentes de voz indisponíveis. Usando texto.")
            return "texto"
        print("  Opção inválida. Digite T ou V.")


# ══════════════════════════════════════════════════════════════
#  PONTO DE ENTRADA
# ══════════════════════════════════════════════════════════════

def main() -> None:
    """
    Inicializa o sistema e entra no loop principal de atendimentos.

    Fluxo:
    1. Exibe banner e lista de torres.
    2. Pré-gera áudios do cache em thread paralela.
    3. Usuário escolhe o modo de interação.
    4. Loop de atendimentos até o operador digitar Q.
    """
    print("\n══════════════════════════════════════")
    print("  PRAÇA CAPITAL — PORTARIA INTELIGENTE")
    print(f"  Modelo: {MODELO}")
    print(f"  Torres: {', '.join(TORRES)}")
    print("══════════════════════════════════════")

    # Pré-geração de cache de áudio em background
    if TTS_DISPONIVEL:
        print("  [VOZ] Pré-gerando áudios em background...")
        threading.Thread(target=motor_voz.pre_cache, daemon=True).start()

    modo = escolher_modo()
    print(f"\n  Modo selecionado: {'VOZ' if modo == 'voz' else 'TEXTO'}\n")

    # Loop principal: um atendimento por vez
    while True:
        atender_visitante(modo)
        print()
        cmd = input(
            "  Próximo atendimento? (Enter = continuar | M = mudar modo | Q = sair): "
        ).strip().upper()

        if cmd == "Q":
            print("\n  Sistema encerrado. Até logo!\n")
            break
        if cmd == "M":
            modo = escolher_modo()
            print(f"\n  Modo alterado para: {'VOZ' if modo == 'voz' else 'TEXTO'}\n")


if __name__ == "__main__":
    main()