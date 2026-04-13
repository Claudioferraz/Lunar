import ollama
import json
import os
from datetime import datetime, timedelta

os.makedirs("logs", exist_ok=True)

MODELO = "gemma2:2b"
TORRES = ["Nova York", "Paris", "Toronto", "São Paulo"]

# ── Padrão fixo para visitantes (mude conforme o eCondos real) ──
GRUPO_ACESSO_VISITANTE = "Visitantes"
VALIDADE_DIAS = 1  # acesso válido só no dia da visita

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


# ── MOCKS do eCondos ───────────────────────────────────────────

def verificar_econdos(nome: str, sala: str, torre: str) -> bool:
    """
    Verifica se o visitante já tem cadastro ativo no eCondos.

    INTEGRAÇÃO REAL (futura):
        GET https://api.econdos.com.br/api/v1/occurrences/visitors
        Headers: { Authorization: Bearer <TOKEN> }
        Params:  { name: nome, room: sala, condominiumId: torre_id }
        Retorna True se encontrar registro ativo.
    """
    print(f"  [eCondos] Consultando cadastro: {nome} | Sala {sala} | Torre {torre}")
    return False  # mock: ninguém tem cadastro ainda


def criar_cadastro_econdos(dados: dict, motivo: str) -> bool:
    """
    Cria o cadastro do visitante no eCondos com grupo e validade padrão.

    INTEGRAÇÃO REAL (futura):
        POST https://api.econdos.com.br/api/v1/occurrences/visitors
        Headers: { Authorization: Bearer <TOKEN> }
        Body: {
            name:        dados['nome'],
            document:    dados['cpf'],
            room:        dados['sala'],
            tower:       dados['torre'],
            accessGroup: GRUPO_ACESSO_VISITANTE,
            validFrom:   hoje,
            validUntil:  hoje + VALIDADE_DIAS,
            notes:       motivo
        }
    """
    hoje = datetime.now()
    validade = hoje + timedelta(days=VALIDADE_DIAS)

    print(f"  [eCondos] Criando cadastro...")
    print(f"           Nome:          {dados['nome']}")
    print(f"           RG:            {dados['rg']}")
    print(f"           Torre/Sala:    Torre {dados['torre']} | Sala {dados['sala']}")
    print(f"           Grupo acesso:  {GRUPO_ACESSO_VISITANTE}")
    print(f"           Válido de:     {hoje.strftime('%d/%m/%Y')} até {validade.strftime('%d/%m/%Y')}")
    print(f"           Motivo:        {motivo}")

    salvar_log(
        f"CADASTRO CRIADO | {dados['nome']} | RG {dados['rg']} | "
        f"Sala {dados['sala']} | Torre {dados['torre']} | "
        f"Grupo: {GRUPO_ACESSO_VISITANTE} | "
        f"Validade: {hoje.strftime('%d/%m/%Y')} a {validade.strftime('%d/%m/%Y')} | "
        f"Motivo: {motivo}"
    )
    return True  # mock: sempre cria com sucesso


def ligar_ramal(sala: str, torre: str):
    """
    Aciona a ligação para o ramal da sala destino.

    INTEGRAÇÃO REAL (futura):
        POST para API VOIP/SIP do condomínio
        Body: { extension: sala, tower: torre }
    """
    print(f"\n  [RAMAL] Discando Torre {torre} | Sala {sala}...")
    salvar_log(f"RAMAL ACIONADO: Sala {sala} | Torre {torre}")


def aguardar_resposta_morador() -> bool:
    """
    Simula a espera pela resposta do morador no ramal.

    INTEGRAÇÃO REAL (futura):
        Aguardar webhook ou polling da API VOIP com o resultado
        da chamada: 'authorized' | 'denied' | 'no_answer'
    """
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

