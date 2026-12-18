# Rodada 2 — usabilidade, WCS, perfis de pós e exatidão operacional

## Objetivo
Atender aos pedidos de melhoria da interface e do fluxo CAM depois da rodada de
confiabilidade (Marcos 0–3), mantendo compatibilidade com `.FCStd` antigos.

## Entregas
1. **Modo de rotação definido pelo Setup** (`operation_editor.py`, `lathe/post.py`):
   - Fresamento (`Milling`) → RPM/G97 (oculta modo e Vc);
   - Torneamento (`Turning`) → m/min/G96 (preset RPM da ferramenta não muda o Setup);
   - Mill-turn → escolha RPM ou Vc na operação;
   - Fio → campos de rotação ocultos;
   - modo inválido no dado de corte bloqueado com erro claro.
2. **Perfis de pós-processador no Setup** (`post_profiles.py`, `post_freecad.py`,
   `setup_editor.py`, `post.py`, `document.py`, `post_dialog.py`):
   - `Setup.PostProcessor` persistente;
   - catálogo: Fanuc nativo + GRBL, LinuxCNC, Mach3/Mach4 e Heidenhain (scripts
     do FreeCAD CAM via `Path.Post.Processor`);
   - validação de família/unidade/WCS rotacionado antes de emitir;
   - programa composto bloqueia mistura de perfis ou WCS conflitante; diálogo
     mostra perfil e WCS/zero de cada Setup.
3. **WCS manipulável no Setup** (`document.py` `FcamWCS`, `coords.py`,
   `setup_editor.py`, `wcs_overlay.py`):
   - nó `WCS — G5x` dentro do Setup na árvore, com origem/rotação sincronizadas
     nos dois sentidos com `Setup.WCSOrigin`/`WCSRotation`/`WCSName`;
   - campos de rotação X/Y/Z (graus), zerar rotação, alinhar Z à face e X à
     aresta selecionadas;
   - tríade X/Y/Z no viewport (Coin, sem objetos no documento);
   - operação gerada vira `Desatualizada` ao mudar o WCS;
   - compensação de rotação nas coordenadas no pós Fanuc nativo; arcos com WCS
     rotacionado e torneamento/fio com WCS rotacionado são bloqueados.
4. **Árvore CAM** (`document.py`, `viewport.py`):
   - operações e pastas `FcamFolder` aparecem dentro do Setup;
   - pasta `Trajetória` e filhos são removidos ao excluir a operação, inclusive
     por exclusão nativa da árvore do FreeCAD (observador de documento + limpeza agendada);
   - prévia de ferramenta ao selecionar uma `FcamTool` (`tool_preview.py`).
5. **Indicador visual de contorno** (`viewport.py`, `operation_editor.py`):
   - setas de sentido ao longo do percurso, linha de lado da ferramenta
     (fora/dentro), marcas de início/fim em contornos abertos;
   - indicador de sentido (↻ horário / ↺ anti-horário) e botão de inverter
     dentro de cada item da lista de contornos (sem linha extra "Seta do contorno");
   - texto do indicador corrigido para Cavidade 2D/Adaptive.
6. **Tooltips legíveis** (`theme.py`, `tool_manager.py`):
   - estilo global de `QToolTip` (fundo branco, texto escuro) e paleta de tooltip
     no `QApplication`, aplicado/replicado ao abrir cada diálogo Fcam, além do
     filtro de eventos próprio.
7. **Limpeza da aba Geometria** (`operation_editor.py`):
   - textos tutoriais fixos removidos; ajuda contextual sob botão `?`;
   - aviso de rebaixos/undercuts removido do painel de simulação (fica só na
     documentação técnica).
8. **Verificar posição e colisão** (`sim/verify.py`, `sim/pathcheck.py`):
   - filtro de eventos na aplicação (clique funciona mesmo com o viewport sem
     foco), atalhos ←/→/Esc na janela, raio de clique maior;
   - amostragem adaptativa e cache de poses na varredura de colisão.

## Testes
- `scripts/test.sh`: 211 testes OK.
- `scripts/test_ui.sh`: UI SMOKE OK (inclui combo de pós, rotação do WCS,
  ajuda `?` e texto do botão de seta).
- `tests/gui_smoke.py`: GUI SMOKE OK (árvore com WCS/operações no Setup, sem
  aviso de undercuts no painel, paleta/menus atualizados).
- Novo `tests/test_round2.py`: WCS bidirecional/rotação/arcos bloqueados,
  catálogo e saída dos pós FreeCAD, validações de unidade/perfil, limpeza de
  `Trajetória` e pastas no Setup.

## Limitações declaradas
- Pós FreeCAD CAM habilitados apenas em fresamento e mm (G21); Fanuc nativo
  cobre torno, fio e polegadas.
- WCS rotacionado não suporta arcos (bloqueado) e não emite G68.2/rotativos;
  a compensação é aplicada nas coordenadas lineares.
- A ajustagem por arrastar/gizmo no viewport e a compensação de cinemática
  4/5 eixos real ficam para perfis dedicados futuros.


## Execução das Fases 1–2 (e início da Fase 3)
- **Fase 1 — seleção fluida:** removido o ciclo `exec_()`/`code 2` para seleção.
  O painel agora executa em laço modeless próprio (sem bloquear o viewport em
  nenhum momento), fica aberto e é reposicionado ao lado do viewport na
  seleção; a geometria é atualizada ao vivo e uma mini-barra flutuante oferece
  Concluir, Inverter sentido e Cancelar. Os seletores de ponto/face
  (alturas, entrada/saída, trecho do perfil e sincronismo do fio) também rodam
  sem fechar o painel. A seta de sentido no viewport tem a propriedade
  `FcamInvertDirection` e um clique nela inverte o corte; objetos de prévia são
  ignorados na seleção de geometria.
- **Fase 2 — redundâncias:** removido o código morto de `tool_manager.py`
  (o tema vem só de `theme.py`); removido o simulador 2D legado
  (`fcam/simulation.py`) com o núcleo de estatísticas movido para
  `fcam/sim/stats.py`; `Job.Post` legado removido; campos de programa/WCS/unidade
  centralizados em `fcam/program_settings.py`; geometria do estoque centralizada
  em `coords.stock_definition_for_setup` / `coords.stock_shape_for_setup`.
- **Fase 3 — início:** `derive_operation` (Derivar como), `move_operation_order`
  (Mover para cima/baixo), log/avisos por operação e `Job.LastTool` para lembrar
  a última ferramenta usada. Ainda pendentes nesta fase: Silhouette, arrastar
  na árvore, agrupar por ferramenta na saída, templates de conjuntos de operações
  e estoque "From solid"; fixação com distância de evitação (Fase 4) segue
  pendente.
- Testes novos: `tests/test_phase3.py`; `ui_smoke` atualizado para o fluxo de
  mini-barra e seleção sem `done(2)`.
