# Contribuindo com o Olho No Token

Obrigado pelo interesse em contribuir! O **Olho No Token** segue três princípios simples:

1. **100% local e privado**: sem telemetria automática, sem backend obrigatório e sem enviar prompts ou arquivos do usuário.
2. **0 tokens de IA gastos**: toda medição vem exclusivamente da leitura de logs locais.
3. **Leve e instantâneo**: evitar varreduras recursivas lentas e manter o impacto em CPU/memória mínimo.

---

## Como rodar o ambiente de desenvolvimento

### Versão Python (`pywebview`)
```powershell
git clone https://github.com/Fms92/olho-no-token.git
cd olho-no-token
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python token_hud.pyw
```

### Versão Desktop (Tauri v2 / Rust)
Requer Node.js 20+ e Rust stable:
```powershell
npm install
npx tauri dev
```

---

## Fluxo de Pull Request

1. Faça um fork e crie uma branch descritiva (`feat/suporte-cursor`, `fix/parser-cache`).
2. Mantenha `ui.html` e `frontend/index.html` sincronizados caso altere a interface.
3. Use commits claros no padrão Conventional Commits (`feat:`, `fix:`, `perf:`, `docs:`).
4. Abra o Pull Request descrevendo o motivo da mudança e como testou.

---

## Relatando bugs

Use o formulário [Relatar bug](https://github.com/Fms92/olho-no-token/issues/new?template=bug_report.yml). Se o app travar, você pode abrir o log local em **Configurações → Abrir pasta de logs locais** (`%LOCALAPPDATA%\OlhoNoToken\logs\crash.log`) e anexar o trecho relevante.
