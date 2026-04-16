# pip install edge-tts pygame SpeechRecognition pyaudio

"""
Portaria Inteligente — Praça Capital v2
Melhorias:
  - edge-tts  : voz neural Microsoft (natural, sem robô)
  - asyncio   : TTS assíncrono, não trava o programa
  - streaming : resposta do ollama em tempo real
  - cache     : frases fixas pré-geradas para resposta imediata
"""

import ollama
import json
import os
import asyncio
import tempfile
import threading
from datetime import datetime, timedelta

try:
    import edge_tts
    TTS_DISPONIVEL = True
except ImportError:
    TTS_DISPONIVEL = False

try:
    import speech_recognition as sr
    STT_DISPONIVEL = True
except ImportError:
    STT_DISPONIVEL = False

try:
    import pygame
    PYGAME_DISPONIVEL = True
except ImportError:
    PYGAME_DISPONIVEL = False

os.makedirs("logs", exist_ok=True)
os.makedirs("cache_audio", exist_ok=True)

MODELO         = "gemma2:2b"
TORRES         = ["Chicago", "Tokyo", "Sidney", "Frankfurt", "Moscou", "Madri", "Londres", "Nova York", "Milão", "Roma", "São Paulo", "Paris", "Toronto"]
GRUPO_ACESSO_VISITANTE = "Visitantes"
VALIDADE_DIAS  = 1
VOZ_NEURAL     = "pt-BR-FranciscaNeural"   # troque por pt-BR-AntonioNeural para voz masculina

FRASES_CACHE = {
    "abertura":   "Olá! Bem-vindo ao Praça Capital. Para qual torre você está se dirigindo?",
    "aguarde":    "Um momento, por favor.",
    "ouvindo":    " ",
    "nao_entendi":"Não entendi bem. Pode repetir?",
    "ramal":      "Vou acionar o ramal da sala para autorização.",
    "acesso_negado": "Acesso não autorizado. Entre em contato com quem você vai visitar.",
}

PROMPT_SISTEMA = f"""
Você é o Totem de Autoatendimento do Praça Capital, um condomínio empresarial.
Torres disponíveis: {', '.join(TORRES)}.

REGRAS:
- Seja cordial, objetivo e profissional.
- Colete: nome completo, número da sala e Torre.
- Quero que pegunte coisa por coisa exemplo primeiro obtenha o nome depois o cpf depois a torre e o numero da sala
- Identifique a torre correta.
- Peça só o que falta.
- so prossiga se tiver todas as informacoes
- Respostas CURTAS (máximo 2 frases).
- Com nome, torre e sala: status "completo".

RESPONDA SOMENTE com JSON válido, sem markdown.

FORMATO:
{{
  "nome": "string ou null",
  "torre": "string ou null",
  "sala": "string ou null",
  "status": "coletando ou completo",
  "mensagem": "resposta curta e cordial"
}}
""".strip()


