# RELATORIO.md — execução de `docs/ABAS_E_PENDENCIAS.md`

Base: `fb845a8` (main sincronizado com `origin/main` antes desta execução).
Este relatório é atualizado a cada etapa, com o que foi feito, o que ficou
parcial/não feito, decisões e como testar. Nada aqui é marcado como pronto se
não tiver teste automático passando no FreeCAD 26.3.

## Como rodar os testes

```bash
scripts/test.sh        # testes de núcleo/geometria/pós/simulação (FreeCADCmd)
scripts/test_ui.sh     # testes de interface offscreen (Qt)
scripts/test_gui.sh    # teste de integração da workbench com GUI (offscreen)
```

Capturas reais (offscreen) podem ser geradas com:

```bash
FCAM_RIBBON_SHOTS=docs/capturas scripts/test_gui.sh
```

## Situação por etapa

| Etapa | Situação | Resumo |
|---|---|---|
| Parte 1 — Abas/faixa | FEITO | `fcam/ribbon.py`, comandos por estratégia, filtros por família, setup compatível, ícones próprios, menu em submenus; testes atualizados. |
| Parte 2 — V1 | NÃO FEITO | — |
| Parte 2 — V2 | NÃO FEITO | — |
| Parte 2 — V3 | NÃO FEITO | — |
| Parte 2 — V4 | NÃO FEITO | — |
| Parte 3 — P1 | NÃO FEITO | — |
| Parte 3 — P2 | NÃO FEITO | — |
| Parte 3 — P3 | NÃO FEITO | — |
| Parte 3 — P4 | NÃO FEITO | — |
| Parte 3 — P5 | NÃO FEITO | — |
| Parte 3 — P6 | NÃO FEITO | — |
| Parte 4 — W1 | NÃO FEITO | — |
| Parte 4 — W2/W3/W4 | NÃO FEITO | — |

## Diário de execução

### Parte 1 — Abas como no Fusion (FEITO)

**Feito**
- Nova faixa `fcam/ribbon.py`: `QToolBar` com `QTabWidget` de três abas
  (**Fresamento**, **Torneamento**, **Fio**), grupos com até 3 botões grandes
  e menu `▾` com todos os itens, separadores e nomes de grupo embaixo.
- Um comando `Fcam_Op_<kind>` por estratégia; botões/menu desativam
  estratégias ainda sem geração com a dica `em desenvolvimento`.
- `Fcam_NewSetupTurning`, `Fcam_NewSetupWire`, `Fcam_ToolManagerTurning`,
  `Fcam_WireTech`; `SetupDialog` aceita `default_operation_type`.
- `OperationDialog` aceita `initial_kind`/`family`, filtra a lista **Tipo**
  pela família, mostra só setups compatíveis e só ferramentas compatíveis
  (fresamento: milling/drilling/threading; torno: turning; fio: wire). Se
  salvar sem setup, cria um setup da família correta.
- `open_operation_for_kind`: garante setup compatível; troca o setup ativo
  para um compatível existente ou abre o painel de setup já com o tipo certo;
  cancelar o setup não cria operação.
- `FcamSetup.OPERATION_TYPES` ganhou `Wire`; operações de fio registradas
  (`wire_contour`, `wire_nocore`, `wire_taper`, `wire_4axis`) ainda
  desativadas até a Parte 4.
- Ícone próprio para cada estratégia em `resources/icons/` (20 novos SVGs
  com selo visual distinto, derivados do estilo atual).
- Menu da bancada: `Fcam CAM > Fresamento > 2D / 3D / Furação`,
  `Fcam CAM > Torneamento`, `Fcam CAM > Fio`.
- A faixa é montada em `FcamWorkbench.Activated()` e removida em
  `Deactivated()`.
- Testes: `tests/gui_smoke.py` (abas, grupos, menu, comandos, desativação de
  fio, troca de bancada esconde/mostra a faixa, captura opcional das três
  abas) e `tests/ui_smoke.py` (`main_ribbon_family_filter`: filtros de tipo,
  setup e ferramenta; setup padrão por tipo; troca de setup ativo compatível;
  cancelamento do setup não cria operação).

**Parcial / não feito**
- O layout da faixa é próprio e mais simples que o mockup (sem os ícones
  ilustrativos exatos e sem a barra de status de bancada do mockup).
- Comandos de fio ficam desativados até W1–W4.

**Decisões**
- O tema claro atual do FreeCAD foi preservado; a faixa usa o mesmo estilo
  claro (fundo `#F8FAFC`, azul `#0B6FD6`) em vez de tentar imitar bitmap por
  bitmap o mockup.
- Estratégias de fio não aparecem habilitadas enquanto não geram percurso,
  conforme a regra do documento.
- `Fcam_NewOperation` original foi mantido para compatibilidade.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.
- Capturas: `FCAM_RIBBON_SHOTS=docs/capturas scripts/test_gui.sh` gera
  `ribbon_fresamento.png`, `ribbon_torneamento.png`, `ribbon_fio.png`.

## Limitações conhecidas (herdadas de `fb845a8`)

Registradas no documento e ainda não corrigidas nesta execução:
- `docs/ABAS_E_PENDENCIAS.md` Parte 2/3/4 (V1–V4, P1–P6, W1–W4) abaixo.
- Itens simplificados já descritos na análise anterior: OpenCamLib não usado
  de fato, Adaptive 2D/3D próprio simplificado, templates de furação só
  preset, rest machining 2D simplificado, seleção de trecho do perfil do
  torno, simulação 3D específica.
