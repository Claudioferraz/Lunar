import ollama
import json
import os
import sys
import threading
from datetime import datetime, timedelta

# ── Dependências de voz ────────────────────────────────────────
try:
    import pyttsx3
    TTS_DISPONIVEL = True
except ImportError:
    TTS_DISPONIVEL = False

try:
    import speech_recognition as sr
    STT_DISPONIVEL = True
except ImportError:
    STT_DISPONIVEL = False

os.makedirs("logs", exist_ok=True)

MODELO = "gemma2:2b"
TORRES = ["Nova York", "Paris", "Toronto", "São Paulo"]

GRUPO_ACESSO_VISITANTE = "Visitantes"
VALIDADE_DIAS = 1

PROMPT_SISTEMA = f"""
Você é o Totem de Autoatendimento do Praça Capital, um condomínio empresarial.
As torres disponíveis são: {', '.join(TORRES)}.

SUAS REGRAS:
- Seja cordial, objetivo e profissional, como uma porteira real.
- Colete EXATAMENTE: nome completo, RG (documento de identidade, NÃO CPF) e número da sala.
- Se o visitante fornecer CPF em vez de RG, explique que precisa do RG (carteira de identidade).
- Identifique a torre correta (aceite variações como "nova york" ou "torre nova york").
- Se faltar alguma informação, peça apenas o que falta.
- Quando tiver nome, RG válido, torre e sala, confirme os dados e coloque status "completo".

RESPONDA SEMPRE E SOMENTE com JSON válido, sem texto antes ou depois, sem markdown.

FORMATO OBRIGATÓRIO:
{{
  "nome": "string ou null",
  "rg": "string ou null",
  "torre": "string ou null",
  "sala": "string ou null",
  "status": "coletando ou completo",
  "mensagem": "Sua resposta curta e cordial para o visitante"
}}
""".strip()


# ── Motor de voz ───────────────────────────────────────────────

class MotoDeVoz:
    def __init__(self):
        self.engine = None
        self.reconhecedor = None
        self.microfone = None
        self._inicializar()

    def _inicializar(self):
        if TTS_DISPONIVEL:
            try:
                self.engine = pyttsx3.init()
                # Tenta usar voz em português
                vozes = self.engine.getProperty('voices')
                for voz in vozes:
                    if 'pt' in voz.id.lower() or 'brazil' in voz.id.lower() or 'portuguese' in voz.name.lower():
                        self.engine.setProperty('voice', voz.id)
                        break
                self.engine.setProperty('rate', 160)   # velocidade
                self.engine.setProperty('volume', 0.9)
            except Exception as e:
                print(f"  [VOZ] Aviso: TTS não iniciou — {e}")
                self.engine = None

        if STT_DISPONIVEL:
            try:
                self.reconhecedor = sr.Recognizer()
                self.microfone = sr.Microphone()
                # Calibra ruído ambiente uma vez
                print("  [VOZ] Calibrando microfone...")
                with self.microfone as fonte:
                    self.reconhecedor.adjust_for_ambient_noise(fonte, duration=1)
                print("  [VOZ] Microfone pronto.")
            except Exception as e:
                print(f"  [VOZ] Aviso: STT não iniciou — {e}")
                self.reconhecedor = None
                self.microfone = None

    def falar(self, texto: str):
        """Fala o texto em voz alta."""
        if self.engine:
            try:
                self.engine.say(texto)
                self.engine.runAndWait()
            except Exception as e:
                print(f"  [VOZ] Erro ao falar: {e}")
        else:
            # Fallback: só imprime
            print(f"  [TTS indisponível] {texto}")

    def ouvir(self, timeout: int = 8) -> str | None:
        """Ouve o microfone e retorna o texto reconhecido."""
        if not self.reconhecedor or not self.microfone:
            return None
        try:
            print("  [Ouvindo...] Fale agora.")
            with self.microfone as fonte:
                audio = self.reconhecedor.listen(fonte, timeout=timeout, phrase_time_limit=15)
            texto = self.reconhecedor.recognize_google(audio, language="pt-BR")
            print(f"  [STT] Entendido: {texto}")
            return texto
        except sr.WaitTimeoutError:
            print("  [STT] Tempo esgotado — nenhuma fala detectada.")
            return None
        except sr.UnknownValueError:
            print("  [STT] Não entendi. Tente novamente.")
            return None
        except Exception as e:
            print(f"  [STT] Erro: {e}")
            return None


# ── Instância global do motor de voz ──────────────────────────
motor_voz = MotoDeVoz()


# ── Utilitários ────────────────────────────────────────────────