class MotoVoz:
    def __init__(self):
        self._cache: dict = {}
        self._lock = threading.Lock()
        if PYGAME_DISPONIVEL:
            pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)

    async def _sintetizar(self, texto: str, destino: str):
        communicate = edge_tts.Communicate(texto, VOZ_NEURAL)
        await communicate.save(destino)

    async def _pre_cache_async(self):
        tarefas = []
        for chave, frase in FRASES_CACHE.items():
            path = f"cache_audio/{chave}.mp3"
            if not os.path.exists(path):
                tarefas.append(self._sintetizar(frase, path))
            self._cache[frase] = path
        if tarefas:
            await asyncio.gather(*tarefas)

    def pre_cache(self):
        if TTS_DISPONIVEL:
            asyncio.run(self._pre_cache_async())

    def _reproduzir(self, path: str):
        if not PYGAME_DISPONIVEL:
            return
        try:
            with self._lock:
                pygame.mixer.music.load(path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.wait(50)
        except Exception as e:
            print(f"  [VOZ] Reprodução: {e}")

    def falar(self, texto: str):
        if not TTS_DISPONIVEL or not PYGAME_DISPONIVEL:
            return
        if texto in self._cache and os.path.exists(self._cache[texto]):
            self._reproduzir(self._cache[texto])
            return
        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            asyncio.run(self._sintetizar(texto, path))
            self._reproduzir(path)
        except Exception as e:
            print(f"  [VOZ] TTS: {e}")
        finally:
            try: os.unlink(path)
            except: pass

    def falar_cache(self, chave: str):
        frase = FRASES_CACHE.get(chave, "")
        if frase:
            self.falar(frase)


class OuvidorVoz:
    def __init__(self):
        self.rec = None
        self.mic = None
        if not STT_DISPONIVEL:
            return
        try:
            self.rec = sr.Recognizer()
            self.rec.pause_threshold = 0.6
            self.rec.dynamic_energy_threshold = True
            self.mic = sr.Microphone()
            print("  [STT] Calibrando microfone...")
            with self.mic as fonte:
                self.rec.adjust_for_ambient_noise(fonte, duration=1)
            print("  [STT] Microfone pronto.\n")
        except Exception as e:
            print(f"  [STT] Erro: {e}")
            self.rec = None
            self.mic = None

    def ouvir(self, timeout: int = 7) -> str | None:
        if not self.rec or not self.mic:
            return None
        try:
            with self.mic as fonte:
                audio = self.rec.listen(fonte, timeout=timeout, phrase_time_limit=12)
            return self.rec.recognize_google(audio, language="pt-BR")
        except (sr.WaitTimeoutError, sr.UnknownValueError):
            return None
        except Exception as e:
            print(f"  [STT] {e}")
            return None


motor_voz = MotoVoz()
ouvidor   = OuvidorVoz()


def salvar_log(msg: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open("logs/portaria.log", "a", encoding="utf-8") as f:
        f.write(f"[{agora}] {msg}\n")
    print(f"  LOG » {msg}")


def extrair_json(texto: str) -> dict | None:
    texto = texto.replace("```json", "").replace("```", "").strip()
    i, j = texto.find("{"), texto.rfind("}") + 1
    if i == -1 or j == 0:
        return None
    try:
        return json.loads(texto[i:j])
    except json.JSONDecodeError:
        return None


def emitir(texto: str, modo: str):
    print(f"\n  Totem: {texto}\n")
    if modo == "voz":
        motor_voz.falar(texto)


def obter_entrada(modo: str) -> str | None:
    if modo == "voz":
        motor_voz.falar_cache("ouvindo")
        fala = ouvidor.ouvir()
        if fala:
            print(f"  Você (voz): {fala}")
            return fala
        motor_voz.falar_cache("nao_entendi")
        print("  [STT] Não captei. Digite:")
        texto = input("  Você (texto): ").strip()
        return texto or None
    texto = input("  Você: ").strip()
    return texto or None


def chamar_modelo(historico: list) -> str:
    """Streaming para resposta mais rápida — tokens chegam em tempo real."""
    buffer = ""
    print("  [modelo] ", end="", flush=True)
    try:
        for chunk in ollama.chat(
            model=MODELO,
            messages=[{"role": "system", "content": PROMPT_SISTEMA}, *historico],
            stream=True,
        ):
            token = chunk["message"]["content"]
            buffer += token
            print(".", end="", flush=True)
        print()
    except Exception as e:
        print(f"\n  [ERRO] {e}")
        salvar_log(f"ERRO MODELO: {e}")
    return buffer


# ── MOCKS eCondos ──────────────────────────────────────────────

def verificar_econdos(nome, sala, torre) -> bool:
    print(f"  [eCondos] Consultando: {nome} | Sala {sala} | Torre {torre}")
    return False


def criar_cadastro_econdos(dados: dict, motivo: str) -> bool:
    hoje = datetime.now()
    val  = hoje + timedelta(days=VALIDADE_DIAS)
    print(f"  [eCondos] Cadastro: {dados['nome']} | RG {dados['rg']} | T{dados['torre']} S{dados['sala']}")
    salvar_log(
        f"CADASTRO CRIADO | {dados['nome']} | RG {dados['rg']} | "
        f"Sala {dados['sala']} | Torre {dados['torre']} | Grupo: {GRUPO_ACESSO_VISITANTE} | "
        f"Validade: {hoje:%d/%m/%Y} a {val:%d/%m/%Y} | Motivo: {motivo}"
    )
    return True


def ligar_ramal(sala, torre):
    print(f"\n  [RAMAL] Torre {torre} | Sala {sala}...")
    salvar_log(f"RAMAL ACIONADO: Sala {sala} | Torre {torre}")


def aguardar_resposta_morador() -> bool:
    while True:
        r = input("  [SIMULAÇÃO] Morador autorizou? (s/n): ").strip().lower()
        if r in ("s", "sim"): return True
        if r in ("n", "nao", "não"): return False


# ── Fluxo de acesso ────────────────────────────────────────────

def processar_acesso(dados: dict, modo: str):
    nome, sala, torre = dados.get("nome"), dados.get("sala"), dados.get("torre")

    if verificar_econdos(nome, sala, torre):
        emitir(f"Acesso liberado! Bem-vindo, {nome}. Sala {sala}, torre {torre}.", modo)
        salvar_log(f"ACESSO LIBERADO (cadastro existente): {nome} | Sala {sala} | Torre {torre}")
        return

    emitir(FRASES_CACHE["ramal"], modo)
    ligar_ramal(sala, torre)

    if aguardar_resposta_morador():
        criado = criar_cadastro_econdos(
            dados,
            motivo=f"Autorizado por morador — {datetime.now():%d/%m/%Y %H:%M}"
        )
        if criado:
            emitir(f"Tudo certo! Acesso autorizado. Bem-vindo, {nome}!", modo)
            salvar_log(f"ACESSO LIBERADO (autorizado): {nome} | Sala {sala} | Torre {torre}")
        else:
            emitir("Erro ao criar cadastro. Chame a portaria.", modo)
    else:
        emitir(FRASES_CACHE["acesso_negado"], modo)
        salvar_log(f"ACESSO NEGADO: {nome} | Sala {sala} | Torre {torre}")


# ── Atendimento ────────────────────────────────────────────────

def atender_visitante(modo: str):
    historico: list = []
    dados_coletados: dict = {}

    print("\n" + "─" * 52)
    print(f"  Novo atendimento | {'VOZ' if modo == 'voz' else 'TEXTO'}")
    print("─" * 52)
    emitir(FRASES_CACHE["abertura"], modo)

    while True:
        entrada = obter_entrada(modo)
        if not entrada:
            continue

        salvar_log(f"VISITANTE: {entrada}")
        historico.append({"role": "user", "content": entrada})

        # Fala "aguarde" em paralelo enquanto modelo processa
        if modo == "voz":
            threading.Thread(target=motor_voz.falar_cache, args=("aguarde",), daemon=True).start()

        conteudo = chamar_modelo(historico)
        dados    = extrair_json(conteudo)

        if dados is None:
            emitir(conteudo, modo)
            salvar_log(f"ERRO JSON: {conteudo[:100]}")
            historico.append({"role": "assistant", "content": conteudo})
            continue

        historico.append({"role": "assistant", "content": json.dumps(dados, ensure_ascii=False)})

        for campo in ["nome", "cpf", "torre", "sala"]:
            if dados.get(campo):
                dados_coletados[campo] = dados[campo]

        if msg := dados.get("mensagem", ""):
            emitir(msg, modo)

        if dados.get("status") == "completo":
            salvar_log(f"DADOS COMPLETOS: {dados_coletados}")
            processar_acesso(dados_coletados, modo)
            break


# ── Menu ───────────────────────────────────────────────────────

def escolher_modo() -> str:
    voz_ok = TTS_DISPONIVEL and PYGAME_DISPONIVEL and STT_DISPONIVEL and bool(ouvidor.rec)
    print("\n┌──────────────────────────────────────┐")
    print("│     Como você quer ser atendido?     │")
    print("├──────────────────────────────────────┤")
    print("│  [T]  Texto  — digitando             │")
    print(f"│  [V]  Voz    — falando e ouvindo {'✓' if voz_ok else '✗'}  │")
    print("└──────────────────────────────────────┘")
    if not voz_ok:
        faltando = []
        if not TTS_DISPONIVEL:    faltando.append("edge-tts")
        if not PYGAME_DISPONIVEL: faltando.append("pygame")
        if not STT_DISPONIVEL:    faltando.append("SpeechRecognition pyaudio")
        if faltando:
            print(f"\n  Para ativar voz:  pip install {' '.join(faltando)}")
    while True:
        op = input("\n  Escolha [T/V]: ").strip().upper()
        if op == "T": return "texto"
        if op == "V": return "voz" if voz_ok else (print("  Usando texto.") or "texto")
        print("  Digite T ou V.")


def main():
    print("\n══════════════════════════════════════")
    print("  PRAÇA CAPITAL — PORTARIA INTELIGENTE")
    print(f"  Torres: {', '.join(TORRES)}")
    print("══════════════════════════════════════")

    if TTS_DISPONIVEL:
        print("  [VOZ] Pré-gerando áudios...")
        threading.Thread(target=motor_voz.pre_cache, daemon=True).start()

    modo = escolher_modo()
    print(f"\n  Modo: {'VOZ' if modo == 'voz' else 'TEXTO'}\n")

    while True:
        atender_visitante(modo)
        print()
        cmd = input("  Próximo? (Enter=continuar | M=mudar modo | Q=sair): ").strip().upper()
        if cmd == "Q":
            print("\n  Sistema encerrado.\n")
            break
        if cmd == "M":
            modo = escolher_modo()


if __name__ == "__main__":
    main()
    """
    Portaria Inteligente — Praça Capital v2
    Melhorias:
  - edge-tts  : voz neural Microsoft (natural, sem robô)
  - asyncio   : TTS assíncrono, não trava o programa
  - streaming : resposta do ollama em tempo real
  - cache     : frases fixas pré-geradas para resposta imediata
"""

import ollama
import json
import os
import asyncio
import tempfile
import threading
from datetime import datetime, timedelta

try:
    import edge_tts
    TTS_DISPONIVEL = True
except ImportError:
    TTS_DISPONIVEL = False

try:
    import speech_recognition as sr
    STT_DISPONIVEL = True
except ImportError:
    STT_DISPONIVEL = False

try:
    import pygame
    PYGAME_DISPONIVEL = True
except ImportError:
    PYGAME_DISPONIVEL = False

os.makedirs("logs", exist_ok=True)
os.makedirs("cache_audio", exist_ok=True)

MODELO         = "gemma2:2b"
TORRES         = ["Chicago", "Tokyo", "Sidney", "Frankfurt", "Moscou", "Madri", "Londres", "Nova York", "Milão", "Roma", "São Paulo", "Paris", "Toronto"]
GRUPO_ACESSO_VISITANTE = "Visitantes"
VALIDADE_DIAS  = 1
VOZ_NEURAL     = "pt-BR-FranciscaNeural"   # troque por pt-BR-AntonioNeural para voz masculina

FRASES_CACHE = {
    "abertura":   "Olá! Bem-vindo ao Praça Capital. Para qual torre você está se dirigindo?",
    "aguarde":    "Um momento, por favor.",
    "ouvindo":    " ",
    "nao_entendi":"Não entendi bem. Pode repetir?",
    "ramal":      "Vou acionar o ramal da sala para autorização.",
    "acesso_negado": "Acesso não autorizado. Entre em contato com quem você vai visitar.",
}

PROMPT_SISTEMA = f"""
Você é o Totem de Autoatendimento do Praça Capital, um condomínio empresarial.
Torres disponíveis: {', '.join(TORRES)}.

REGRAS:
- Seja cordial, objetivo e profissional.
- Colete: nome completo, número da sala e Torre.
- Quero que pegunte coisa por coisa exemplo primeiro obtenha o nome depois o cpf depois a torre e o numero da sala
- Identifique a torre correta.
- Peça só o que falta.
- so prossiga se tiver todas as informacoes
- Respostas CURTAS (máximo 2 frases).
- Com nome, torre e sala: status "completo".

RESPONDA SOMENTE com JSON válido, sem markdown.

FORMATO:
{{
  "nome": "string ou null",
  "cpf": "string ou null",
  "torre": "string ou null",
  "sala": "string ou null",
  "status": "coletando ou completo",
  "mensagem": "resposta curta e cordial"
}}
""".strip()


class MotoVoz:
    def __init__(self):
        self._cache: dict = {}
        self._lock = threading.Lock()
        if PYGAME_DISPONIVEL:
            pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)

    async def _sintetizar(self, texto: str, destino: str):
        communicate = edge_tts.Communicate(texto, VOZ_NEURAL)
        await communicate.save(destino)

    async def _pre_cache_async(self):
        tarefas = []
        for chave, frase in FRASES_CACHE.items():
            path = f"cache_audio/{chave}.mp3"
            if not os.path.exists(path):
                tarefas.append(self._sintetizar(frase, path))
            self._cache[frase] = path
        if tarefas:
            await asyncio.gather(*tarefas)

    def pre_cache(self):
        if TTS_DISPONIVEL:
            asyncio.run(self._pre_cache_async())

    def _reproduzir(self, path: str):
        if not PYGAME_DISPONIVEL:
            return
        try:
            with self._lock:
                pygame.mixer.music.load(path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.wait(50)
        except Exception as e:
            print(f"  [VOZ] Reprodução: {e}")

    def falar(self, texto: str):
        if not TTS_DISPONIVEL or not PYGAME_DISPONIVEL:
            return
        if texto in self._cache and os.path.exists(self._cache[texto]):
            self._reproduzir(self._cache[texto])
            return
        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            asyncio.run(self._sintetizar(texto, path))
            self._reproduzir(path)
        except Exception as e:
            print(f"  [VOZ] TTS: {e}")
        finally:
            try: os.unlink(path)
            except: pass

    def falar_cache(self, chave: str):
        frase = FRASES_CACHE.get(chave, "")
        if frase:
            self.falar(frase)


class OuvidorVoz:
    def __init__(self):
        self.rec = None
        self.mic = None
        if not STT_DISPONIVEL:
            return
        try:
            self.rec = sr.Recognizer()
            self.rec.pause_threshold = 0.6
            self.rec.dynamic_energy_threshold = True
            self.mic = sr.Microphone()
            print("  [STT] Calibrando microfone...")
            with self.mic as fonte:
                self.rec.adjust_for_ambient_noise(fonte, duration=1)
            print("  [STT] Microfone pronto.\n")
        except Exception as e:
            print(f"  [STT] Erro: {e}")
            self.rec = None
            self.mic = None

    def ouvir(self, timeout: int = 7) -> str | None:
        if not self.rec or not self.mic:
            return None
        try:
            with self.mic as fonte:
                audio = self.rec.listen(fonte, timeout=timeout, phrase_time_limit=12)
            return self.rec.recognize_google(audio, language="pt-BR")
        except (sr.WaitTimeoutError, sr.UnknownValueError):
            return None
        except Exception as e:
            print(f"  [STT] {e}")
            return None


motor_voz = MotoVoz()
ouvidor   = OuvidorVoz()


def salvar_log(msg: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open("logs/portaria.log", "a", encoding="utf-8") as f:
        f.write(f"[{agora}] {msg}\n")
    print(f"  LOG » {msg}")


def extrair_json(texto: str) -> dict | None:
    texto = texto.replace("```json", "").replace("```", "").strip()
    i, j = texto.find("{"), texto.rfind("}") + 1
    if i == -1 or j == 0:
        return None
    try:
        return json.loads(texto[i:j])
    except json.JSONDecodeError:
        return None


def emitir(texto: str, modo: str):
    print(f"\n  Totem: {texto}\n")
    if modo == "voz":
        motor_voz.falar(texto)


def obter_entrada(modo: str) -> str | None:
    if modo == "voz":
        motor_voz.falar_cache("ouvindo")
        fala = ouvidor.ouvir()
        if fala:
            print(f"  Você (voz): {fala}")
            return fala
        motor_voz.falar_cache("nao_entendi")
        print("  [STT] Não captei. Digite:")
        texto = input("  Você (texto): ").strip()
        return texto or None
    texto = input("  Você: ").strip()
    return texto or None


def chamar_modelo(historico: list) -> str:
    """Streaming para resposta mais rápida — tokens chegam em tempo real."""
    buffer = ""
    print("  [modelo] ", end="", flush=True)
    try:
        for chunk in ollama.chat(
            model=MODELO,
            messages=[{"role": "system", "content": PROMPT_SISTEMA}, *historico],
            stream=True,
        ):
            token = chunk["message"]["content"]
            buffer += token
            print(".", end="", flush=True)
        print()
    except Exception as e:
        print(f"\n  [ERRO] {e}")
        salvar_log(f"ERRO MODELO: {e}")
    return buffer


# ── MOCKS eCondos ──────────────────────────────────────────────

def verificar_econdos(nome, sala, torre) -> bool:
    print(f"  [eCondos] Consultando: {nome} | Sala {sala} | Torre {torre}")
    return False


def criar_cadastro_econdos(dados: dict, motivo: str) -> bool:
    hoje = datetime.now()
    val  = hoje + timedelta(days=VALIDADE_DIAS)
    print(f"  [eCondos] Cadastro: {dados['nome']} | RG {dados['rg']} | T{dados['torre']} S{dados['sala']}")
    salvar_log(
        f"CADASTRO CRIADO | {dados['nome']} | RG {dados['rg']} | "
        f"Sala {dados['sala']} | Torre {dados['torre']} | Grupo: {GRUPO_ACESSO_VISITANTE} | "
        f"Validade: {hoje:%d/%m/%Y} a {val:%d/%m/%Y} | Motivo: {motivo}"
    )
    return True


def ligar_ramal(sala, torre):
    print(f"\n  [RAMAL] Torre {torre} | Sala {sala}...")
    salvar_log(f"RAMAL ACIONADO: Sala {sala} | Torre {torre}")


def aguardar_resposta_morador() -> bool:
    while True:
        r = input("  [SIMULAÇÃO] Morador autorizou? (s/n): ").strip().lower()
        if r in ("s", "sim"): return True
        if r in ("n", "nao", "não"): return False


# ── Fluxo de acesso ────────────────────────────────────────────

def processar_acesso(dados: dict, modo: str):
    nome, sala, torre = dados.get("nome"), dados.get("sala"), dados.get("torre")

    if verificar_econdos(nome, sala, torre):
        emitir(f"Acesso liberado! Bem-vindo, {nome}. Sala {sala}, torre {torre}.", modo)
        salvar_log(f"ACESSO LIBERADO (cadastro existente): {nome} | Sala {sala} | Torre {torre}")
        return

    emitir(FRASES_CACHE["ramal"], modo)
    ligar_ramal(sala, torre)

    if aguardar_resposta_morador():
        criado = criar_cadastro_econdos(
            dados,
            motivo=f"Autorizado por morador — {datetime.now():%d/%m/%Y %H:%M}"
        )
        if criado:
            emitir(f"Tudo certo! Acesso autorizado. Bem-vindo, {nome}!", modo)
            salvar_log(f"ACESSO LIBERADO (autorizado): {nome} | Sala {sala} | Torre {torre}")
        else:
            emitir("Erro ao criar cadastro. Chame a portaria.", modo)
    else:
        emitir(FRASES_CACHE["acesso_negado"], modo)
        salvar_log(f"ACESSO NEGADO: {nome} | Sala {sala} | Torre {torre}")


# ── Atendimento ────────────────────────────────────────────────

def atender_visitante(modo: str):
    historico: list = []
    dados_coletados: dict = {}

    print("\n" + "─" * 52)
    print(f"  Novo atendimento | {'VOZ' if modo == 'voz' else 'TEXTO'}")
    print("─" * 52)
    emitir(FRASES_CACHE["abertura"], modo)

    while True:
        entrada = obter_entrada(modo)
        if not entrada:
            continue

        salvar_log(f"VISITANTE: {entrada}")
        historico.append({"role": "user", "content": entrada})

        # Fala "aguarde" em paralelo enquanto modelo processa
        if modo == "voz":
            threading.Thread(target=motor_voz.falar_cache, args=("aguarde",), daemon=True).start()

        conteudo = chamar_modelo(historico)
        dados    = extrair_json(conteudo)

        if dados is None:
            emitir(conteudo, modo)
            salvar_log(f"ERRO JSON: {conteudo[:100]}")
            historico.append({"role": "assistant", "content": conteudo})
            continue

        historico.append({"role": "assistant", "content": json.dumps(dados, ensure_ascii=False)})

        for campo in ["nome", "cpf", "torre", "sala"]:
            if dados.get(campo):
                dados_coletados[campo] = dados[campo]

        if msg := dados.get("mensagem", ""):
            emitir(msg, modo)

        if dados.get("status") == "completo":
            salvar_log(f"DADOS COMPLETOS: {dados_coletados}")
            processar_acesso(dados_coletados, modo)
            break


# ── Menu ───────────────────────────────────────────────────────

def escolher_modo() -> str:
    voz_ok = TTS_DISPONIVEL and PYGAME_DISPONIVEL and STT_DISPONIVEL and bool(ouvidor.rec)
    print("\n┌──────────────────────────────────────┐")
    print("│     Como você quer ser atendido?     │")
    print("├──────────────────────────────────────┤")
    print("│  [T]  Texto  — digitando             │")
    print(f"│  [V]  Voz    — falando e ouvindo {'✓' if voz_ok else '✗'}  │")
    print("└──────────────────────────────────────┘")
    if not voz_ok:
        faltando = []
        if not TTS_DISPONIVEL:    faltando.append("edge-tts")
        if not PYGAME_DISPONIVEL: faltando.append("pygame")
        if not STT_DISPONIVEL:    faltando.append("SpeechRecognition pyaudio")
        if faltando:
            print(f"\n  Para ativar voz:  pip install {' '.join(faltando)}")
    while True:
        op = input("\n  Escolha [T/V]: ").strip().upper()
        if op == "T": return "texto"
        if op == "V": return "voz" if voz_ok else (print("  Usando texto.") or "texto")
        print("  Digite T ou V.")


def main():
    print("\n══════════════════════════════════════")
    print("  PRAÇA CAPITAL — PORTARIA INTELIGENTE")
    print(f"  Torres: {', '.join(TORRES)}")
    print("══════════════════════════════════════")

    if TTS_DISPONIVEL:
        print("  [VOZ] Pré-gerando áudios...")
        threading.Thread(target=motor_voz.pre_cache, daemon=True).start()

    modo = escolher_modo()
    print(f"\n  Modo: {'VOZ' if modo == 'voz' else 'TEXTO'}\n")

    while True:
        atender_visitante(modo)
        print()
        cmd = input("  Próximo? (Enter=continuar | M=mudar modo | Q=sair): ").strip().upper()
        if cmd == "Q":
            print("\n  Sistema encerrado.\n")
            break
        if cmd == "M":
            modo = escolher_modo()


if __name__ == "__main__":
    main()
