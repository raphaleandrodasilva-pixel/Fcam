# PROGRESSO_OPERACOES.md

Base: `f562331` (main sincronizado com `origin/main` antes desta execução).
Baseline de testes: `scripts/test.sh` **138 testes OK**; `scripts/test_ui.sh` OK;
`scripts/test_gui.sh` OK.

Após a Parte 1: `scripts/test.sh` **168 testes OK**; `scripts/test_ui.sh` OK;
`scripts/test_gui.sh` OK. Capturas das abas Passes e Ligações por operação em
`docs/capturas/op_<kind>_passes.png` e `docs/capturas/op_<kind>_ligacoes.png`
(72 PNGs 480 px, ~2,1 MB no total).

Parte 2: bloqueada — `docs/CORRECAO_SELECOES_FRONTEIRAS.md` não existe no
repositório nem em `origin/main` (verificado com `find` e `git log --all`), portanto
os passos F1/F2/F3/F7/F4/F5/F8/F6 não puderam ser lidos/executados.

Parte 3: E0–E9 já estavam concluídos e enviados em commits anteriores (ver tabela);
a suíte atual continua verde (168 testes).

| etapa | status | commit | teste que prova |
|---|---|---|---|
| P1-1 Estado da operação, suprimir/ativar e diálogo de pós (programa/comentário/WCS/unidade/posição segura) | feita (unidade G20/G21 com escala no fresamento; cabeçalho no torno/fio) | b52311b | `tests/test_p1_operations.py` `test_post_dialog_options_change_gcode`, `test_suppress_operation_state_icon_and_program`; `tests/ui_smoke.py` PostDialog |
| P1-2 Aba Ligações no Facear, política de retração, distância de segurança, avanços de ligação e entrada/saída em Adaptive/3D | simplificada (lead do Facear/Adaptive/3D como tangente linear; retração mínima/curta aproximada pela altura dos cortes) | 4d9fca4 | `tests/test_p1_operations.py` `test_retraction_policy_and_link_feeds_change_path_and_gcode`, `test_facear_linking_tab_lead_in_out_and_feeds`, `test_adaptive_and_3d_lead_in_out`; `tests/ui_smoke.py` Facear Ligações |
| P1-3 Plano de retorno G98/G99 no pós de fresa (furação) | feita | f41c229 | `tests/test_p1_operations.py` `test_drill_return_plane_g98_g99_changes_gcode` |
| P1-4 Passes: Rest em cavidade/Adaptive/3D, profundidade de acabamento separada, áreas planas, raio mínimo de corte/carga ótima no Adaptive, cantos arredondados | simplificada (Rest por passe extra de alívio/rest 3D por drop-cutter; áreas planas sem filtro de região; raio mínimo por raio médio dos laços; cantos com Bézier) | 017950d | `tests/test_p1_operations.py` `test_finish_depth_separate_and_rest_and_corner_and_flat`, `test_adaptive_rest_min_radius`, `test_3d_rest_option_adds_cleanup_moves` |
| P1-5 Tempo estimado por operação/setup e folha de setup (HTML/PDF) | simplificada (HTML, sem PDF; vista opcional sem captura GL; tempo por velocidade média/rapid 6000 mm/min) | aaa69fc | `tests/test_p1_operations.py` `test_estimated_time_and_setup_sheet_html` |
| P1-6 Estratégias 3D Aço e raso, Espiral, Radial; Rampa, Projeção e Cavidade 3D | simplificada (Rampa=paralelo, Cavidade 3D=desbaste por níveis existente, Aço e raso combina paralelo filtrado + waterline, Projeção por pontos da curva) | 9d111eb | `tests/test_p1_operations.py` `test_new_3d_strategies_generate_and_respond_to_fields`, `test_project_strategy_projects_curve_onto_mesh` |
| P1-7 Velocidade de corte (m/min) como alternativa ao RPM e presets de corte por ferramenta/material | pendente | — | — |
| P1-8 Padrões de operações/pastas na árvore, duplicar/modelos e itens por operação da seção B | simplificada (pastas persistem e operações continuam listadas; padrão desloca cópias do percurso sem transformar o modelo; templates só furação/duplicar operação; itens B2/B4 feitos parcialmente, B3 ordem Adaptive e B7 acabamento/leads do torno ficam pendentes) | 09ef2df | `tests/test_p1_operations.py` `test_folders_pattern_and_persistence`, `test_inverse_wear_compensation_changes_path_and_gcode`, `test_drill_breakthrough_changes_depth_and_gcode` |
| P2-F1 Correção de seleções/fronteiras F1 | bloqueada | — | `docs/CORRECAO_SELECOES_FRONTEIRAS.md` não existe no repositório nem em `origin/main` |
| P2-F2 Correção de seleções/fronteiras F2 | bloqueada | — | idem |
| P2-F3 Correção de seleções/fronteiras F3 | bloqueada | — | idem |
| P2-F7 Correção de seleções/fronteiras F7 | bloqueada | — | idem |
| P2-F4 Correção de seleções/fronteiras F4 | bloqueada | — | idem |
| P2-F5 Correção de seleções/fronteiras F5 | bloqueada | — | idem |
| P2-F8 Correção de seleções/fronteiras F8 | bloqueada | — | idem |
| P2-F6 Correção de seleções/fronteiras F6 | bloqueada | — | idem |
| P3-E0 Testes de interface | feita | `ec50d27` | `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh` |
| P3-E1 Confiança na colisão (subdivisão, torno contra bruto restante, cancelar) | feita | `81d99d5` | `tests/test_sim.py` `test_e1_turning_remaining_stock_rapid_and_cancel`; aleta 0,3 mm |
| P3-E2 Editar geometrias item a item, grupos extras, ilhas aninhadas | feita | `1b76847` | `tests/test_nx_features.py` `test_e2_extra_geometry_pocket_masks`; `tests/ui_smoke.py` E2 |
| P3-E3 Prévia ao vivo para operação nova | feita | `084d040` | `tests/ui_smoke.py` `main_e3_live_preview`; `tests/gui_smoke.py` |
| P3-E4 Mover operação para outro setup | feita | `db4f8f5` | `tests/test_document.py` mover setup; `tests/ui_smoke.py` menu |
| P3-E5 Comparação com a peça (verde/azul/vermelho, tolerância) | feita | `1e6c3a4` | `tests/test_sim.py` `test_e5_heightmap_compare...` e `test_e5_lathe_compare...` |
| P3-E6 Fio: sincronismo, canto cônico, marca no viewport, no-core incompleto | feita | `fe5ed4e` | `tests/test_wire.py` `test_e6_nocore_incomplete_and_gcode_warning`; `tests/ui_smoke.py` |
| P3-E7 Estratégias simplificadas (Rest 2D, pré-furo, normal Trace/Engrave, Pencil/Sobra, tolerância, editor de furos) | feita (com simplificações registradas) | `8f9b5ed` | `tests/test_e7.py` (4 casos); `test_p6`, `test_mill3d`, `test_wire` |
| P3-E8 Interface: faixa rolável, ícones 40 px, Tasks oculto | feita (com simplificações registradas) | `89bf776` | `tests/gui_smoke.py` janela 1093×614 e Tasks |
| P3-E9 Preparar addon: LICENSE, package.xml, README, limitações na tela | feita (com simplificações registradas) | `7173c74` | `tests/test_e9.py` (3 casos); `tests/ui_smoke.py` aviso OCL |