def salvar_log(mensagem: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open("logs/portaria.log", "a", encoding="utf-8") as f:
        f.write(f"[{agora}] {mensagem}\n")
    print(f"  LOG » {mensagem}")


def extrair_json(texto: str) -> dict | None:
    texto = texto.replace("```json", "").replace("```", "").strip()
    inicio = texto.find("{")
    fim = texto.rfind("}") + 1
    if inicio == -1 or fim == 0:
        return None
    try:
        return json.loads(texto[inicio:fim])
    except json.JSONDecodeError:
        return None


def imprimir_banner():
    print("\n══════════════════════════════════════")
    print("  PRAÇA CAPITAL — PORTARIA INTELIGENTE")
    print(f"  Torres: {', '.join(TORRES)}")
    print("══════════════════════════════════════")


# ── Menu de escolha de modo ────────────────────────────────────

def escolher_modo() -> str:
    """
    Exibe menu para o usuário escolher entre:
      T = Texto (digitando)
      V = Voz  (falando e ouvindo)
    Retorna 'texto' ou 'voz'.
    """
    print("\n┌──────────────────────────────────────┐")
    print("│     Como você quer ser atendido?     │")
    print("├──────────────────────────────────────┤")
    print("│  [T]  Texto  — digitando              │")
    print("│  [V]  Voz    — falando e ouvindo      │")
    print("└──────────────────────────────────────┘")

    voz_ok = TTS_DISPONIVEL and STT_DISPONIVEL and motor_voz.engine and motor_voz.reconhecedor

    if not voz_ok:
        motivos = []
        if not TTS_DISPONIVEL:
            motivos.append("pyttsx3 não instalado")
        elif not motor_voz.engine:
            motivos.append("TTS falhou ao iniciar")
        if not STT_DISPONIVEL:
            motivos.append("SpeechRecognition não instalado")
        elif not motor_voz.reconhecedor:
            motivos.append("microfone não detectado")
        print(f"\n  ⚠  Modo voz indisponível: {', '.join(motivos)}.")
        print("     Instale:  pip install pyttsx3 SpeechRecognition pyaudio\n")

    while True:
        opcao = input("  Escolha [T/V]: ").strip().upper()
        if opcao == "T":
            return "texto"
        if opcao == "V":
            if voz_ok:
                return "voz"
            else:
                print("  Modo voz não disponível. Usando texto.")
                return "texto"
        print("  Digite T para texto ou V para voz.")


# ── Entrada do usuário (texto ou voz) ─────────────────────────

def obter_entrada(modo: str) -> str | None:
    """Lê entrada do usuário via teclado ou microfone."""
    if modo == "voz":
        fala = motor_voz.ouvir()
        if fala:
            return fala
        # Fallback: pede para digitar se não ouviu
        print("  Não captei sua fala. Digite sua mensagem:")
        return input("  Você (texto): ").strip() or None
    else:
        entrada = input("  Você: ").strip()
        return entrada if entrada else None


# ── Saída do sistema (texto ou voz) ───────────────────────────

def emitir_resposta(mensagem: str, modo: str):
    """Exibe e/ou fala a resposta do totem."""
    print(f"\n  Totem: {mensagem}\n")
    if modo == "voz":
        motor_voz.falar(mensagem)


# ── MOCKS do eCondos ───────────────────────────────────────────

def verificar_econdos(nome: str, sala: str, torre: str) -> bool:
    print(f"  [eCondos] Consultando cadastro: {nome} | Sala {sala} | Torre {torre}")
    return False


def criar_cadastro_econdos(dados: dict, motivo: str) -> bool:
    hoje = datetime.now()
    validade = hoje + timedelta(days=VALIDADE_DIAS)
    print(f"  [eCondos] Criando cadastro...")
    print(f"           Nome:       {dados['nome']}")
    print(f"           RG:         {dados['rg']}")
    print(f"           Torre/Sala: Torre {dados['torre']} | Sala {dados['sala']}")
    print(f"           Grupo:      {GRUPO_ACESSO_VISITANTE}")
    print(f"           Validade:   {hoje.strftime('%d/%m/%Y')} até {validade.strftime('%d/%m/%Y')}")
    salvar_log(
        f"CADASTRO CRIADO | {dados['nome']} | RG {dados['rg']} | "
        f"Sala {dados['sala']} | Torre {dados['torre']} | "
        f"Grupo: {GRUPO_ACESSO_VISITANTE} | "
        f"Validade: {hoje.strftime('%d/%m/%Y')} a {validade.strftime('%d/%m/%Y')} | "
        f"Motivo: {motivo}"
    )
    return True


def ligar_ramal(sala: str, torre: str):
    print(f"\n  [RAMAL] Discando Torre {torre} | Sala {sala}...")
    salvar_log(f"RAMAL ACIONADO: Sala {sala} | Torre {torre}")


def aguardar_resposta_morador() -> bool:
    print("  [RAMAL] Aguardando resposta do morador...")
    print()
    while True:
        resposta = input("  [SIMULAÇÃO] Morador autorizou? (s = sim / n = não): ").strip().lower()
        if resposta in ("s", "sim"):
            return True
        if resposta in ("n", "nao", "não"):
            return False
        print("  Digite 's' para sim ou 'n' para não.")


# ── Fluxo de acesso ────────────────────────────────────────────

def processar_acesso(dados: dict, modo: str):
    nome  = dados.get("nome")
    sala  = dados.get("sala")
    torre = dados.get("torre")
    print()
    tem_cadastro = verificar_econdos(nome, sala, torre)

    if tem_cadastro:
        msg = f"Acesso liberado! Bem-vindo, {nome}. Pode seguir para a sala {sala} na torre {torre}."
        print("\n  ✅ SISTEMA: Cadastro encontrado — acesso liberado!")
        emitir_resposta(msg, modo)
        salvar_log(f"ACESSO LIBERADO (cadastro existente): {nome} | Sala {sala} | Torre {torre}")
    else:
        msg_espera = f"Visitante não encontrado no sistema. Vou acionar o ramal da sala {sala} para autorização."
        print("\n  ⚠️  SISTEMA: Visitante não encontrado no eCondos.")
        emitir_resposta(msg_espera, modo)
        ligar_ramal(sala, torre)
        morador_autorizou = aguardar_resposta_morador()

        if morador_autorizou:
            criado = criar_cadastro_econdos(
                dados,
                motivo=f"Autorizado por morador via ramal — {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            )
            if criado:
                msg_ok = f"Ótimo! Acesso autorizado e cadastro criado. Bem-vindo, {nome}!"
                print("\n  ✅ SISTEMA: Cadastro criado e acesso liberado!")
                emitir_resposta(msg_ok, modo)
                salvar_log(f"ACESSO LIBERADO (autorizado por morador): {nome} | Sala {sala} | Torre {torre}")
            else:
                msg_erro = "Houve um erro ao criar seu cadastro. Por favor, chame a portaria."
                print("\n  ❌ SISTEMA: Erro ao criar cadastro no eCondos.")
                emitir_resposta(msg_erro, modo)
                salvar_log(f"ERRO AO CRIAR CADASTRO: {nome}")
        else:
            msg_negado = "Infelizmente o acesso não foi autorizado. Entre em contato com quem você vai visitar."
            print("\n  ❌ SISTEMA: Morador não autorizou a entrada.")
            emitir_resposta(msg_negado, modo)
            salvar_log(f"ACESSO NEGADO (morador recusou): {nome} | Sala {sala} | Torre {torre}")


# ── Atendimento de um visitante ────────────────────────────────

def atender_visitante(modo: str):
    historico = []
    dados_coletados = {}

    print("\n" + "─" * 50)
    print(f"  TOTEM — Novo atendimento | Modo: {'VOZ' if modo == 'voz' else 'TEXTO'}")
    print("─" * 50)

    abertura = "Olá! Bem-vindo ao Praça Capital. Para qual torre você está se dirigindo?"
    emitir_resposta(abertura, modo)

    while True:
        fala = obter_entrada(modo)
        if not fala:
            continue

        salvar_log(f"VISITANTE: {fala}")
        historico.append({"role": "user", "content": fala})

        try:
            response = ollama.chat(
                model=MODELO,
                messages=[
                    {"role": "system", "content": PROMPT_SISTEMA},
                    *historico
                ]
            )
            conteudo_bruto = response["message"]["content"]
        except Exception as e:
            print(f"\n  [ERRO] Falha com o modelo: {e}")
            salvar_log(f"ERRO MODELO: {e}")
            continue

        dados = extrair_json(conteudo_bruto)

        if dados is None:
            emitir_resposta(conteudo_bruto, modo)
            salvar_log(f"ERRO JSON: {conteudo_bruto[:120]}")
            historico.append({"role": "assistant", "content": conteudo_bruto})
            continue

        historico.append({"role": "assistant", "content": json.dumps(dados, ensure_ascii=False)})

        for campo in ["nome", "rg", "torre", "sala"]:
            if dados.get(campo):
                dados_coletados[campo] = dados[campo]

        mensagem = dados.get("mensagem")
        if mensagem:
            emitir_resposta(mensagem, modo)

        if dados.get("status") == "completo":
            salvar_log(f"DADOS COMPLETOS: {dados_coletados}")
            processar_acesso(dados_coletados, modo)
            break


# ── Loop principal ─────────────────────────────────────────────

def main():
    imprimir_banner()
    modo = escolher_modo()
    print(f"\n  Modo selecionado: {'VOZ (fala + microfone)' if modo == 'voz' else 'TEXTO (teclado)'}\n")

    while True:
        atender_visitante(modo)
        print()
        cmd = input("  Próximo atendimento? (Enter = continuar  |  M = mudar modo  |  Q = sair): ").strip().upper()
        if cmd == "Q":
            print("\n  Sistema encerrado. Bom trabalho!\n")
            break
        if cmd == "M":
            modo = escolher_modo()
            print(f"\n  Modo alterado para: {'VOZ' if modo == 'voz' else 'TEXTO'}\n")


if __name__ == "__main__":
    main()