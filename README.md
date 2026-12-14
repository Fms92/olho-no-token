<div align="center">

<img src="assets/olli_hero.jpg" alt="Olho No Token — Monitor flutuante de tokens de IA para Windows" width="760" />

# OLHO NO TOKEN

**Monitor flutuante de consumo de tokens de IA para Windows — 100% local, 0 tokens de IA gastos.**

[![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Fms92/olho-no-token/releases)
[![Tauri v2](https://img.shields.io/badge/Tauri%20v2-Rust-FF6B00?style=for-the-badge&logo=tauri&logoColor=white)](https://github.com/Fms92/olho-no-token)
[![License: MIT](https://img.shields.io/badge/Licen%C3%A7a-MIT-00E599?style=for-the-badge)](LICENSE)
[![Apoiar no LivePix](https://img.shields.io/badge/Apoiar%20via%20Pix-LivePix-FF6B00?style=for-the-badge&logo=pix&logoColor=white)](https://livepix.gg/olhonotoken)

[Recursos](#-recursos) · [Estados do Olli](#-estados-do-olli) · [Como Instalar](#-como-instalar) · [Roadmap](#-roadmap) · [Apoiar](#-apoie-o-projeto)

</div>

---

## ◉ O que é?

O **Olho No Token** é um HUD flutuante leve para Windows que fica sempre no topo da tela vigiando seu consumo real de tokens no **Antigravity** e **Claude Code** — sem telemetria, sem internet e **sem gastar nenhum token de LLM** para atualizar.

---

## ✨ Recursos

- **0 tokens de IA para monitorar:** lê apenas logs locais em disco com varredura direta e leitura incremental por byte-offset.
- **Detecção instantânea da conversa aberta:** acompanha automaticamente a aba ativa do Antigravity com o título oficial da barra lateral.
- **Multi-provedor:**
  - **Antigravity** (`~/.gemini/antigravity/brain/**/.system_generated/logs/transcript.jsonl`)
  - **Claude Code** (`~/.claude/projects/**/*.jsonl`)
- **4 janelas de tempo:** `5h`, `Hoje`, `7d` e `30d` — com ritmo por hora, Cache Hit e economia estimada equivalente em API.
- **Detecção inteligente de modelos (7d):** identifica os modelos usados nos últimos 7 dias para recomendar alternativas mais leves quando a cota aperta.
- **Modo Compacto & Expandido:** fica no canto da tela sem atrapalhar seu código, com **Modo Escuro** e **Modo Claro**.
- **Alertas de `/compact`:** avisa quando uma conversa passa de `150k` tokens (`[CRIME DE CONTEXTO]`) para você compactar antes de estourar a cota.
- **Privacidade total:** 100% offline, sem telemetria. Diagnóstico local sanitizado em `%LOCALAPPDATA%\OlhoNoToken\logs\crash.log`.

---

## 👁️ Estados do Olli

O mascote **Olli** reage em tempo real ao tamanho do contexto da sua conversa atual:

| Normal | Alerta | Crítico (`[CRIME DE CONTEXTO]`) |
| :---: | :---: | :---: |
| <img src="assets/mascot_ok.jpg" width="72" /> | <img src="assets/mascot_warn.jpg" width="72" /> | <img src="assets/mascot_crit.jpg" width="72" /> |
| Contexto saudável | Atenção ao ritmo de uso | Passou de **150k** — rode `/compact` |

---

## 🚀 Como Instalar

### 1. Instalador Nativo Windows (`.exe` / `.msi`) — Recomendado
Não precisa de Python nem configurações extras.
1. Baixe o instalador mais recente em [**GitHub Releases**](https://github.com/Fms92/olho-no-token/releases).
2. Execute o `.exe` ou `.msi` no Windows 10/11.
3. Abra o **Olho No Token** — ele detecta seus logs locais automaticamente.

### 2. Rodar direto do código-fonte (Python 3.10+)
```powershell
git clone https://github.com/Fms92/olho-no-token.git
cd olho-no-token
pip install -r requirements.txt
pythonw token_hud.pyw
```
*(Use `python token_hud.pyw` se quiser visualizar os logs no terminal.)*

### 3. Extensão de navegador
Carregue a pasta [`extension/`](extension/) no modo desenvolvedor do Chrome/Edge para acompanhar o resumo direto no navegador.

---

## 🗺️ Roadmap

- [x] `v0.1.0` — HUD inicial + leitura local do Antigravity
- [x] `v0.2.0` — Modo Escuro/Claro, suporte ao Claude Code e Landing Page (`site/index.html`)
- [x] `v0.3.0` — Base **Tauri v2 (Rust)**, scanner direto de alta velocidade, mascote 3D interativo e log local sanitizado
- [x] `v0.3.1` — Economia estimada via cache, filtro de modelos em 7 dias e integração LivePix
- [ ] `v0.4.0` — Suporte a Codex CLI, Cursor e novas integrações

---

## ♥ Apoie o Projeto

<img src="assets/olli_support.jpg" alt="Olli agradecendo o apoio" width="120" align="right" />

O **Olho No Token** é 100% gratuito, local e open-source.  
Se o Olli te ajuda a economizar cota todos os dias, considere apoiar o projeto via Pix no LivePix para manter o app sem anúncios, cobrir custos de distribuição no Windows e financiar novas integrações:

- **Apoiar via Pix:** [livepix.gg/olhonotoken](https://livepix.gg/olhonotoken)
- **Deixe uma ★ estrela** no repositório para ajudar o projeto a crescer!
- **Contribua:** veja [CONTRIBUTING.md](CONTRIBUTING.md) para abrir issues ou pull requests.

<br clear="right" />

---

## 📄 Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.

<sub>OLHO NO TOKEN · 100% LOCAL · 0 TOKENS DE IA · LICENÇA MIT</sub>
