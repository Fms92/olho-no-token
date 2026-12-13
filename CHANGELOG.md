# Changelog — Olho No Token

Todas as mudanças notáveis deste projeto serão documentadas aqui.
Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-13
### Adicionado
- **Instrumentos industriais no HUD** (`ui.html`): cards parafusados com equalizer de consumo, medidor semicircular de Cache Hit, histograma de ritmo, barra de LEDs segmentada (20 LEDs) e mini osciloscópio verde fósforo.
- **Bridge dual-runtime** em `ui.html`: compatível automaticamente com **Tauri v2 (Rust)** e **Python (`pywebview`)**.
- **Scaffold Tauri v2 (Rust)** em `src-tauri/` com leitor local multi-provedor (Antigravity + Claude Code) e gerador PIX EMVCo + QR SVG nativo em Rust.
- **GitHub Actions CI/CD** (`.github/workflows/release.yml`) para compilar e publicar o instalador Windows (`.msi` / `.exe`) automaticamente ao dar push de uma tag `v*`.

## [0.2.0] - 2026-12-13
### Adicionado
- **Identidade visual 100% original ("Teletela 1984"):**
  - Modo Escuro **Teletela** (`#0E1110`, Verde Fósforo `#00E599`, Laranja Sinalização `#FF6B00`).
  - Modo Claro **Dossiê** (`#F4F1EA` papel arquivo creme + tinta chumbo + carimbo laranja).
  - Logo geométrico do **Olho** em SVG com íris que muda de cor conforme o status de consumo.
  - Easter eggs sutis de *1984* (carimbo `CRIME DE CONTEXTO · RODE /COMPACT`, rodapé `MINISTÉRIO DA ECONOMIA DE TOKENS · 1984` e segredo ao clicar 5x no Olho).
- **Suporte multi-provedor inicial:** Antigravity + Claude Code (leitura 100% local, 0 tokens de IA).
- **Apoio via PIX embutido** com geração local de QR Code BR Code (EMV + CRC16).
- **Versionamento semântico** (`VERSION` + `CHANGELOG.md`) exibido no rodapé do app.

## [0.1.0] - 2026-12-13
### Adicionado
- Plugin global `token-monitor` para Antigravity (`analyze_tokens.py`, skill e subagente).
- Primeiro protótipo do HUD flutuante em Windows (`tkinter` → `pywebview`).
- Correção de deadlock de thread no `pywebview` ao alternar `Sempre no topo` e `Modo compacto`.