def processar_acesso(dados: dict):
    """
    Fluxo completo após coletar os dados:

    ┌─ Tem cadastro no eCondos? ─────────────────────────────────┐
    │  SIM → registra visita e libera                            │
    │  NÃO → liga no ramal → morador autoriza?                   │
    │           SIM → CRIA cadastro agora + libera               │
    │           NÃO → nega entrada + loga ocorrência             │
    └────────────────────────────────────────────────────────────┘
    """
    nome  = dados.get("nome")
    sala  = dados.get("sala")
    torre = dados.get("torre")

    print()
    tem_cadastro = verificar_econdos(nome, sala, torre)

    if tem_cadastro:
        # ── Caminho 1: visitante já cadastrado ──
        print("\n  ✅ SISTEMA: Cadastro encontrado — acesso liberado!")
        salvar_log(f"ACESSO LIBERADO (cadastro existente): {nome} | Sala {sala} | Torre {torre}")
        # Aqui você pode registrar a passagem no eCondos se a API permitir

    else:
        # ── Caminho 2: visitante sem cadastro → aciona morador ──
        print("\n  ⚠️  SISTEMA: Visitante não encontrado no eCondos.")
        ligar_ramal(sala, torre)

        morador_autorizou = aguardar_resposta_morador()

        if morador_autorizou:
            # Só cria o cadastro DEPOIS que o morador autorizou
            print()
            criado = criar_cadastro_econdos(
                dados,
                motivo=f"Autorizado por morador via ramal — {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            )

            if criado:
                print("\n  ✅ SISTEMA: Cadastro criado e acesso liberado!")
                salvar_log(f"ACESSO LIBERADO (autorizado por morador): {nome} | Sala {sala} | Torre {torre}")
            else:
                print("\n  ❌ SISTEMA: Erro ao criar cadastro no eCondos. Chame a portaria.")
                salvar_log(f"ERRO AO CRIAR CADASTRO: {nome}")

        else:
            # Morador negou
            print("\n  ❌ SISTEMA: Morador não autorizou a entrada.")
            print("  Por favor, entre em contato diretamente com quem você vai visitar.")
            salvar_log(f"ACESSO NEGADO (morador recusou): {nome} | Sala {sala} | Torre {torre}")


# ── Atendimento de um visitante ────────────────────────────────

def atender_visitante():
    historico = []
    dados_coletados = {}
    encerrado = False

    print("\n" + "─" * 50)
    print("  TOTEM PRAÇA CAPITAL — Novo atendimento")
    print("─" * 50)
    print("\n  Totem: Olá! Bem-vindo ao Praça Capital. Para qual torre você está se dirigindo?\n")

    while not encerrado:
        fala = input("  Você: ").strip()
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
            print(f"\n  Totem: {conteudo_bruto}")
            salvar_log(f"ERRO JSON: {conteudo_bruto[:120]}")
            historico.append({"role": "assistant", "content": conteudo_bruto})
            continue

        historico.append({"role": "assistant", "content": json.dumps(dados, ensure_ascii=False)})

        for campo in ["nome", "rg", "torre", "sala"]:
            if dados.get(campo):
                dados_coletados[campo] = dados[campo]

        mensagem = dados.get("mensagem")
        if mensagem:
            print(f"\n  Totem: {mensagem}\n")

        if dados.get("status") == "completo":
            salvar_log(f"DADOS COMPLETOS: {dados_coletados}")
            processar_acesso(dados_coletados)
            encerrado = True


# ── Loop principal ─────────────────────────────────────────────

def main():
    print("\n══════════════════════════════════════")
    print("  PRAÇA CAPITAL — PORTARIA INTELIGENTE")
    print(f"  Torres: {', '.join(TORRES)}")
    print("══════════════════════════════════════")

    while True:
        atender_visitante()
        print()
        cmd = input("  Próximo atendimento? (Enter = continuar  |  q = sair): ").strip().lower()
        if cmd == "q":
            print("\n  Sistema encerrado. Bom trabalho!\n")
            break


if __name__ == "__main__":
    main()