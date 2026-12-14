# [ ◉ ] OLHO NO TOKEN

> Monitor flutuante de consumo de tokens de IA para Windows, **100% local** e com **0 tokens de LLM gastos** para atualizar.

Estética **Teletela 1984** (modo escuro padrão) + **Dossiê #1984** (modo claro em papel de arquivo).

---

## ✨ Recursos (`v0.3.0`)

- **0 tokens de IA para monitorar**: lê apenas logs locais em disco com varredura direta (`os.scandir`) e leitura incremental por byte-offset.
- **Detecção instantânea da conversa aberta**: acompanha automaticamente a aba ativa do Antigravity (mesmo sem enviar nova mensagem) com o título oficial da barra lateral.
- **Multi-provedor**:
  - **Antigravity** (`~/.gemini/antigravity/brain/**/.system_generated/logs/transcript.jsonl`)
  - **Claude Code** (`~/.claude/projects/**/*.jsonl`)
  - *Roadmap*: Codex CLI, Cursor e APIs (Grok/OpenAI/Anthropic).
- **4 janelas de tempo**: `5h`, `Hoje`, `7d` e `30d`.
- **Modo Mini Pílula & Expandido**: fica sempre no topo sem atrapalhar o código.
- **Alertas de contexto**: avisa quando uma conversa está inflada (`[CRIME DE CONTEXTO]`) para você rodar `/compact`.
- **Privacidade & diagnóstico local**: 100% offline, sem telemetria. Em caso de falha, grava um log local sanitizado em `%LOCALAPPDATA%\OlhoNoToken\logs\crash.log` (sem conteúdo de prompts).
- **Landing page inclusa**: pronta em `site/index.html` para publicar no GitHub Pages.

---

## 🚀 Como rodar localmente

### Pré-requisitos
- Windows 10/11 (com Edge WebView2, já incluso no Windows)
- Python 3.10+

### Instalação
```powershell
git clone https://github.com/Fms92/olho-no-token.git
cd olho-no-token
pip install -r requirements.txt
```

### Executar
```powershell
pythonw token_hud.pyw
```
*(Ou `python token_hud.pyw` se quiser ver logs no terminal.)*

---

## 🗺️ Roadmap

- [x] `v0.1.0` — HUD inicial + leitura local do Antigravity
- [x] `v0.2.0` — Identidade **Teletela 1984 / Dossiê**, suporte ao Claude Code, PIX local e Landing Page (`site/index.html`)
- [ ] `v0.3.0` — Migração para **Tauri v2 (Rust)** (executável leve de ~5 MB, bandeja do sistema e releases via GitHub Actions)
- [ ] `v0.4.0` — Suporte a Codex CLI, Cursor e estimativa de custo por modelo

---

## 🤝 Contribuindo & Apoio

Contribuições são muito bem-vindas! Veja o guia em [CONTRIBUTING.md](CONTRIBUTING.md) para abrir issues ou pull requests.

Se o projeto te ajuda no dia a dia, você pode deixar uma **★ estrela no repositório** ou apoiar pelo botão **♥ Sponsor** no topo da página.

---

## 📄 Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.

---
<sub>MINISTÉRIO DA ECONOMIA DE TOKENS · 1984</sub>
