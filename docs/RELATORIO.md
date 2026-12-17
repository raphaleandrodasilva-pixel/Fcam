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
| Parte 2 — V1 | FEITO (núcleo + integração GUI) | `fcam/sim/`: interpolação de retas/arcos/hélices, projeção/clique no percurso, barra de informação, colisão na posição (corte por volume; haste/suporte por toque), sessão temporária Coin3D, sem criar objetos no documento. |
| Parte 2 — V2 | FEITO (núcleo + GUI) | Simulação 3D na vista com painel Mostrar/Bruto/Trajetória/Alcance, controles de reprodução, velocidade, slider, barra de informação, múltiplas operações do setup. |
| Parte 2 — V3 | FEITO (núcleo + GUI) | Remoção de material: mapa de alturas 3 eixos com numpy (resolução ajustável, aviso de rebaixos, cores por operação, snapshots/rewind) e perfil de torno externo/interno girado; integrado ao painel e à vista. |
| Parte 2 — V4 | FEITO (parcial: bruto restante detalhado em fresamento 3 eixos; torno só peça) | Varredura do percurso: rápido atravessando bruto restante, haste/suporte contra peça e bruto; lista de ocorrências clicável no painel. |
| Parte 3 — P1 | FEITO (parcial: prévia 3D do percurso ao vivo fica para concluir/salvar) | Painel permanece aberto e não modal durante seleção; timer atualiza lista/seleção ao vivo; campos de ligação sem efeito ocultos por estratégia. |
| Parte 3 — P2 | FEITO (simulação do torno coberta pelo V2/V3; resto do perfil/trim/undercut/45° revisto) | Escolha início/fim do perfil no modelo com extensões; detecção de não-revolução (furo transversal/faces radiais); rebaixos removidos do percurso; saída 45° revista. |
| Parte 3 — P3 | FEITO | Modelos reutilizáveis em JSON: sequência real centro + furo + rosca cria operações na árvore, salva/reabre e persiste no .FCStd; rollback em erro. |
| Parte 3 — P4 | FEITO (com fallback seguro; OCL real do snap segfaulta neste ambiente) | Drop-cutter/waterline chamam OpenCamLib quando disponível; aviso na tela quando falta/instável; comparação rampa 0,354 / 1,5 testada. |
| Parte 3 — P5 | FEITO (parcial em desempenho: area C++ usado com cache por seção; geometrias simples ainda gastam ~4 s por região no snap) | `area.Adaptive2d` real no Adaptive 2D e nas cavidades do desbaste 3D; várias regiões e ilhas; fallback com aviso. |
| Parte 3 — P6 | FEITO PARCIAL (pré-furação, tolerância/suavização, rest 2D por cantos + passe radial, arcos G2/G3, compensação Trace/Engrave, Scallop variável; itens 3D sem normal de superfície/booleano completo) | Detalhes e limites em “Parte 3 — P6”. |
| Parte 4 — W1 | FEITO (parcial em tratamento visual/código de condição da máquina) | Setup Wire (espessura, zero, guias), contorno 2 eixos fechado/aberto, interno/externo, furo de entrada, reta/arco, offset = raio+gap+sobremetal, controle G41/G42+D ou CAM (nunca os dois), skims alternados, ponte com parada e corte final, aviso de canto, pós Fanuc de fio. |
| Parte 4 — W2 | FEITO PARCIAL (canto cônico só registrado, sem geometria dedicada) | Cônico de ângulo constante para dentro/fora, referência superior/inferior; diferença entre planos = espessura × tan(ângulo); G51/G52/G50 no pós. |
| Parte 4 — W3 | FEITO (sincronismo escolhido por coordenada/automático; sem seletor visual dedicado) | Perfis inferior/superior em XY, sincronismo, U/V no pós, verificação do ângulo máximo da máquina. |
| Parte 4 — W4 | FEITO | Offsets concêntricos até consumir o miolo, passo limitado para sobrepor o corte, laço central final, sem peça solta. |

## Diário de execução

### Parte 1 concluída — resumo e capturas

- Todas as 8 etapas da seção C de `docs/OPERACOES_ESTILO_FUSION.md` foram
  implementadas/registradas em `docs/PROGRESSO_OPERACOES.md`, uma por commit
  (`P1-1` a `P1-8`), com testes que alteram percurso/G-code. Itens simplificados
  estão declarados na tabela e nas seções acima (padrão desloca cópias do percurso;
  Rest/áreas planas/raio mínimo aproximados; estratégias 3D novas herdam geradores
  existentes; folha de setup HTML sem PDF/vista GL; nomes [geral] do Fusion a partir
  de conhecimento geral).
- **Capturas**: 72 PNGs pequenos (480 px, ~2,1 MB) em `docs/capturas/` chamados
  `op_<kind>_passes.png` e `op_<kind>_ligacoes.png`, gerados offscreen para todas as
  operações implementadas (fresa, torno e fio).
- **Testes no fim da Parte 1**: `scripts/test.sh` **168 testes OK** (174 s),
  `scripts/test_ui.sh` OK, `scripts/test_gui.sh` OK (baseline anterior: 138).
- **Parte 2 bloqueada**: `docs/CORRECAO_SELECOES_FRONTEIRAS.md` não existe no
  repositório nem em `origin/main`; nenhum passo F1/F2/F3/F7/F4/F5/F8/F6 pôde ser lido.
- **Parte 3 (E0–E9)**: já concluída e pushes anteriores (`ec50d27`, `81d99d5`,
  `1b76847`, `084d040`, `db4f8f5`, `1e6c3a4`, `fe5ed4e`, `8f9b5ed`, `89bf776`,
  `7173c74`), com testes atuais verdes na suíte de 168.

### P1-8 — Padrões/pastas, duplicar/modelos e itens da seção B

**Feito**
- **Pastas de operações na árvore**: novo `FcamFolder`/`FcamFolderViewProvider`,
  `create_folder`, `move_operation_to_folder` (menu “Mover para pasta” na operação),
  “Nova pasta de operações…” no menu do trabalho; `job_operations` percorre pastas
  recursivamente e preserva as operações após salvar/reabrir.
- **Padrão de operações**: `pattern_operation(doc, op, nx, ny, spacing_x, spacing_y)`
  cria cópias em matriz com `PatternOffsetX/Y`; `_apply_pattern_offset` desloca os
  movimentos/G-code das cópias (o modelo não é transformado — simplificado).
- **Itens da seção B**:
  - B2: nova opção de compensação **inversa de desgaste** (G41/G42 no controle, caminho
    nominal no CAM) e rótulo “Desligada (raio no CAM)”.
  - B4: novo parâmetro `drill_breakthrough` (“Rompimento além do fundo”) que aumenta a
    profundidade do furo no percurso/G-code; ordem por menor caminho (`shortest`) já
    existia e continua disponível.
  - Demais itens cobertos por etapas anteriores (Facear com Ligações/acabamento em Z,
    Cavidade/Adaptive com Rest/áreas planas/raio mínimo/cantos, 3D novos, furação
    G98/G99, fio E6); duplicação de operação e modelos de furação já existentes.
- **Testes**: `test_folders_pattern_and_persistence` (criação/persistência de pasta,
  padrão desloca G-code em 5 mm), `test_inverse_wear_compensation_changes_path_and_gcode`
  (caminho nominal + G41/G40) e `test_drill_breakthrough_changes_depth_and_gcode`.

**Simplificado / não feito**
- O padrão duplica operações e desloca o percurso/G-code por propriedades de offset;
  não instancia/transforma corpos do modelo nem estoque por peça.
- Pastas são agrupamento visual/árvore (não alteram ordem de pós-processamento além da
  ordem em que os objetos foram adicionados ao trabalho).
- Modelos/templates de operação só existem para furação (editor multi-passos) e
  duplicação genérica de operação; não há biblioteca de templates para todas as
  estratégias.
- B3: ordem por profundidade/região no Adaptive não foi implementada; B5: revisão
  individual de campos de ranhura/chanfro/círculo/rosca/bore/trace/engrave ficou
  coberta apenas pelos testes existentes (não foi feita nova auditoria); B7: ciclo de
  acabamento separado e entrada/saída configuráveis no perfil do torno continuam
  pendentes/simplificados (o torno já possui lead-in/out no gerador e pós).

### P1-6 — Novas estratégias 3D (Aço e raso, Espiral, Radial, Rampa, Projeção, Cavidade 3D)

**Feito**
- Novos tipos de operação em `operations.py`, itens na faixa/menu 3D e roteamento em
  `generate_operation`, todos com a mesma infraestrutura 3D (fronteira, stock 3D,
  tolerância, links/rest).
- `fcam/mill3d/strategies.py`:
  - **Espiral 3D**: trajetória espiral de Arquimedes em torno do centro da fronteira,
    passo lateral controla o avanço radial, drop-cutter da malha define Z.
  - **Radial 3D**: raios a partir do centro com número de setores derivado do passo
    lateral e amostragem por tolerância.
  - **Aço e raso (Steep and Shallow)**: paralelo filtrado por inclinação local
    (< `steep_angle`) para as faces rasas + contorno 3D (waterline) com faixa
    `[steep_angle, 90]` para as íngremes; campo `steep_angle` na aba Passes.
  - **Projeção 3D**: projeta arestas/cadeias/sketch selecionados sobre a superfície
    pelo drop-cutter (amostragem por tolerância).
  - **Rampa 3D** e **Cavidade 3D**: reaproveitam os geradores 3D existentes
    (paralelo e desbaste por níveis) sob o novo tipo.
- Validação de `steep_angle` (0–89°) e visibilidade de campos por estratégia.
- **Testes**: `test_new_3d_strategies_generate_and_respond_to_fields` gera cada
  estratégia e compara percursos ao mudar passo lateral, ângulo Aço e raso e passo
  do desbaste; `test_project_strategy_projects_curve_onto_mesh` projeta uma curva
  sobre a malha inclinada e confirma variação de Z e de pontos com a tolerância.

**Simplificado / não feito**
- **Rampa 3D** é o paralelo existente com o novo tipo (não há passes contínuos
  dedicados de parede inclinada); **Cavidade 3D** é o desbaste 3D por níveis já
  existente; **Aço e raso** combina paralelo filtrado + waterline (sem transição
  suave entre as zonas); **Projeção** só projeta cadeias/curvas (sem superfícies
  projetadas completas).
- As estratégias novas usam os ícones 3D existentes (sem novo asset SVG).
- Descrição dos nomes [geral] veio do conhecimento geral do Fusion (não estão nos
  PDFs como estratégias detalhadas).

### P1-5 — Tempo estimado por operação/setup e folha de setup HTML

**Feito**
- `fcam/times.py`: estimativa por movimentos (avanço de corte/mergulho/rampa/leads/
  transição/retração, rápido a 6000 mm/min, dwell), `format_duration`,
  `estimate_operation_time` e `estimate_setup_time` (ignora suprimidas e usa as
  operações do setup).
- Tempo estimado exibido no resumo lateral do painel de operação, no tooltip da
  operação e no tooltip do setup na árvore.
- `fcam/setup_sheet.py`: `generate_setup_sheet_html` / `write_setup_sheet` gera folha
  HTML com dados do setup (máquina, fixação, WCS), tabela de ferramentas, tabela de
  operações com estado e tempo estimado, total e seção Vistas (imagem opcional quando
  fornecida). Item “Gerar folha de setup (HTML)…” no menu de contexto do trabalho CAM.
- **Testes**: `test_estimated_time_and_setup_sheet_html` prova tempo > 0, soma do setup,
  operação suprimida fora do total, feed maior reduz tempo, HTML com ferramentas/
  operações/tempos/vista e tooltips com tempo estimado.

**Simplificado / não feito**
- Somente HTML (não foi gerado PDF); a vista do viewport só é embutida se uma imagem
  for fornecida (não há captura GL neste ambiente); rápido usa velocidade fixa de
  6000 mm/min e acelerações/trocas de ferramenta não são cronometradas.

### P1-4 — Passes: Rest, acabamento em Z, áreas planas, raio mínimo no Adaptive e cantos arredondados

**Feito**
- `_depth_levels` aceita `finish_depth` + `finish_depth_passes`: gera zona de
  acabamento fino no fundo (passes menores em Z) e é usado em contorno, facear,
  cavidade, Adaptive (offsets/área) e 3D; UI na aba Passes para essas estratégias.
- **Rest como opção** (`rest_machining` + `rest_tool_diameter`) agora aparece e atua em
  Cavidade, Adaptive e 3D:
  - Cavidade e Adaptive (offsets): passe extra de alívio deslocado por
    `(Ø_anterior − Ø_atual)/2` além do raio/sobremetal; Adaptive usa offsets próprios
    quando Rest ou raio mínimo está ativo (com aviso);
  - 3D (`mill_3d_*`): chama `generate_rest_toolpath` e anexa os movimentos de sobra
    (drop-cutter diferença) ao percurso da operação, com `rest_passes`.
- **Detecção de áreas planas** (`flat_area_detection`): adiciona níveis Z de faces
  horizontais do modelo dentro do intervalo topo/fundo em Cavidade e Adaptive.
- **Raio mínimo de corte e carga ótima no Adaptive**: `adaptive_min_radius` filtra
  laços com raio médio (`2A/P`) menor que o mínimo (offsets próprios);
  `adaptive_load` (Optimal Load) continua alterando o passo.
- **Cantos arredondados na Cavidade** (`pocket_corner_radius`): aplica arredondamento
  Bézier aos laços da cavidade antes da suavização.
- **Testes**: `tests/test_p1_operations.py` cobre acabamento em Z, Rest em cavidade,
  Rest/raio mínimo no Adaptive, cantos arredondados, detecção de área plana e Rest 3D
  anexando movimentos; todos comparam contagem/níveis/movimentos entre ligado e desligado.

**Simplificado / não feito**
- O passe de Rest em Cavidade/Adaptive é um laço extra de alívio (não calcula a
  região residual exata da ferramenta anterior); no 3D usa o gerador de sobra por
  drop-cutter já existente.
- A detecção de áreas planas considera todas as faces horizontais do modelo no
  intervalo Z, sem recortar pela região da cavidade/Adaptive.
- O raio mínimo do Adaptive é estimado pelo raio médio do laço, não por curvatura
  local de cada canto; `area.Adaptive2d` não recebe esse parâmetro (usa offsets próprios).
- O arredondamento de cantos é geométrico nos laços (Bézier), sem compensação de raio
  de ferramenta dedicada.

### P1-3 — Plano de retorno G98/G99 na furação

**Feito**
- Novo parâmetro `passes.drill_return_plane` (G99 padrão = retorno ao plano R;
  G98 = retorno ao plano inicial), editável na aba Passes da Furação.
- O pós Fanuc de fresamento (programa de operação e programa composto) emite o
  código modal G98/G99 antes dos ciclos de furação (G81/G73/G83/G84/G85/G86/G89/G82).
- Validação rejeita valor fora de G98/G99; `merge_parameters` preserva documentos antigos com G99.
- **Testes**: `test_drill_return_plane_g98_g99_changes_gcode` gera a mesma furação
  com G99 e G98 e confirma mudança no G-code; UI confere o combo no painel.

### P1-2 — Aba Ligações no Facear, retração/segurança, avanços de ligação e leads em Adaptive/3D

**Feito**
- Aba **Ligações** agora visível também no **Facear**, com os grupos de entrada/saída.
- Novos campos persistentes (`linking`/`cutting`): `retract_policy` (**Completa**,
  **Mínima**, **Mais curta**), `safe_distance`, e avanços próprios `lead_in_feed`,
  `lead_out_feed`, `transition_feed`, `retract_feed` (0 = avanço de corte; retração
  com avanço próprio sai como G01 em vez de G00).
- `_apply_link_policy` reduz a altura dos deslocamentos entre cortes para
  `max(z_anterior, z_próximo) + safe_distance` (limitada à retração) nas políticas
  mínima/mais curta; a mais curta ainda elimina a subida de retração intermediária.
- Facear ganhou **lead-in/lead-out** no início/fim de cada passe (comprimento do
  campo, direção tangente ao passe) e o pós usa os avanços de ligação.
- Adaptive e 3D (`mill_3d_*`) recebem `_apply_entry_exit_links` inserindo
  movimentos `lead_in`/`lead_out` tangenciais nos blocos de corte.
- **Testes**: `tests/test_p1_operations.py` prova que política de retração, distância
  segura, feeds de ligação, lead do Facear e leads do Adaptive alteram movimentos e
  G-code; `tests/ui_smoke.py` verifica aba Ligações no Facear e campos novos.

**Simplificado / não feito**
- O lead-in/lead-out no Facear, Adaptive e 3D é uma extensão linear tangente (os
  tipos arco/perpendicular do contorno não são reproduzidos nessas estratégias).
- A política de retração é uma transformação pós-geração pela altura dos cortes
  anteriores/próximos (não verifica obstáculos intermediários); a política “mais
  curta” difere da mínima por remover o movimento vertical de retração.
- Avanço de transição só aparece se a estratégia gerar movimentos `link`.

### P1-1 — Estado/suprimir operação e diálogo de pós-processamento

**Feito**
- `FcamOperation` ganhou `Suppressed` (bool) com menu de contexto “Suprimir/Reativar
  operação”; a árvore mostra ícone `status_warning` e tooltip com “SUPRIMIDA”;
  operação suprimida é recusada no pós direto e ignorada em `fanuc_program` /
  programas de torno e fio. Estados existentes (Gerada/Desatualizada/Erro) seguem
  com ícones `status_ok`/`status_stale`/`status_error`; alterar parâmetros/geometria
  marca Desatualizada e regenerar volta a Gerada.
- **Diálogo de pós-processamento** (`fcam/post_dialog.py`, `PostDialog`) com número
  do programa (Oxxxx), comentário, deslocamento de trabalho G54–G59, unidade
  (mm/G21 ou in/G20) e posição segura Z; valores persistem no Setup
  (`ProgramNumber`, `ProgramComment`, `WCSName`, novo `ProgramUnit`, `SafeZ`). O
  diálogo é usado no comando G-code, no painel da operação e no pós-programa da
  árvore; Setup ganhou o campo de unidade na aba Pós-processamento.
- Pós Fanuc de fresamento: opções entram no cabeçalho (O/comentário/WCS/G20-G21/
  posição segura) e, em polegadas, coordenadas, arcos, avanços e diâmetro do
  comentário são convertidos por 1/25,4. Torno e fio aceitam número/comentário/
  unidade no cabeçalho (escala de coordenadas em polegadas fica simplificada).
- **Testes**: `tests/test_p1_operations.py` prova que mudar programa/comentário/WCS/
  unidade/posição segura altera o G-code e que suprimir remove a operação do
  programa; `tests/ui_smoke.py` cobre o diálogo persistindo no Setup.

### Correção — abrir .FCStd salvo direto no FreeCAD (restore bloqueado de `fcam.document`)

**Problema reproduzido**
- Ao abrir um `.FCStd` com objetos FCam diretamente pela linha de comando/duplo clique
  (sem ativar a bancada antes), o FreeCAD restaurava os `PropertyPythonObject` antes de
  `fcam.document` estar carregado e registrava:
  `PropertyPythonObject::Restore: blocked import of module 'fcam.document' during document restore`
  e depois `AttributeError: 'FcamSetupViewProvider' object has no attribute '_icon'` em
  `getIcon()`.

**Feito**
- `InitGui.py`: pré-carrega `fcam.document` assim que o addon é carregado no FreeCAD,
  antes de o documento ser restaurado. Confirmado em abertura a frio do `.FCStd`: o
  erro de import bloqueado não aparece mais.
- `fcam/document.py`: ViewProviders com ícone padrão seguro (`_default_icon`) e
  `getIcon()` tolerante a chamada antes de `__init__`/`attach` ou com `Object` ausente
  (Job, Setup, Ferramenta, Pasta de ferramentas e Operação), evitando `AttributeError`
  durante restore/reabertura.
- **Testes**: `tests/test_document.py` verifica `getIcon()` em instâncias criadas via
  `__new__` (sem estado) para todos os ViewProviders; `tests/test_assets.py` garante que
  `InitGui.py` pré-carrega `fcam.document`. `scripts/test.sh` (138 testes), `test_ui.sh`
  e `test_gui.sh` OK.

### Ajustes de UI pós-Fusion — diálogo de seleção limpo, Adaptive sempre concordante e revisão das outras operações

**Feito**
- **Diálogo de seleção sem informações repetidas**: `ContourSelectionBar` não exibe
  mais “Sentido de corte”, “Lado da área usinada”, “Fronteira / limite”, “Posição da
  ferramenta” nem “Lado do contorno”; esses parâmetros ficam somente no painel da
  operação. O seletor mostra apenas “Tipo de seleção”, a tabela de geometria, a dica
  contextual e os botões de concluir/cancelar.
- **Adaptive 2D sempre concordante (climb)**: removida a opção de sentido de corte do
  painel para `mill_adaptive`; `_collect_params` e `generate_adaptive_toolpath` forçam
  `direction="climb"` (também em documentos antigos com “conventional”), mantendo a
  carga de corte constante do desbaste adaptativo. Achado nos PDFs: o material do
  Fusion não fixa explicitamente “sempre concordante” (o handout de Kevin Lee p. 5
  menciona “both ways adaptive strategy”), mas na prática HSM/Adaptive usa concordante
  para carga e acabamento; a decisão foi registrar o sentido fixo no FCam.
- **Revisão das demais operações no estilo Fusion**:
  - corrigida a linha “Extensão contorno aberto” (agora container oculto por inteiro
    fora de contorno/canal/chanfro) e o combo de tipo de geometria encolhe para não
    estourar a largura da aba (sem corte horizontal);
  - botões de modelo de furação encurtados (“Salvar…”, “Criar sequência”,
    “Editar modelos…”) para caber na largura;
  - Furação: campos de ciclo (pica-pau, quebra-cavaco, alargamento, escareamento)
    aparecem somente quando o ciclo selecionado os usa;
  - Facear: rótulos “Stock to Leave (fundo/paredes)” e “Sobremetal no topo (Z)” no
    lugar de “Floor/Wall Stock”/“Blank Distance” (NX), com tooltips em linha Fusion.
- **Testes**: `tests/test_adaptive_geometry.py` ganhou caso garantindo que `climb` e
  `conventional` produzem o mesmo percurso (climb forçado); `tests/ui_smoke.py` cobre
  ausência dos combos duplicados no seletor, `direction_combo` oculto no Adaptive,
  linhas de extensão ocultas e campos de ciclo de furação por ciclo. `scripts/test.sh`,
  `scripts/test_ui.sh` e `scripts/test_gui.sh` OK.

### Alinhamento Fusion para as demais operações (instruções, terminologia e dicas)

**Feito**
- Revisão dos PDFs de Fusion (`Autodesk Fusion 360 CAM.pdf` p. 14–24 e 31–36,
  `MFG226547...Kevin_Lee.pdf` p. 4–13, `Class_Handout_MFG321728_Paul_Clauss.pdf`
  p. 3–13) e aplicação das instruções/fluxos às demais estratégias no painel:
  - **Bore / Circular / Rosca**: seleção da face cilíndrica/aresta circular com
    texto próprio (“diâmetro e profundidades derivados da geometria”);
    tooltip de `bore_pitch` com **Helical Pitch (Fusion)**.
  - **Trace / Engrave**: texto de seleção da curva/desenho e onde ficam offset,
    profundidade, passes e largura.
  - **Chamfer 2D / Canal**: instrução de contorno e seta fora/dentro/sobre.
  - **3D (Paralelo, Waterline, Desbaste, Horizontal, Scallop, Pencil, Sobra)**:
    instrução de **Machining Boundary / Stock Contour** e uso dos cartões
    “Geometrias para usinar” e “Geometrias a evitar (Check/Avoid)”.
  - **Fio**: instrução de contorno guia, lado e sentido.
  - **Furação**: tooltips com **Select Same Diameter** e
    **Drill Tip Through Bottom** (Fusion); textos de seleção de furos mantidos.
- Terminologia Fusion nos cartões de geometria: `Cut Area / Pocket Selection`,
  `Trim Boundary / Stock Contour`, `Check / Avoid`, `Wall Geometry`; rótulos
  “Lado da área usinada” e “Fronteira de usinagem”; `Stock to Leave` radial/axial
  nos tooltips; Facear informa reconhecimento automático do topo do bruto até o
  topo do modelo (como no Fusion) e uso de Cut Area/Fronteira = Seleção.
- Ajuste de texto pós-seleção ao vivo (`Selecionar…`/`Selecionar faces / furos…`).
- **Testes**: `tests/ui_smoke.py` ampliado para conferir instruções de Bore,
  Circular, Rosca, Trace, Engrave, Chanfro 2D, 3D e Fio, além dos tooltips
  Fusion em Furação/Sobremetal. `scripts/test_ui.sh` OK; `scripts/test.sh` e
  `scripts/test_gui.sh` rodados após a mudança.

**Parcial / não feito**
- Nesta rodada foram alinhadas UI, instruções, rótulos e dicas conforme os PDFs;
  não foram alterados os algoritmos de geração destas operações.
- Fusion *Chamfer Tip Offset* como parâmetro editável, *Drill Tip Through Bottom*
  na aba Alturas (hoje em Passes) e *Smoothing* por ajuste de arcos (hoje
  Chaikin nos contornos) continuam como diferenças conhecidas em relação ao
  Fusion.
- As referências de 3D dos PDFs foram usadas para terminologia e contenção;
  estratégias 3D seguem com o cálculo próprio documentado (OpenCamLib opcional
  com fallback/aviso).

### Ajustes pós-E9 — Cabeçalho por tipo, Geometrias para usinar × evitar e Adaptive 2D (Fusion)

**Feito**
- **Cabeçalho do painel com o tipo da operação**: `OperationDialog.title_label` e a
  barra de título deixam de mostrar apenas “Nova operação / Fcam — Operação” e passam
  a exibir o tipo real (`operations.op_type_label(kind)`), p. ex. **Adaptive 2D** /
  **Fcam — Adaptive 2D**, com ícone da estratégia. O subtítulo mantém o estado
  (“Nova operação” / “Editando operação”) + descrição. Atualiza ao trocar a estratégia
  em operação nova; ao editar, usa o `Kind` real da operação.
- **Aba Geometria reorganizada em dois cartões independentes**:
  - **GEOMETRIAS PARA USINAR**: um único local com combo de tipo (`Geometria principal`,
    `Cut Area`, `Paredes`, `Trim Boundary` conforme suporte da estratégia), botões
    `Selecionar…`/`Limpar`, checkbox de Walls automáticas só no tipo Paredes, lista
    única com prefixo do grupo (`Principal:`, `Cut Area:`, `Paredes:`, `Trim Boundary:`),
    e `Remover item`/`Substituir item…` funcionando inclusive para a geometria principal.
  - **GEOMETRIAS A EVITAR (Check / Avoid)**: cartão separado, com botão próprio de
    seleção/limpeza, lista própria (somente grupo `check`) e remover/substituir item;
    não se mistura com a lista de usinagem.
  - Chaves persistidas mantidas (`contour`, `cut_area`, `wall_geometry`, `check`,
    `trim_boundary`, `stock_boundary`).
  - Aba Geometria passou a ter rolagem vertical (sem horizontal), com listas compactas
    para caber na janela mínima.
- **Seletor sem duplicidade**: removidos de `ContourSelectionBar` o combo “Grupo de
  geometria” e o checkbox duplicado de paredes; o diálogo recebe o grupo escolhido no
  painel (título/instrução: “Selecionar Cut Area”, “Selecionar geometrias a evitar
  (Check)” etc.) e só escolhe a geometria/tipo de seleção/lado/sentido.
- **Adaptive 2D conforme referência Fusion**: dica de seleção específica para
  `Dentro da área` (face/arestas do bolsão; furos internos viram ilhas protegidas) e
  `Fora da área` (contorno externo/inferior como ilha protegida, limpeza ao redor);
  dica da carga radial renomeada para **Carga radial (Optimal Load)** com orientação
  típica de 10–30% do Ø (0,1–0,3 × D), mantendo valores salvos existentes.
- **Testes**: novo `tests/test_adaptive_geometry.py` cobre face com furo (furo vira
  ilha protegida, ferramenta R3 não invade R4) e perfil externo (`Fora da área` limpa
  ao redor da peça dentro do bruto); `tests/ui_smoke.py` atualizado para cartões
  separados, cabeçalho/título, instruções Adaptive, ausência do combo duplicado no
  seletor e edição/persistência das geometrias a evitar.
  `scripts/test.sh`: **135 testes OK** (137 s); `scripts/test_ui.sh` OK;
  `scripts/test_gui.sh` OK.

**Parcial / não feito**
- A referência Fusion foi aplicada ao Adaptive 2D; as demais estratégias ainda têm
  seus campos/dicas próprios (próxima etapa: revisar os PDFs de Fusion para as outras
  operações).
- No Adaptive, o cartão de Paredes continua disponível por ser comum às estratégias
  de fresamento, mas a geração ainda não usa `wall_geometry` (só o Facear usa).
- Captura visual offscreen conferida em `docs/capturas/_e10_adaptive_geometry.png`
  (arquivo temporário removido); sem captura GL do viewport 3D.

### E9 — Preparar o addon (FEITO com parciais)

**Feito**
- **Licença**: criado `LICENSE` com o texto completo da **GNU Lesser General
  Public License v2.1** (`LGPL-2.1-or-later`), escolha comum para addons do
  FreeCAD; `package.xml` referencia `license file="LICENSE"`.
- **Metadados do addon**: criado `package.xml` no formato do Addon Manager
  (`format="1"`, namespace `https://wiki.freecad.org/Package_Metadata`) com
  nome **FCam**, descrição, versão `0.1.0` (igual a `fcam/version.py`), data,
  mantenedor/autor, licença, URLs de repositório/bugtracker/README e conteúdo
  `workbench` (`FCam`, `subdirectory=./`, ícone
  `resources/icons/fcam_workbench.svg`, `freecadmin=0.21.0`).
- **README atualizado**: estado E0–E9, capturas reais referenciadas
  (`docs/capturas/1_aba_fresamento.png`, `2_aba_torneamento.png`,
  `3_aba_fio.png` e `proposta_painel_simulacao.png`), lista do que funciona
  (fresamento 2D/3D, torno, fio, simulação, comparação, colisão, pós Fanuc,
  editor de modelos de furação etc.), seção **Limitações declaradas na tela**,
  instalação, uso, testes e estrutura atualizada.
- **Limitações declaradas na tela**:
  - mapa de alturas 3 eixos não representa rebaixos — já aparecia no painel de
    simulação (`HeightmapRemoval.warnings` → `material_warning_label`);
  - **rosca no torno usa perfil simplificado na simulação** — `LatheRemoval`
    ganhou `operation_kind` e adiciona o aviso quando a operação é
    `lathe_thread`; `Simulation3DSession._init_material` passa o Kind e o
    painel exibe o texto;
  - **OpenCamLib real não validada** — `missing_ocl_warning()` agora diz “não
    validada; testar na máquina do autor”, o caminho com OpenCamLib disponível
    adiciona `opencamlib_unvalidated_warning()` ao resultado/StatusMessage da
    operação 3D, e o painel de operação 3D acrescenta esse aviso ao
    `warning_label` (visível/tooltip) ao editar estratégias `mill_3d_*`.
- **Testes**: novo `tests/test_e9.py` valida `package.xml`/`LICENSE`/README
  (capturas existentes e limitações), textos dos avisos e o painel de
  simulação de rosca exibindo o perfil simplificado; `tests/ui_smoke.py`
  confirma o aviso de OpenCamLib no painel 3D. `scripts/test.sh` com **133
  testes OK** (147 s), `scripts/test_ui.sh` OK e `scripts/test_gui.sh` OK.

**Parcial / não fechado**
- `package.xml` foi validado por teste de estrutura/XML, não por instalação
  real pelo Addon Manager nem publicação em catálogo remoto.
- As capturas do README são reais da interface offscreen (sem contexto GL);
  não há captura do viewport 3D com OpenGL real neste ambiente.
- A declaração de aviso de rosca do torno foi testada no fluxo de
  `_init_material` com painel simulado; a abertura visual de uma operação de
  rosca na sessão 3D completa com GL segue para conferência em desktop.
- Os ícones são autorais e aproximam paleta/estilo das maquetes; nenhuma
  comparação pixel a pixel foi automatizada (já registrado em E8).

### E8 — Interface (FEITO com parciais)

**Feito**
- **Faixa rolável em telas estreitas/DPI alto**: cada aba da faixa agora tem
  um `QScrollArea` horizontal (`RibbonScroll_<aba>`, sem barra vertical,
  barra horizontal de 8 px) ao redor do conteúdo de grupos; os botões mantêm
  tamanho fixo (ícone 40 px, botão >=70×80) e não são mais espremidos; a
  rolagem aparece só quando o conteúdo excede o viewport. O painel de abas
  continua com a mesma estrutura (`FcamRibbonTabs`) e os testes existentes.
- **Teste de janela estreita/125%**: `tests/gui_smoke.py` redimensiona a
  janela para 1093×614 lógicos (≈1366×768 a 125%), confirma `QScrollArea` nas
  três abas, rolagem horizontal quando o conteúdo é maior (`horizontalScrollBar().maximum() > 0`),
  botão com largura/altura preservadas (>=70×80) e faixa dentro da largura da
  janela. Prévias/probe offscreen confirmaram conteúdo 1268×137 px na aba
  Fresamento com `hmax=1131` (rola) e sem compressão dos botões.
- **Ícones**: mantida a família autoral de SVGs em gradiente (64×64) já usada
  em todas as estratégias; na faixa os ícones subiram para **40 px** e os
  botões para 80 px de altura, com a mesma paleta azul/laranja/cinza do tema
  claro, tooltips e largura mínima 70 px (texto sem corte em 2 linhas).
- **Tasks sem reaparecer**: `_hide_tasks_dock` conecta
  `visibilityChanged` do dock nativo a `_guard_tasks_dock`; se algum comando
  nativo tentar reabrir o painel Tasks enquanto `_RIBBON['active']` (bancada
  FCam ativa), um timer único o esconde novamente; ao sair da bancada
  (`hide_ribbon`) o estado anterior é restaurado. O teste de GUI confirma
  Tasks oculto na ativação.
- Testes: `scripts/test_gui.sh` OK; `scripts/test_ui.sh` OK.

**Parcial / não feito**
- A comparação visual pixel a pixel dos ícones com as maquetes não foi
  automatizada; os SVGs são autorais/próprios e aproximam paleta/tema, não
  são cópia dos ícones do mockup.
- O teste de Tasks coberto automaticamente verifica o estado oculto na
  ativação; o re-show real do dock nativo em ambiente offscreen travou o
  processo do FreeCAD e não foi automatizado — o guard por sinal está no
  código, mas a reabertura por comando nativo deve ser conferida em desktop
  com GL.
- A faixa é rolável horizontalmente; não foi adicionado botão de recolher
  (minimizar) a faixa inteira nem testada em outros fatores de escala além
  do cenário lógico 1093×614.

### E7 — Estratégias simplificadas (FEITO com parciais)

**Feito**
- **Rest 2D por diferença de áreas**: em contorno fechado com
  `rest_machining`/`rest_tool_diameter`, `generate_contour_toolpath` monta as
  faces OCC dos offsets atual e da ferramenta anterior, faz `cut` booleano
  (área residual `rest_boolean_area`), extrai os laços (`rest_boolean_loops`)
  e emite passes marcados `rest_boolean=True`; mantém os laços locais de canto
  (`rest_corners`) por compatibilidade. Teste `tests/test_e7.py`.
- **Pré-furação como operação separada**: em operação real do documento,
  `apply_pre_drill_entry` cria/reaproveita uma operação `mill_drill` irmã
  (“Pré-furação — <op>”) com **ferramenta própria** (`FcamTool` de broca
  menor, número livre, nome “Pré-furo Ø…”) e ciclo pica-pau no ponto de
  entrada; `result['pre_drill']` traz `separate_operation`, `operation`,
  `tool`, `ok`. Regenerar a mãe reutiliza operação/ferramenta (sem duplicar).
  Para operação temporária de prévia (fora do documento) mantém o prefixo no
  resultado. Teste `test_p6` atualizado e `test_e7` confirma operação/ferramenta
  filhas e reutilização.
- **Trace/Engrave com offset pela normal da superfície**: novo
  `_tess_triangles`/`_surface_normal_at` em `fcam/strategies_extra.py` obtém a
  normal da malha triangulada do modelo no ponto (em coordenadas globais,
  convertendo para WCS) quando o ponto está sobre/pouco acima da superfície
  (<= 0,75 mm); Trace desloca por `normal * trace_offset` (não só Z) e
  Engrave desloca cada passada por `-normal * profundidade`; se a curva está
  longe do modelo, cai na normal +Z (compatibilidade). Metadado
  `surface_normal_offset`. Teste em cunha inclinada confirma deslocamento em X
  e Z e variação proporcional à profundidade no Engrave.
- **Pencil/Sobra 3D**: `_feature_edge_chains_info` classifica arestas de canto
  em convexas/concavas (`convex_edges`, `concave_edges`), conta cadeias
  fechadas (`closed_chains`) e mantém suavização/tolerância; Sobra 3D expõe
  `rest_algorithm='drop_cutter_difference'`, `rest_samples`, tolerância e
  suavização. Teste `tests/test_e7.py` valida metadados e geração.
- **Tolerância/suavização uniformes**: UI mostra Tolerância e Suavização em
  todas as estratégias (inclusive torno/fio/furação); `generate_operation`
  registra `tolerance`/`smoothing` no resultado; perfis do fio aplicam
  `_apply_smoothing` (contorno/4 eixos/sem retalho) e o torno aplica
  simplificação RDP em trechos lineares de corte quando tolerância > 0,01 ou
  há suavização (`_smooth_lathe_result`). Teste `test_p6` atualizado.
- **Editor de modelos de furação com vários passos**: novo
  `fcam/drill_template_editor.py` (`DrillTemplateEditorDialog`) com lista de
  modelos, tabela de passos (papel spot/drill/thread, ciclo, Ø, peck, dwell),
  adicionar/remover/subir/descer, salvar/excluir; `template_from_rows` em
  `drill_templates.py` monta o JSON de operações; botão **Editar modelos…** no
  painel de furação recarrega a lista de salvos. Testes `test_e7` (3 passos
  salvos/recarregados) e `ui_smoke` (diálogo adiciona 3 passos, salva e o
  botão aparece no painel).
- Testes: `tests/test_e7.py` (4 casos), `test_p6`, `test_mill3d`, `test_wire`,
  `test_lathe`, `test_toolpath` verdes; `scripts/test_ui.sh` OK.

**Parcial / não feito**
- **Rest 2D** booleano foi aplicado ao contorno fechado (2D); Cavidade/Adaptive
  ainda não expõem rest machining por diferença de áreas (controles continuam
  no grupo do contorno).
- **Pré-furação** usa ferramenta própria criada como broca de metade do
  diâmetro da ferramenta-mãe (ou `pre_drill_tool_diameter`), não escolhe uma
  broca da biblioteca; a prévia temporária (operação nova antes de salvar)
  ainda usa mergulhos no próprio percurso.
- **Trace/Engrave**: a normal vem da malha tessellada do modelo (deflexão 0,5)
  e só é usada quando o ponto está a até 0,75 mm da superfície; curvas
  flutuantes continuam com offset em Z. Suavização segue em XY.
- **Pencil/Sobra 3D**: Pencil segue arestas de canto da malha (agora
  classificadas) e Sobra 3D é diferença por drop-cutter/altura; não é
  reconstrução volumétrica completa de todas as regiões de sobra 3D.
- **Tolerância/suavização**: estratégias 3D/torno/fio têm tratamentos
  próprios (malha/amostragem, RDP no torno, simplificação do perfil no fio);
  não é o mesmo filtro cordal aplicado a todos os movimentos; Furação/Bore/Rosca
  não usam suavização geométrica.
- **Editor de modelos**: edita papel/ciclo/Ø/peck/dwell por passo com dados de
  corte padrão (mild_steel); não edita RPM/avanço/refrigeração por passo.

### E6 — Fio (FEITO)

**Feito**
- **Ponto de sincronismo 4 eixos clicável**: novo bloco no painel
  (`wire_sync_widget`, visível para `wire_4axis`): botão **Escolher ponto de
  sincronismo…**, rótulo com X/Y em WCS e **Limpar**. Usa o seletor não modal
  (`_pending_pick=("wire_sync","sync")` no fluxo `done(2)` ou
  `pick_point_nonmodal`), grava `geometry.sync_point = {x,y,z,label,ref}` e o
  gerador 4 eixos sincroniza os perfis nesse ponto. Teste em `ui_smoke`.
- **Canto cônico com compensação geométrica**: `wire_geo.round_closed_corners`
  substitui cantos vivos por arcos (Bézier amostrada) no perfil de base do
  `wire_taper` quando `wire_corner_treatment == "conical"` e há ângulo; raio de
  compensação `max(raio+gap, |delta|/2)`; metadados
  `corner_compensation {applied, radius, corners, delta, treatment}`. Teste
  confirma `applied`, cantos >= 4 e mais movimentos que o modo `sharp`,
  mantendo a diferença entre planos do teste W2.
- **Canto menor que o offset marcado no viewport**:
  `wire_geo.small_arc_info_in_refs` localiza arcos/fillets com raio < offset e
  devolve `corner_marks {x,y,z,radius,offset,ref}` no resultado; o aviso já
  existente continua. `viewport.show_toolpath` lê `corner_marks` da operação e
  cria o objeto temporário **Cantos críticos** (círculo + cruz vermelhos) no
  grupo Trajetória, removido junto com a prévia. Probe em GUI offscreen
  confirmou o objeto criado para pino Ø0,6 com fio Ø0,5.
- **No-core incompleto**: ao atingir `wire_nocore_max_passes` sem consumir o
  miolo, o resultado traz `incomplete=True` e `incomplete_reason` (além de
  `core_consumed=False` e aviso). `wire_post.incomplete_gcode_reason` alimenta
  confirmação `QMessageBox.question` antes do G-code na janela de operação
  (`_on_post_gcode`) e no comando da bancada (`PostFanucCommand`); “Não”
  cancela. O G-code de fio incompleto recebe comentário `(AVISO: ...)`.
- Testes: `tests/test_wire.py` +2 (marcas/compensação/no-core incompleto),
  `tests/ui_smoke.py` + widget de sincronismo; `scripts/test_ui.sh` OK.

**Parcial / não feito**
- A compensação de canto cônico é um arredondamento geométrico do perfil
  (Bézier), não um modelo de inserto/raio de canto específico de cada máquina;
  o pós continua emitindo G51/G52 conforme modo/referência.
- O marcador de canto é um cruz/círculo no plano Z do topo da peça (sem texto
  no viewport; o aviso textual na barra/status traz raio e offset).
- A confirmação de G-code incompleto foi testada pela API/helper e compilação
  do fluxo; o clique no diálogo em si não tem teste automatizado de GUI.

### E4 — Mover operação para outro Setup (FEITO)

**Feito**
- `fcam/document.py::move_operation_to_setup(operation, setup)`: valida que o
  destino pertence ao mesmo trabalho CAM, que é um `FcamSetup` e que a família
  (`operations.op_family`) é compatível (Milling/MillTurn, Turning/MillTurn ou
  Wire); troca `operation.Setup`, recalcula a trajetória no WCS/estoque/modelo
  do novo Setup (`regenerate_operation`) e devolve `{ok, setup, old_setup,
  result, error}`. Em falha de recálculo a operação fica no Setup de destino
  com status **Erro**/mensagem para correção e o erro é avisado.
- Menu de contexto na árvore (`FcamOperationViewProvider.setupContextMenu`)
  ganhou **Mover para setup** com um item para cada Setup compatível do
  trabalho, exceto o atual; método `_move_operation_to_setup` mostra
  `QMessageBox.warning` + Console quando não é possível.
- Teste `tests/test_document.py::test_e4_move_operation_to_setup_recalculates_and_warns`:
  recusa Setup de torno incompatível sem alterar a operação; move para Setup 2
  com origem X+5 e verifica nova origem da trajetória; Setup compatível sem
  modelo move e retorna aviso/status Erro.

**Parcial / não feito**
- O alerta de falha usa caixa modal na GUI; o teste de núcleo cobre a API e a
  validação, não o clique no menu da árvore em ambiente com GL real.
- A operação continua no Setup de destino quando o recálculo falha (não volta
  automaticamente ao Setup anterior).

### E5 — Comparação com a peça (FEITO — fresamento 3x e torno)

**Feito**
- Novo `fcam/sim/compare.py`:
  - **Fresamento 3 eixos**: `heightmap_target` rasteriza a malha triangulada
    da peça sobre a grade do mapa de alturas (altura superior por célula);
    `classify_heightmap` marca **verde** (dentro da tolerância), **azul**
    (sobremetal restante acima da peça ou material restante onde a peça não
    tem superfície) e **vermelho** (invasão: superfície restante abaixo do
    topo da peça além da tolerância), com estatísticas %.
  - **Torno**: `lathe_target` fatia a peça (`Shape.slice` em cada Z do
    `LatheRemoval`), obtendo raio externo/interno alvo; `classify_lathe` compara
    `outer`/`inner` restantes por fatia: azul se sobra raio externo ou falta
    raio interno, vermelho se cortou abaixo do externo alvo ou além do interno
    alvo, verde caso contrário.
  - Cores: `OK_COLOR` (0,18;0,78;0,42), `STOCK_COLOR` (0,20;0,52;0,95),
    `GOUGE_COLOR` (0,90;0,18;0,18). `HeightmapRemoval.mesh(cell_colors=...)` e
    `LatheRemoval.mesh(slice_colors=...)` aceitam as cores de comparação.
- Painel de simulação ganhou seção **COMPARAÇÃO**: checkbox **Comparar com a
  peça**, spin de **tolerância** (0,001–10 mm, padrão 0,05 mm) e rótulo com
  porcentagens verde/azul/vermelho; `Simulation3DSession.set_compare(enabled,
  tolerance)` / `_compute_compare` / `_refresh_material_scene` aplicam a malha
  colorida ao bruto restante e atualizam ao mover o ponto; alvo da peça é
  cacheado por material/peça/resolução.
- Testes: `tests/test_sim.py` (verde/azul/vermelho, tolerância absorvendo
  desvio, malha colorida, alvo e classificação do torno) e `tests/gui_smoke.py`
  (liga/desliga comparação na sessão 3D, estatísticas, rótulo e spin de
  tolerância). `scripts/test_gui.sh` OK, `scripts/test_ui.sh` OK.

**Parcial / não feito**
- Fresamento 3D representa só o topo por coluna (mapa de alturas); rebaixos e
  superfícies verticais ficam fora da comparação volumétrica. No torno a peça
  é comparada por fatias Z do perfil externo/interno (adequado a peças
  axisimétricas; peça não revolvida usa a fatia como aproximação).
- A tolerância é absoluta em mm (não relativa) e a comparação não altera o
  documento; é só visualização/estatística.

### E3 — Prévia ao vivo (FEITO)

**Feito**
- `OperationDialog` (operação nova) agenda uma prévia automática com
  **debounce de 280 ms** (`showEvent` + `_on_changed`); cada mudança reinicia o
  timer e incrementa um token, cancelando o agendamento anterior. A geração usa
  `_PreviewOperation`/`_PreviewProxy` em memória (mesmos parâmetros/geometria do
  painel, sem adicionar operação ao documento) e desenha no viewport via
  `viewport.show_toolpath` com a operação temporária `__FcamLivePreview__`.
- Ao **Cancelar/fechar** (ou aceitar), o timer para, a prévia temporária é
  removida (`viewport.clear_toolpath`) e o grupo “Trajetória” + objetos
  temporários saem do documento. A operação real só é criada ao salvar.
- Testes: `tests/ui_smoke.py::main_e3_live_preview` (muda passo lateral 2→8,
  confirma menos movimentos na prévia, documento inalterado e prévia limpa no
  reject); `tests/gui_smoke.py` cria a prévia na vista real (grupo/objetos
  temporários aparecem) e confirma que Cancelar restaura exatamente a lista de
  objetos do documento. `scripts/test_ui.sh` OK, `scripts/test_gui.sh` OK.

**Parcial / não feito**
- A geração da prévia roda na thread da interface e não pode ser interrompida
  no meio de uma chamada C++ longa; o debounce cancela cálculos agendados e
  ignora resultado de token antigo, mas não há worker assíncrono.
- A prévia ao vivo é para operação nova; operação existente continua exibindo a
  última trajetória gerada até salvar/regenerar.

### E2 — Editar geometrias item a item (FEITO)

**Feito**
- **Lista item a item** (`fcam/operation_editor.py`): a lista de geometrias
  extras mostra cada referência (Cut Area / Wall Geometry / Check / Trim
  Boundary) individualmente, com seleção e botões **Remover item** e
  **Substituir item…**; substituir reabre o seletor não modal para o grupo e
  troca só a referência escolhida. A lista persiste no JSON da operação
  (`geometry`) e é reconstruída ao reabrir o painel (teste de UI remove,
  substitui, salva numa operação e reabre conferindo a seleção).
- **Grupos estendidos**: Cavidade 2D, Adaptive, Contorno 2D, Chanfro e Canal
  mostram os quatro grupos; Fio mostra apenas Check/Evitar e Trim Boundary
  (`extra_groups_for_kind`). Validação aceita Cut Area como geometria da
  cavidade/Adaptive.
- **Efeito no percurso** (`fcam/toolpath.py`):
  - Cut Area pode definir a geometria da cavidade/Adaptive (quando presente,
    substitui a seleção primária); Check/Evitar e Trim Boundary são aplicados
    aos movimentos 2D/Fio por máscara em XY (`_apply_extra_move_masks`):
    o centro da ferramenta fica dentro de Cut Area/Trim (recuado pelo raio) e
    fora de Check/Trim-islands (expandidos por raio + Wall Stock), com
    retração/mergulho seguros ao recortar trechos.
  - Testes de bolsão mostram que Check no centro elimina o miolo e Trim
    Boundary limita o percurso; Cut Area sem contorno primário gera a cavidade.
- **Fora da área com ilhas aninhadas**: em `boundary_side="outside"`, laços
  selecionados aninhados são classificados por profundidade: ilhas externas
  ficam protegidas, laços ímpares (furos dentro de ilha) viram regiões
  usináveis próprias e ilhas dentro deles voltam a ser protegidas. Teste com
  ilha 30×30 e furo 12×12 no centro gera 2 cavidades e corta dentro do furo.
- Testes: `tests/test_nx_features.py` (+ máscaras/Check/Trim/ninhadas),
  `tests/ui_smoke.py` (+ remover/substituir/reabrir); `scripts/test.sh`
  122 testes OK, `scripts/test_ui.sh` OK.

**Parcial / não feito**
- O recorte de Check/Trim/Cut Area em Cavidade/Adaptive/Contorno/Fio é por
  posição de ponto na máscara (substitui movimentos desalinhados por
  retração/mergulho), não é interseção booleana de polígonos; em laços que
  cruzam parcialmente o limite, o trecho fora é removido em vez de recortado
  na borda exata.
- Wall Geometry manual nessa extensão é persistida/selecionada, mas continua
  sem efeito geométrico próprio além de Wall Stock (como já registrado).
- Facear/3D continuam com o recorte nativo por linhas de passe; a máscara
  genérica não é aplicada neles para não duplicar o recorte.
- `scripts/test_ui.sh` aumenta um pouco com o teste de reabrir operação; os
  tempos seguem registrados no E0.

### E1 — Confiança na colisão (FEITO)

**Feito**
- **Subdivisão da amostragem** (`fcam/sim/pathcheck.py`): a varredura deixou
  de checar só pontos discretos e agora subdivide cada segmento em passos
  `min(Ø ferramenta × 0,25, espessura mínima × 0,5)` (espessura mínima padrão
  0,3 mm, ajustável em `PathCollisionScanner`/`scan_session_path`). A checa
  corte, haste e suporte contra a peça, haste/suporte contra o bruto restante
  e rápidos por segmento; descarte por caixa delimitadora evita OCC longe da
  peça. Teste com **aleta de 0,3 mm no meio de um movimento de 20 mm** (só
  dois pontos no percurso) acusa `Corte invade a peça`, e uma aleta fora do
  caminho não gera falso positivo.
- **Torno contra o bruto restante** (`fcam/sim/material.py`,
  `fcam/sim/pathcheck.py`): `LatheRemoval.profile_at/inner_at`; a varredura
  usa o perfil externo/interno restante na altura Z da pose para colidir
  suporte/haste e para rápidos (coordenadas WCS raio × Z). Em
  `scan_session_path`, o material do torno (e o mapa de alturas) é aplicado
  ponto a ponto durante a varredura, então um corte remove o bruto antes dos
  movimentos seguintes. Testes: após usinar raio 20→12 em Z=-5, suporte em
  raio 15 não colide (com bruto inicial 20 colidiria), em raio 11 colide;
  rápido 15→13 não atravessa, 15→11 atravessa; sessão com corte seguido de
  rápido 15→11 acusa rápido só no segundo movimento.
- **Cancelar em geração longa**: `GenerationCancelled` em
  `fcam/toolpath.py`; `report_progress` propaga o cancelamento; o
  `QProgressDialog` do `OperationDialog` agora tem botão **Cancelar** (modal,
  eventos processados para o clique funcionar) e, ao cancelar, a operação é
  salva como **Rascunho** com “Geração cancelada pelo usuário.” em vez de
  erro. Teste de núcleo cancela no callback e confirma `cancelled`/status;
  teste de UI clica o botão e confirma `GenerationCancelled`.
- **Cancelar em verificação longa**: `PathScanCancelled` e callback de
  progresso opcional em `PathCollisionScanner`/`scan_session_path`; a
  verificação V4 da `Simulation3DSession` mostra `QProgressDialog` com
  **Cancelar** (após 120 ms; modal) e, se cancelar, limpa a lista e informa
  “Verificação cancelada pelo usuário.” no tooltip. Teste de núcleo cancela
  a varredura cooperativamente e confirma a exceção.
- Testes: `tests/test_sim.py` (+2), `tests/test_nx_features.py` (+ cancel),
  `tests/ui_smoke.py` (+ botão Cancelar); `scripts/test.sh` 121 testes OK,
  `scripts/test_ui.sh` OK, `scripts/test_gui.sh` OK.

**Parcial / não feito**
- O passo fino é por segmentos lineares entre pontos do percurso (arcos já
  vêm subdivididos pelo `build_path`); não há colisão por volume varrido
  contínuo. O parâmetro de espessura mínima é de API, ainda sem campo na UI.
- No torno, a colisão de suporte/haste usa o perfil no Z da amostra (não a
  envoltória completa do inserto/suporte em 3D) e a checagem contra a peça
  continua por sólidos temporários do OpenCascade.
- Cancelar durante uma chamada única do C++ (`area.Adaptive2d.Execute`) só
  tem efeito no próximo ponto de progresso; o C++ não interrompe no meio.
  `GenerationCancelled` interrompe apenas onde `report_progress` é chamado.
- Cancelar a verificação V4 deixa a lista vazia (sem ocorrências parciais).
- Ainda sem teste em máquina CNC real.

### E0 — Testes de interface (FEITO; `docs/PENDENCIAS_V2.md`)

**Feito**
- **Causa do `gui_smoke.py:381`**: a asserção exigia `verify_session._widget` e
  `_event_installed` mesmo em ambiente offscreen sem viewport 3D/GL, onde
  `ActiveView` pode não existir. Em `fcam/sim/verify.py`, `_resolve_active_view`
  agora tenta novamente após processar eventos quando a vista aparece tarde.
  Em `tests/gui_smoke.py`, quando há `ActiveView.graphicsView()` a checagem
  continua obrigatória (widget, eventos, projeção dentro do viewport e clique);
  só quando não há vista gráfica alguma o teste valida a sessão/barra sem
  widget. Em ambiente offscreen sem GL local o widget existe e o teste continua
  exercitando projeção/clique.
- **`ui_smoke.py`**: nenhum travamento reproduzido aqui; adicionei tempo por
  etapa (`[ui_smoke] <etapa>: <s>s`) e proteção contra `QMessageBox` modal no
  teste de tolerâncias/boundary (qualquer aviso inesperado falha rápido em vez
  de abrir diálogo e prender o processo). Neste ambiente a etapa mais lenta é
  `main_editors` (~9,3 s); o script inteiro leva ~31 s (não 400 s).
- Tempos medidos neste ambiente (offscreen, FreeCAD 26.3 snap):
  `scripts/test_ui.sh` ~31 s; `scripts/test_gui.sh` ~15 s;
  `scripts/test.sh` 119 testes ~145–153 s.
- Testes: `scripts/test_ui.sh` OK, `scripts/test_gui.sh` OK,
  `scripts/test.sh` 119 OK.

**Parcial / não feito**
- O pipeline com `QT_QPA_PLATFORM` diferente/GL real não foi executado; a
  lógica cobre os dois casos (com e sem viewport 3D).

### Ciclo de correções de simulação, seleção, setup e usabilidade (FEITO)

**Feito**
- **Simulação mais leve e responsiva** (`fcam/sim/material.py`,
  `collision.py`, `playback.py`, `pathcheck.py`, `scene.py`, `verify.py`,
  `info.py`):
  - Remoção de material do mapa de alturas vetorizada em numpy (carimbo do
    disco da ferramenta e malha); snapshots corrigidos (estado do índice
    certo, orçamento de memória e stride adaptativo) e cache de topologia.
  - Malha de material e ferramenta reaproveitam nós Coin (atualiza só
    coordenadas/cor/translação; sem retesselar a ferramenta a cada passo).
  - `check_tool_collision` faz descarte por caixa delimitadora, pode pular o
    volume de corte e distâncias quando não interessam à simulação; V4 usa
    caminho rápido e não recalcula o rápido duas vezes.
  - Resolução inicial adaptativa pelo tamanho do bruto (limita malha em
    brutos grandes; spin continua ajustável) e abertura sem o teste síncrono
    da OpenCamLib (o aviso de OCL saiu do painel de simulação, que não usa
    OCL). Inicialização de 3,3 s para ~0,2–0,6 s e passo típico de pontos de
    ~0,1 s para ~0,006–0,02 s (medidos em probe offscreen com 93 pontos;
    o caminho de scan caiu de 1,6 s para ~0,25–0,4 s).
  - Painel de simulação opaco (`WA_StyledBackground`), compacto (grade de
    checks em 2 colunas, rádios da trajetória em linha, sem faixa/estouro de
    altura) e ancorado no viewport 3D; barra de reprodução com ícones SVG
    em cache; aviso de material curto.
  - Barra de informação inferior corrigida: rótulos com largura/elipse
    correta, fundo opaco, ancorada dentro do viewport (não sobre a barra de
    status nativa); botão **Copiar** com tooltip explicando que copia os
    dados da posição atual; tooltip na faixa inteira.
  - **Verificar posição**: o widget usado agora é o `viewport` real do
    `QGraphicsView` (antes era `None`), então projeção, clique no percurso,
    evento de mouse/teclas e posicionamento da ferramenta funcionam; overlays
    ficam dentro do viewport.
  - **Painel Simular da janela de operação** agora salva/fecha o painel e
    abre a simulação 3D nova (antes abria o diálogo 2D antigo).
  - **Painel nativo Tasks** do FreeCAD é escondido somente enquanto a
    bancada FCam está ativa e restaurado ao trocar de bancada
    (`fcam/ribbon.py`).
- **Geometria e seleção** (`fcam/operation_params.py`, `operation_editor.py`,
  `toolpath.py`, `mill3d/workspace.py`, `wire`):
  - **Lado da boundary** (`boundary_side`: Dentro da área / Fora da área)
    para **Bolsão 2D e Adaptive**, na tela da operação e na janela de
    seleção; no modo Fora da área a face/contorno vira ilha protegida e a
    usinagem é gerada ao redor dentro do contorno do bruto (testado com
    cavidade de face de fundo; percursos dentro ±7 mm vs. fora até ±47 mm).
  - **Sentido de corte** mantido na tela da operação e no seletor; contorno
    continua com **Fora/Dentro/Sobre** (diferente de bolsão/desbaste).
  - Tipos do seletor: **Contorno fechado (closed chain)** e **Cadeia aberta
    (open chain)**; no modo aberto uma aresta única não é expandida em laço
    fechado (`chain_mode="open"` persistido em `geometry.contour` e respeitado
    por contorno/bolsão/3D/fio).
  - **Tolerâncias**: `DefaultTolerance` (acabamento, padrão 0,01 mm) e
    `RoughingTolerance` (desbaste, padrão 0,03 mm) no Setup (documento + aba
    Setup); na nova operação o campo Tolerância vem do Setup pelo tipo
    (Bolsão/Adaptive/Desbaste 3D usam desbaste; contorno/Facear usam
    acabamento) e pode ser ajustado; troca de estratégia sugere o novo valor
    enquanto não editado manualmente. Referência nos PDFs NX
    (`Intol/Outtol`, 0,03 mm aeronáutico) registrada em
    `docs/REFERENCIA_NX_FUSION.md`.
  - Combos do seletor recebem `style_all_combos` (corrige o lado do corte
    apagado até o hover).
- **Gerenciador de ferramentas**: após **Inserir no documento**, as marcações
  são limpas e o botão volta a ficar desabilitado/apagado, evitando inserir
  as mesmas ferramentas de novo no setup.
- **Criar/Salvar operação**: barra de progresso modal (`QProgressDialog`)
  aparece se a geração passar de ~0,1 s, com cursor de espera e callback de
  progresso (`fcam/toolpath.py::report_progress`) em passos de bolsão,
  Adaptive e área C++; eventos são processados sem aceitar cliques.
- **Testes**: `tests/test_nx_features.py` (+5 casos: boundary fora/aberto,
  tolerâncias/progresso), `tests/ui_smoke.py` (barra de info, tolerância/
  boundary/cadeia aberta, inserir desmarca), `tests/gui_smoke.py` (widget do
  viewport/projeção/clique do Verificar posição e Tasks oculto).
  `scripts/test_ui.sh` OK, `scripts/test_gui.sh` OK, `scripts/test.sh`
  com 119 testes OK.

**Parcial / não feito**
- O teste de clique do Verificar posição valida o alvo pelo viewport e usa
  projeção matemática da câmera (sem picking por pixel/GL real, ainda
  indisponível neste offscreen); a ferramenta é desenhada por malha Coin
  cacheada, mas não há captura visual do viewport 3D sem contexto GL.
- O aviso de OpenCamLib continua no gerador 3D quando ele é chamado; não
  aparece mais no painel de simulação (que usa o mapa de alturas próprio).
- Em área C++ (`area.Adaptive2d`), o progresso atualiza antes/depois do
  `Execute`; durante uma chamada única muito longa o cursor/barra fica
  visível, mas o C++ não informa progresso interno.
- `boundary_side="outside"` usa o bruto do Setup (ou contorno do bruto
  selecionado); não trata ainda ilhas aninhadas dentro da face protegida.
- A fonte de alarme de snapshots usa orçamento de memória; para caminhos
  enormes o rewind pode reaplicar alguns pontos entre snapshots.
- Tasks é ocultado ao ativar a bancada e restaurado ao sair; se outro comando
  nativo reabrir o dock dentro da bancada, ele pode reaparecer.
- Testes em máquina CNC real continuam fora deste ambiente.

### Parte 1 — Abas como no Fusion (FEITO)

**Feito**
- Nova faixa `fcam/ribbon.py`: `QToolBar` com `QTabWidget` de três abas
  (**Fresamento**, **Torneamento**, **Fio (erosão)**), grupos com botões
  grandes (quantidade visível conforme o mockup; ver ajuste pós-P6 abaixo),
  menu `▾` para itens excedentes, separadores e nomes de grupo embaixo.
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
  (`wire_contour`, `wire_nocore`, `wire_taper`, `wire_4axis`) foram
  habilitadas na Parte 4 (W1–W4).
- Ícone próprio para cada estratégia em `resources/icons/` (20 novos SVGs
  com selo visual distinto, derivados do estilo atual).
- Menu da bancada: `Fcam CAM > Fresamento > 2D / 3D / Furação`,
  `Fcam CAM > Torneamento`, `Fcam CAM > Fio`.
- A faixa é montada em `FcamWorkbench.Activated()` e removida em
  `Deactivated()`.
- Testes: `tests/gui_smoke.py` (abas, grupos, menu, comandos, troca de
  bancada esconde/mostra a faixa, captura opcional das três abas) e
  `tests/ui_smoke.py` (`main_ribbon_family_filter`: filtros de tipo, setup,
  ferramenta e painel de fio; setup padrão por tipo; troca de setup ativo
  compatível; cancelamento do setup não cria operação).

**Parcial / não feito**
- O layout da faixa é próprio e mais simples que o mockup (sem os ícones
  ilustrativos exatos e sem a barra de status de bancada do mockup).
- Comandos de fio foram habilitados na Parte 4 (W1–W4).

**Decisões**
- O tema claro atual do FreeCAD foi preservado; a faixa usa o mesmo estilo
  claro (fundo `#F8FAFC`, azul `#0B6FD6`) em vez de tentar imitar bitmap por
  bitmap o mockup.
- Estratégias de fio só foram habilitadas depois de gerar percurso (Parte 4).
- `Fcam_NewOperation` original foi mantido para compatibilidade.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.
- Capturas finais: `docs/capturas/1_aba_fresamento.png`,
  `docs/capturas/2_aba_torneamento.png`, `docs/capturas/3_aba_fio.png`
  (ver seção “Ajuste da faixa de abas e novas capturas”).

### Parte 2 — V1: verificar posição (FEITO)

**Feito**
- Novo pacote `fcam/sim/`:
  - `path.py`: interpolação de retas, arcos G2/G3 (planos XY e XZ do torno)
    e hélices/rosca; `point_on_move`, `build_path`, `nearest_path_point`
    (clique a até 8 px, interpola no ponto clicado do segmento, não só no
    vértice), `move_info` (operação, ferramenta, ponto, tipo, F, S).
  - `collision.py`: sólidos 3D temporários da ferramenta por revolução
    (reta, esférica, toroidal, broca, chanfro; pescoço, haste e suporte; no
    torno inserto + suporte), colisão na posição: corte por volume comum
    acima da tolerância, haste/suporte por qualquer toque; distâncias até a
    peça; `ensure_holder` pede as dimensões do suporte se a biblioteca não as
    tiver (sem alterar o documento).
  - `scene.py`: nós temporários Coin3D (`SoSeparator`/`SoSwitch`) na vista
    do FreeCAD, removidos no `cleanup()`; peça, bruto transparente,
    trajetória e ferramenta com cores por componente (vermelho ao colidir).
  - `info.py`: barra escura inferior (Operação | Ferramenta | Ponto | Corte |
    coordenadas | F | S | colisão) com botão Copiar; no torno X em diâmetro
    e Z.
  - `verify.py`: `VerifyPositionSession`/`verify_position` com clique no
    percurso, setas ←/→, Esc, dica flutuante, clique fora do percurso tenta
    pegar coordenadas/face via `getObjectInfo`, sem bloquear rotação/zoom.
- Comando `Fcam_VerifyPosition` registrado e ligado às duas abas de ações
  (Fresamento/Torneamento; Fio idem, pois é o mesmo verificador).
- Testes: `tests/test_sim.py` (meio de reta e de arco, hélice com Z, colisão
  tangente sem colisão, invasão 0,5 mm como colisão de corte, parede alta
  como colisão de haste/suporte, sólidos de torno) e `tests/gui_smoke.py`
  (barra de informação, navegação, fechar sem criar objetos no documento).
- `scripts/test.sh`: 96 testes OK; `scripts/test_ui.sh` e
  `scripts/test_gui.sh` OK.

**Parcial / não feito**
- A projeção usa câmera perspectiva/ortográfica do Coin por cálculo próprio;
  em vista sem GL/offscreen o teste cobre a matemática de projeção/seleção e
  a barra, não o picking real por pixel em tela física.
- Clique na peça via `getObjectInfo` depende do FreeCAD; se indisponível,
  simplesmente não mostra o ponto clicado.
- Captura visual real do V1 na tela ainda a gerar junto com V2 (pendente de
  ambiente com GL; capturas offscreen podem sair sem contexto 3D).

**Decisões**
- Colisão de corte usa volume comum > 1e-3 mm³ (tangência não colide);
  haste/suporte colidem ao toque (distância ≤ 1e-4 ou volume > 1e-7).
- O verificador não altera o documento: sólidos Coin são temporários e o
  suporte informado fica só na sessão.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 2 — V2: simulação 3D com painel (FEITO)

**Feito**
- `fcam/sim/playback.py`:
  - `Simulation3DSession` na vista do FreeCAD (nós temporários Coin3D)
    com painel flutuante à direita (`SimControlPanel`): Mostrar (Ferramenta,
    Haste, Suporte, Peça, Bruto), Bruto (Sólido/Transparente/Oculto),
    Trajetória (Toda/Até a posição atual/Oculta), mostrar rápidos e Alcance
    (Operação selecionada / Todas as operações do setup em ordem).
  - Barra de reprodução (`SimPlaybackBar`): Início, voltar um, Play/Pausa,
    avançar um, Fim, slider de posição e velocidade (0,25x–50x), com
    temporizador e parada no fim.
  - Barra de informação do V1 reutilizada, com coordenadas WCS e colisão na
    posição; no torno X em diâmetro.
  - `simulate_3d` fecha a sessão anterior antes de abrir outra; `close`
    remove painel, barra, barra de informação e nós Coin3D.
- `Fcam_Simulate` agora abre a simulação 3D (a classe legada
  `SimulationDialog` foi mantida compatível para testes/chamadas antigas,
  sem ser usada pelo comando).
- Testes: `tests/gui_smoke.py` verifica painel, checkboxes/radios
  (incluindo switches Coin3D quando disponíveis), trajetória até a posição,
  rápidos, botões de navegação, slider, velocidade, play/pausa, troca de
  alcance para duas operações do setup e fechamento.

**Parcial / não feito**
- O painel é um overlay Qt próprio, não um dock nativo do FreeCAD; o layout
  segue o mockup (painel branco à direita e barra de reprodução embaixo).
- O alcance “Todas as operações do setup” considera operações `Gerada` do
  mesmo Setup; operações em rascunho/erro ficam fora.
- Captura visual real em ambiente com GL ainda pendente de geração (testes
  de GUI rodam offscreen sem contexto GL).

**Decisões**
- Mantida a classe `SimulationDialog` e `PathCanvas` antigos para não
  quebrar chamadas/testes existentes; o comando de simulação e o fluxo novo
  usam `simulate_3d`.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 2 — V3: remoção de material (FEITO)

**Feito**
- `fcam/sim/material.py`:
  - `HeightmapRemoval` (3 eixos) com numpy (fallback puro Python): grade
    XY na resolução escolhida, altura inicial do bruto, remoção pela
    geometria da ferramenta (reta, esférica, toroidal, broca), cores por
    operação (`OP_COLORS`), `color_ids`, snapshots e rewind sem recalcular
    o início; aviso explícito de que o mapa não representa rebaixos.
  - `LatheRemoval`: perfil de raio externo/interno ao longo de Z; corpo de
    revolução temporário (36 segmentos) em coordenadas globais; cores por
    operação; snapshots/rewind.
  - Pontos lineares são interpolados ao longo do movimento (mapa de alturas
    não deixa buracos entre amostras).
- Integração em `Simulation3DSession`/`SimControlPanel`:
  - novo campo **Resolução (mm)** (0,25–20 mm) que recria a grade/perfil e
    reaplica o estado até a posição atual;
  - aviso do mapa de alturas no painel;
  - bruto restante desenhado pela malha colorida (`set_colored_mesh` no
    `CoinScene`, cor por face) respeitando Sólido/Transparente/Oculto;
  - snapshots intermediários a cada 8 pontos; voltar/avançar restaura estado.
- Testes: `tests/test_sim.py` (altura após corte, áreas intocadas, cores por
  operação na malha, snapshots/rewind, aviso de rebaixos, resolução maior
  reduz células, perfil externo/interno do torno e malha girada) e
  `tests/gui_smoke.py` (material ativo, aviso, resolução, snapshots/rewind,
  ocultar bruto desliga a malha colorida).

**Parcial / não feito**
- Mapa de alturas 3 eixos não representa rebaixos (limitação declarada e
  avisada na tela, conforme o documento).
- A malha do torno usa 36 segmentos angulares (visual; não altera cálculo).
- A remoção do torno trata operações externas/internas por heurística de
  tipo de operação; rosqueamento é representado como perfil simplificado.

**Decisões**
- Snapshots a cada 8 pontos + no índice atual equilibram memória e rewind.
- Cores por operação usam paleta fixa de 8 cores cíclicas.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 2 — V4: colisões no percurso inteiro (FEITO/PARCIAL)

**Feito**
- `fcam/sim/pathcheck.py`: `PathCollisionScanner` e `scan_session_path`:
  - rápido/retract atravessando o bruto restante: amostra o segmento contra o
    mapa de alturas restante (resolução do V3) e registra a ocorrência;
  - haste/suporte contra a peça (OpenCascade `common`/`distToShape`) e contra
    o bruto restante (alturas ao redor do raio da haste/suporte);
  - amostragem adaptativa (`stride`) para não explodir em percursos longos;
  - deduplicação de ocorrências consecutivas.
- Integração em `Simulation3DSession` e `SimControlPanel`:
  - seção **OCORRÊNCIAS** com lista clicável; clicar leva a ferramenta ao
    ponto (`goto_issue`);
  - varredura ao abrir a simulação; ferramenta continua colorindo de vermelho
    a parte que colide na posição.
- Testes: `tests/test_sim.py` (rápido atravessando o bruto, haste colidindo
  com bruto restante, suporte colidindo com a peça, índices/labels) e
  `tests/gui_smoke.py` (lista de ocorrências no painel, clique leva ao ponto).

**Parcial / não feito**
- No **torno**, a colisão de haste/suporte no percurso é conferida contra a
  peça (OpenCascade); contra o perfil do bruto restante fica simplificada
  (não testa o perfil girado célula a célula).
- A varredura usa amostragem (`len/220`); colisões muito finas entre amostras
  podem escapar em percursos muito longos.
- O item “Depois: comparação com a peça (verde ok, azul sobra, vermelho
  invasão)” **não foi implementado**; fica registrado como pendência futura.

**Decisões**
- Colisões são calculadas numa segunda instância do material V3 para não
  alterar o estado exibido ao usuário.
- A lista limita a 80 ocorrências e evita repetir o mesmo tipo em pontos
  adjacentes.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 3 — P1: painel e seleção ao vivo (FEITO/PARCIAL)

**Feito**
- `OperationDialog` não fecha mais ao clicar em **Selecionar no modelo**:
  - durante a seleção o diálogo passa temporariamente a não modal
    (`setModal(False)`) e permanece visível; o botão vira **Concluir seleção**;
  - um `QTimer` (150 ms) faz polling da seleção do FreeCAD, atualiza a lista
    de geometria e o resumo/prévia do painel a cada mudança de clique
    (`_apply_selected_contour_refs(..., live=True)`);
  - concluir (ou Esc) volta ao estado modal, mantém o painel aberto e aplica
    a seleção; Cancelar restaura a geometria anterior;
  - `_gui_selected_refs` extrai faces/arestas/sketch ignorando objetos CAM.
- Ligações: `_ramp_form` guardado e visibilidade por estratégia:
  - `helix_diameter_spin` só aparece em contorno/chanfro/canal;
  - `every_pass_check` só em contorno e cavidade;
  - Circular e Adaptive continuam mostrando só tipo/ângulo/comprimento da
    rampa, sem campos sem efeito.
- Testes: `tests/ui_smoke.py::main_p1_live_selection_and_linking_visibility`
  (painel visível/não modal, botão Concluir, atualização da lista em dois
  cliques diferentes, status ao vivo, conclusão sem fechar, campos ocultos
  em Circular/Adaptive e mantidos em Contorno).

**Parcial / não feito**
- A lista de geometria, o resumo e a prévia de ferramenta do painel
  atualizam ao vivo; a **prévia 3D da trajetória no viewport** para uma
  operação nova continua aparecendo somente ao salvar/gerar (para operação
  existente, a prévia salva continua a última gerada). Isso está registrado
  como pendência residual.
- O `ContourSelectionBar` antigo foi mantido para compatibilidade, mas o
  fluxo normal usa o modo ao vivo no próprio painel.

**Decisões**
- Seleção ao vivo por polling (150 ms) em vez de evento customizado do
  FreeCAD, mais seguro para não bloquear o viewport.
- A modalidade original é restaurada ao concluir, preservando o contrato do
  `exec_()` para o fluxo normal de Salvar/Cancelar.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 3 — P2: trecho do perfil do torno e revisão (FEITO)

**Feito**
- **Trecho do perfil no modelo**: `OperationDialog` (Geometria) ganhou
  “Início no modelo…”, “Fim no modelo…” e “Limpar trecho” para `lathe_profile`
  e `lathe_bore`; o ponto clicado é convertido para (raio, z) do torno e
  guardado em `geometry.lathe_profile_trim`; `geo.trim_primitives` recorta
  retas/arcos preservando primitivas e `apply_profile_extensions` estende as
  pontas (`lathe_profile_start_ext` / `lathe_profile_end_ext`).
- **Detecção real de não-revolução**: `validate_axis` aceita peça de eixo Z
  com furo transversal (não confunde mais com eixo errado); `extract_profile`
  detecta superfícies/eixos não-Z (furo transversal/rasgo) e faces planas
  radiais, com avisos específicos na operação.
- **Rebaixos**: `geo.remove_undercuts` remove primitivas com Z voltando a
  subir e mergulhos radiais que retornam ao envelope (ex.: canal circunferencial
  no perfil externo), avisando que o trecho não é usinado no v1.
- **Desbaste e saída 45° revistos**: saída diagonal com `|ΔX| = |ΔZ|` limitada
  ao plano seguro da placa, recuo radial em X e retorno em rápido no Z inicial
  a X seguro (fora do bruto).
- Testes: `tests/test_lathe.py::test_p2_profile_trim_norev_undercut_and_rough_exit`
  (perfil recortado, extensões nas duas pontas, lead_out diagonal 45°, furo
  transversal e bloco avisando não-revolução, rebaixo removido e avisado).

**Parcial / não feito**
- O desbaste continua por intervalos radiais/em Z (algoritmo próprio, não
  usa ciclos G71/G70); a saída 45° foi revista e testada, mas o desbaste não
  foi reescrito para todos os perfis côncavos possíveis.
- A simulação do torno usa o V2/V3 (perfil externo/interno girado); rebaixos
  continuam não representados pelo mapa de alturas (aviso do V3).

**Decisões**
- Início/fim invertidos são reordenados no sentido face → placa com aviso.
- Trecho de rebaixo é omitido do percurso (liga-se o ponto anterior ao
  posterior com avanço) em vez de gerar percurso parcial dentro do rebaixo.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 3 — P3: modelos de furação (FEITO)

**Feito**
- Novo módulo `fcam/drill_templates.py`:
  - arquivo JSON versionado (`fcam-drill-templates` v1) em
    `UserAppData/Fcam/drill_templates.json` (ou caminho fornecido nos
    testes); gravação atômica (`tmp` + `os.replace`); operações
    `list/save/delete` e `template_from_operation`;
  - `builtin_spot_drill_thread_template`: cria a sequência **Centro** (spot,
    ciclo furar + temporização ≥ 0,5 s + profundidade rasa configurável),
    **Furo** (pica-pau) e **Roscar** (macho, G84), cada uma com ferramenta
    própria (reutiliza ferramenta compatível existente ou cria cópia no
    documento);
  - `apply_drill_template`: exige seleção/refs de furos, filtra faixa de
    diâmetro, cria **operações reais** `mill_drill` na árvore, gera a
    trajetória de todas, valida parâmetros antes de criar cada operação e,
    em qualquer falha, remove as operações já criadas (sem sequência parcial
    silenciosa).
- Painel de Furação ganhou **Salvar modelo…** e **Criar sequência do modelo**
  (inclui a sequência Centro + furo + rosca e modelos salvos no combo;
  preserva os presets antigos de ciclo).
- Testes: `tests/test_drill_templates.py` (3 operações reais com ciclos
  drill/peck/tap, 2 furos cada, centro raso com dwell, árvore do trabalho,
  salvar/listar/reutilizar em JSON, persistência em `.FCStd`, rollback com
  parâmetro inválido e erros claros sem seleção/modelo inexistente).

**Parcial / não feito**
- Os modelos salvos guardam ferramenta + passes/cutting/heights atuais (uma
  operação) ou a sequência embutida de três operações; não há ainda um
  editor visual de modelos com múltiplos passos arbitrários.
- UI testa apenas a presença/compatibilidade dos controles; o fluxo de
  salvar/aplicar pela janela é coberto pelo módulo e pelo diálogo indireto.

**Decisões**
- Modelo reutilizável é JSON de dados, não código; ferramentas do modelo são
  recriadas como cópias `FcamTool` no documento (sem alterar a biblioteca).

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 3 — P4: OpenCamLib (FEITO com fallback seguro)

**Feito**
- `fcam/mill3d/base.py`:
  - `drop_cutter_ocl` usa OpenCamLib de verdade quando `opencamlib`/`ocl` está
    disponível: monta `STLSurf`/`Triangle`/`Point`, cortador correspondente
    (`BallCutter`, `CylCutter`, `BullCutter` já com o sobremetal efetivo),
    `PathDropCutter` e `Line`, devolve a ponta no ponto;
  - `waterline_ocl` usa `ocl.Waterline`, `setSTL`, `setCutter`, `setZ` e
    `getLoops`;
  - `drop_cutter` chama o OCL primeiro e só cai no cálculo próprio se o OCL
    não estiver disponível ou falhar;
  - `generate_waterline_toolpath` usa o OCL quando a faixa de inclinação é
    total (0–90°), sem deslocar duas vezes; com filtro de inclinação usa a
    seção filtrada própria;
  - `missing_ocl_warning` diferencia “não instalada” de “instalada mas
    instável/indisponível”; o aviso entra em `warnings` do resultado, na
    mensagem de estado da operação 3D e no painel da simulação.
- **Proteção contra segfault**: neste snap (FreeCAD 26.3) a `opencamlib`
  nativa do sistema derruba o processo com SIGSEGV em `pdc.run()`. Por isso,
  quando o OCL real é detectado (tem `__file__`), um subprocesso de sonda
  testa a biblioteca uma vez; se falhar, o resultado fica em cache e o Fcam
  usa o cálculo próprio avisando na tela, sem derrubar o FreeCAD nem os
  testes. OCL simulada/injetada em testes roda em processo.
- Testes: `tests/test_mill3d.py::test_p4_ocl_backend_mock_fallback_values_and_warning`
  (OCL simulada é chamada de fato em drop-cutter e waterline; fallback sem OCL
  devolve 0,354 na esfera D6 e 1,5 na reta D6 na rampa z=x/2; aviso de
  ausência no resultado e na mensagem da operação).

**Parcial / decisão**
- A comparação com a **biblioteca OCL real** não pôde ser executada neste
  ambiente porque a `.so` instalada segfaulta; a comparação foi feita com o
  OCL simulado + valores analíticos do documento (0,354 e 1,5). Em ambiente
  onde a sonda OCL passar, o caminho real é usado automaticamente.
- Waterline com faixa de inclinação restrita continua no cálculo próprio
  filtrado (para respeitar mínimo/máximo de inclinação).

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`.

### Parte 3 — P5: Adaptive 2D real com `area.Adaptive2d` (FEITO, com ressalva de desempenho)

**Feito**
- Novo `fcam/area_adaptive.py`: monta `STL`/`stock` 2D, chama o
  `area.Adaptive2d()` nativo do FreeCAD (`setSTL`/polígonos, `setCutter` via
  `toolDiameter`, `stepOverFactor`, `tolerance`, `stockToLeave`,
  `helixRamp*Diameter`, `keepToolDownDistRatio`, `opType`), executa
  `Execute(stock2d, path2d, clearedArea, fn)` e traduz `AdaptivePaths`
  (`Cutting`, `LinkClear`, `LinkNotClear`) de volta para o formato neutro.
- `generate_adaptive_toolpath` agora é o caminho principal e usa o
  `area.Adaptive2d` de verdade; se o módulo não existir ou falhar, cai nos
  offsets próprios e registra aviso (`adaptive_backend = offset_fallback`,
  mensagem "indisponível"/"falhou"). Cada região (contorno + ilhas) é passada
  separadamente; múltiplas cavidades são iteradas e somadas.
- Desbaste 3D (`generate_roughing_toolpath`): para cada nível Z e cada vazio
  da seção (paredes ímpares), as ilhas filhas são passadas como keepout ao
  `area.Adaptive2d` (`ClearingInside`, sobremetal `stock_3d` + margem de
  0,05 mm). O resultado 2D é reaproveitado entre níveis Z com a mesma seção
  (cache por geometria/parâmetros) e não é reamostrado pelo drop-cutter.
  O desbaste externo/bruto maior que a peça continua pelos offsets próprios.
- Testes: `tests/test_toolpath.py::test_p5_adaptive_area_multiple_regions_islands_and_fallback`
  (duas cavidades, ilha no fundo; `cavities == 2`, `islands == 1`, cortes nas
  duas regiões, nenhum corte a menos de 2,9 mm da ilha com fresa Ø6,
  `adaptive_backend == area` quando disponível; fallback forçado avisa e
  ainda gera). O teste D4 existente (`test_d4_level_roughing_cavity_with_island`)
  passa usando `area` (log do teste mostra `roughing_backend=area`); `test_loteE...`
  passa com `adaptive_backend=area`.

**Parcial / ressalva**
- **Desempenho**: o `area.Adaptive2d` nativo é usado de fato e o cache evita
  repetir a mesma seção em vários Z, mas neste snap (FreeCAD 26.3, container)
  uma cavidade simples de 30x22 mm com Ø6 e passo 40% levou ~4,3 s por seção
  no C++ (log "Min step size: 10 um"), então o teste D4 (que regenera 4 vezes,
  inclusive com passo 20%) passou de ~5 s para ~90 s. Em geometrias complexas
  o algoritmo nativo tende a compensar; para retângulos simples o offset
  Python próprio ainda é mais rápido. Não foi possível medir ganho de
  velocidade geral neste ambiente.
- No desbaste 3D, a ligação entre percursos do area é feita por retração e
  mergulho (`retract`/`plunge`) em vez de preservar `LinkClear`/`LinkNotClear`
  do C++; a entrada helicoidal existente é mantida no primeiro trecho.
- O desbaste externo (bruto maior que a peça / sem vazios) não usa
  `area.Adaptive2d` (`ClearingOutside`), apenas as cavidades.

**Decisões**
- Em vez de reimplementar o Adaptive, o Fcam delega ao C++ do FreeCAD e só
  converte curvas; um fallback próprio garante operação em FreeCAD sem `area`.
- A margem de 0,05 mm no desbaste 3D evita que a fronteira arredondada do
  Clipper encoste na parede/ilha (o teste de não-invasão usa drop-cutter real).

**Como testar**
- `scripts/test.sh` (105 testes, ~133 s), `scripts/test_ui.sh`,
  `scripts/test_gui.sh`.

### Parte 3 — P6: demais itens (FEITO PARCIAL, com limites declarados)

**Feito**
- **Pré-furação no ponto de entrada**: `passes.pre_drill_entry` + `pre_drill_depth`
  (padrão desligado); `apply_pre_drill_entry` em `fcam/toolpath.py` prefixa o
  percurso de contorno/cavidade/Adaptive com picadas (`plunge`/`retract`) no
  ponto escolhido em Ligações → `entry` (modo absoluto/ponto convertido para
  WCS) ou no primeiro corte; UI ganhou “Pré-furar ponto de entrada” e
  “Profundidade da pré-furação”; resultado traz `pre_drill {x,y,top,bottom}`.
- **Tolerância e suavização**: campos agora visíveis para todas as estratégias
  de fresamento; aplicados em contorno, cavidade, Facear por seleção, Circular,
  Adaptive (limites e tolerância do C++), Trace e Engrave e Pencil 3D;
  `_apply_smoothing` (Douglas-Peucker + Chaikin).
- **Rest machining 2D**: além do passe radial existente, o contorno detecta os
  cantos e gera laços locais no canto em cada nível (marcados
  `corner_rest: true`, `rest_corners` no resultado), com direção livre a partir
  do offset da ferramenta; UI mantém os campos.
- **Arcos G2/G3 em Bore e Roscar**: `_append_helix_arcs` gera arcos
  helicoidais de até 180° com `arc: ccw`, `i`, `j` (centro relativo ao início);
  o pós Fanuc emite `G03 X Y Z I J F` (e G02 quando sense horário). Testes
  existentes de contagem de passes por passo/entradas continuam válidos.
- **Trace e Engrave com compensação**: `compensation` no CAM desloca XY pela
  normal (raio da ferramenta), no controle/desgaste mantém caminho nominal e o
  pós emite `G41/G42 D` + `G40` também para Trace/Engrave; `trace_offset`
  desloca a curva 3D em Z; tolerância/suavização aplicadas; resultado informa
  `compensation`/`compensation_active`.
- **Scallop 3D de crista constante real**: substituiu o Paralelo de passo fixo
  por varredura com passo variável por faixa, calculado pela inclinação local
  do mesh na direção do passo (`s = s0·cosθ`, `s0 = 2√(2Rh−h²)`), com o Z de
  cada ponto pelo drop-cutter real; devolve `variable_step`,
  `scallop_steps`, `scallop_spacing_min/max`, mantendo `stepover` base e
  `scallop_height`.
- **Pencil 3D**: tolerância/suavização nas cadeias de arestas de canto;
  `rest` 3D mantém varredura com ferramenta anterior e limiar.
- Testes: `tests/test_p6.py` (pré-furação WCS/picadas; tolerância em Circular;
  rest com `rest_corners ≥ 4` e movimentos locais; Bore/Rosca com arcos e
  G03/I/J no pós; Trace in_control com G41/G40 e in_computer deslocando ~Ø/2;
  Engrave in_computer; Scallop com passos variáveis ≤ passo base e redução de
  linhas ao aumentar a crista). `scripts/test.sh` 108 testes OK (~148 s),
  `scripts/test_ui.sh` OK.

**Parcial / não feito**
- **Tolerância/suavização “em todas”**: Furação/Bore/Rosca não aplicam Chaikin
  (Bore/Rosca usam arcos nativos); Facear no modo bruto (retângulo/cilindro) não
  tem contorno curvo a suavizar; estratégias 3D de superfície usam tolerância
  de malha/amostragem, não suavização Chaikin 3D; torneamento e fio têm seus
  próprios campos.
- **Rest machining 2D**: não faz diferença booleana da área residual de uma
  ferramenta anterior; gera passes locais nos cantos e mantém o passe radial
  extra (necessário ao teste herdado). Em cavidades (pocket) o rest ainda não
  foi estendido.
- **Trace/Engrave**: o “offset 3D” do Trace é deslocamento vertical em Z
  (`trace_offset`) + compensação lateral XY; não desloca pela normal da
  superfície 3D ponto a ponto. Engrave continua projetando em Z global para os
  níveis de profundidade.
- **Pré-furação**: usa a mesma ferramenta da operação (picadas), não cria uma
  operação de furação separada com broca própria; aplicada a contorno,
  cavidade e Adaptive.
- **Pencil/Sobra 3D completos**: Pencil segue arestas de canto da malha acima
  do ângulo mínimo (convexas e côncavas, sem separar vale/crista) e Sobra 3D
  compara drop-cutter da ferramenta atual com a anterior por varredura; não é
  uma reconstrução volumétrica completa de todas as regiões de sobra.

**Decisões**
- Arcos usam dois semicírculos por volta para evitar círculo completo ambíguo
  em controles Fanuc; o simulador/desenho continua vendo segmentos neutros.
- Scallop variável usa inclinação local por diferenças finitas do drop-cutter,
  que é conservador e funciona com qualquer malha/ferramenta suportada.

**Como testar**
- `scripts/test.sh`, `scripts/test_ui.sh`, `scripts/test_gui.sh`; arquivo
  dedicado `tests/test_p6.py`.

### Ajuste da faixa de abas e novas capturas (pós-P6, antes da Parte 4)

**Feito**
- `fcam/ribbon.py`: botões com ícones 36×36, altura 76 px e largura calculada
  pelo `QFontMetrics` da linha mais longa (sem corte), rótulos curtos em até
  duas linhas (`Novo\ntrabalho`, `Perfil\nexterno`, `Verificar\nposição` etc.)
  e títulos de grupo com altura mínima. Aba `Fio` passou a `Fio (erosão)`
  (igual ao mockup); barra com largura mínima pelo `sizeHint` para não cortar
  grupos. O menu de cada grupo só aparece quando há itens ocultos.
- **Torneamento**: o grupo `Torneamento` agora exibe os **6 botões** (Facear,
  Perfil externo, Mandrilar, Canal, Corte, Rosca), sem menu, como no mockup
  `2_aba_torneamento.png`; `Furar centro` fica no grupo Furação.
- Contagem de botões visíveis alinhada aos mockups: Fresamento 2D mostra 4
  (Adaptive, Cavidade, Facear, Contorno 2D) + menu para os demais; 3D mostra 3
  + menu; Furação mostra 2 + menu; Fio mostra todos os 2+2.
- **Integração com o FreeCAD (corrigido após feedback)**: a faixa estava
  dividindo a linha com as barras nativas (`File`, `Edit`, `Workbench`),
  começando deslocada (x≈428) e forçando a janela a 1631 px. Agora
  `show_ribbon` usa `addToolBarBreak(TopToolBarArea)` para a faixa ocupar uma
  linha própria de largura total, sem `setMinimumWidth(sizeHint)` (mínimo da
  janela caiu para ~1255 px) e com `_ensure_ribbon_row`/`finalize_ribbon`
  re-dockando após a ativação do FreeCAD (timers de 250/700 ms, sem reentrar
  no layout) e restaurando a largura da janela se ela tiver sido esticada.
  As barras nativas continuam na linha de cima; a faixa começa em x=0 com as
  abas alinhadas à esquerda, como as demais bancadas do FreeCAD.
- Capturas reais da janela completa do FreeCAD (offscreen, com a workbench
  ativa e a faixa finalizada) em `docs/capturas/`:
  `1_aba_fresamento.png`, `2_aba_torneamento.png`, `3_aba_fio.png`
  (1631×796), comparadas visualmente com `docs/mockups/mockups/1_aba_fresamento.png`,
  `2_aba_torneamento.png` e `3_aba_fio.png`: linha própria de largura total,
  abas em x=0, 6 botões no torno, sem texto cortado, tema claro mantido.
  As capturas reais do viewport 3D (`4_verificar_posicao`/`5_simulacao_3d`)
  seguem indisponíveis neste ambiente offscreen sem contexto OpenGL válido
  (“No valid GL context found!”).
- Removidos os arquivos `.zip` de `docs/` (`maquetes_fcam.zip` e
  `maquetes_fcam (1).zip`) e as capturas antigas da raiz de `docs/` que foram
  substituídas pelas novas em `docs/capturas/`.
- Testes: `scripts/test_ui.sh` OK; `scripts/test_gui.sh` OK após o re-dock
  (inclui checagem dos 6 botões de torneamento e do título `Fio (erosão)`);
  `tests/gui_smoke.py` atualizado.

**Continuação**
- V3 (remoção de material por mapa de alturas) já estava implementado e
  testado no commit `c755778` (Parte 2); nenhuma pendência de V3 foi encontrada
  ao revisar os testes `tests/test_sim.py`. A sequência segue para a Parte 4
  (fio: W1–W4 e pós).

### Ajuste do painel de operação: sem Tipo/Setup e seleção no viewport funcionando

**Feito**
- **Tipo e Setup ocultos no painel de operação**: a estratégia já vem do
  botão/menu clicado (Contorno, Desbaste, Facear, etc.) e o setup usado é o
  ativo compatível do trabalho; os seletores “Tipo” e “Setup” e seus rótulos
  não aparecem mais na linha de identificação (ficam apenas como estado
  interno para compatibilidade e preenchimento do setup ativo). O campo Nome
  ocupa a linha inteira e Ferramenta continua abaixo. Mover uma operação para
  outro setup por botão direito do mouse ficou anotado como próximo passo
  (não implementado nesta rodada).
- **Seleção de geometria corrigida em todas as operações**: o modo anterior
  tentava deixar o painel modal aberto e chamava `setModal(False)` durante o
  `exec_()`; no FreeCAD real isso continuava bloqueando o viewport, então
  clicar em “Selecionar no modelo” só trocava o texto para “Concluir seleção”
  e não abria a seleção. Agora o clique fecha o painel com `done(2)`, o
  wrapper `exec_()` abre a barra **não modal** `ContourSelectionBar` no
  viewport (seleção por face, aresta, sketch, furos ou contorno), aplica a
  seleção com `_apply_selected_contour_refs` e reabre o painel preservando os
  campos. Funciona para contorno, cavidade, furação/bore/rosca, Adaptive,
  Trace/Engrave, Facear com Fronteira = Seleção, bruto da cavidade e fio.
- **Escolha de face de altura, pontos de entrada/saída e trecho do perfil do
  torno** usam o mesmo ciclo `done(2)`/seletor não modal (o trecho do torno,
  que ainda chamava `setModal(False)`, foi migrado para `_pending_pick`).
- Títulos das janelas padronizados para **FCam — ...** (Operação, Setup,
  Ferramentas, Simular, seletores).
- Testes: `tests/ui_smoke.py` atualizado (Tipo/Setup ocultos, nome largo,
  fluxo `pending_select` com código 2 e aplicação de seleção/limpeza);
  `scripts/test_ui.sh` OK; `scripts/test_gui.sh` OK.

**Parcial / mudança de comportamento**
- O painel não permanece visível durante a seleção no viewport (ele é
  fechado e reaberto ao concluir), pois a janela modal bloqueava o viewport
  real do FreeCAD. A lista/campos são preservados; a barra de seleção é que
  fica visível durante os cliques. A atualização “ao vivo” do painel P1 foi
  substituída pelo fluxo não modal confiável; `tests/ui_smoke.py` reflete isso.
- Mover operação para outro setup por botão direito não foi implementado
  (fica para a próxima etapa, conforme combinado).

### Geometrias extras NX (Cut Area / Wall Geometry / Check / Trim / Floor Stock) e correção do painel de simulação

**Feito**
- **Geometrias extras estilo NX** (`fcam/operation_editor.py`,
  `fcam/toolpath.py`, `fcam/mill3d/workspace.py`,
  `fcam/operation_params.py`):
  - Nova seção **“OUTRAS GEOMETRIAS (Cut Area / Paredes / Check / Trim)”**
    na aba Geometria (Facear e estratégias 3D), com grupo, botão
    **Selecionar…** (abre o seletor não modal no grupo escolhido), **Limpar
    grupo**, lista dos grupos preenchidos e **Walls automáticas**.
  - A janela de seleção ganhou o combo **Grupo de geometria** (Geometria
    principal, Cut Area, Wall Geometry, Check/Evitar, Trim Boundary) e o
    checkbox de paredes automáticas; cada grupo mantém sua própria lista.
  - `auto_wall_refs` (NX Automatic Walls): detecta faces adjacentes não
    coplanares às faces da Cut Area (ex.: 4 paredes laterais de um bloco).
  - **Cut Area**: no Facear substitui a fronteira do bruto pela região/faces
    selecionadas (com offset da ferramenta e sobremetal de parede).
  - **Trim Boundary**: restringe os passes do Facear a interseção com o
    contorno selecionado (`Trim Boundary` do NX); em 3D limita
    `boundary_regions`/`point_in_regions`.
  - **Check / Evitar**: remove dos passes a área das faces/contornos marcados
    (expandida por raio da ferramenta + Wall Stock), tanto no Facear como nas
    estratégias 3D.
  - **Wall Stock**: sobremetal extra nas paredes/limites (contrai a área
    usinável no Facear/3D e expande ilhas/checks).
  - **Blank Distance** e **Floor Stock** (incluindo Floor Stock negativo, como
    no NX) na aba Passes para Facear: limitam a profundidade a partir do topo
    do bruto e deslocam o fundo final. (Wall Stock aparece para Facear e 3D.)
  - Resultado do Facear informa `cut_area`, `trim_boundary`, `check`,
    `wall_refs`, `wall_stock`, `floor_stock`, `blank_distance`.
  - Testes: `tests/test_nx_features.py` (Cut Area limita ±10 menos Ø/2;
    Trim ±15; Check ±4 removido com folga do raio; 4 Walls automáticas;
    Wall Stock 1 mm contrai o percurso; Floor Stock ±0,5 e Blank Distance 0,4
    alteram o Z final; 3D com Trim + Check limita e evita a região).
- **Painel de simulação e barra de reprodução corrigidos**
  (`fcam/sim/playback.py`, novos SVGs `sim_*.svg`):
  - Painel “Simulação” com largura 286 px, espaçamento/altura calculados pelo
    conteúdo (sem seções sobrepostas), aviso de material quebrado em linha
    própria e relayout ao atualizar o aviso.
  - Radio buttons **Sólido/Transparente/Oculto** sem encostar; **Alcance**,
    **Ocorrências**, **Trajetória** e checks todos visíveis.
  - Overlays agora são ancorados no **retângulo do viewport 3D** (mapTo do
    widget da vista), não na janela inteira: o painel não fica mais sobre o
    painel nativo **Tasks**/barras laterais do FreeCAD e fica dentro da área
    do viewport.
  - Ao abrir a simulação, fecha sessão ativa de **Verificar posição** e
    esconde dicas amarelas antigas que cobriam o título “Simulação”.
  - Barra de reprodução com **ícones SVG próprios** (início, anterior,
    play/pause, próximo, fim), botões 34–42×30 px, ícones 16 px, tooltips e
    troca play/pause sem glifos de fonte faltando; barra 42 px centralizada
    no viewport, slider/porcentagem/velocidade visíveis.
  - Prévias reais dos widgets em `docs/capturas/proposta_painel_simulacao.png`
    e `docs/capturas/proposta_barra_reproducao.png`.
  - Testes: `tests/ui_smoke.py::main_sim_panel_layout` (sem sobreposição entre
    filhos do painel, aviso longo, controles visíveis, ícones não nulos na
    barra, sincronização 50%); suíte completa **117 testes OK** (~152 s),
    `scripts/test_ui.sh` OK e `scripts/test_gui.sh` OK.

### Janela de seleção de geometria estilo Fusion/NX (lista + lado/limite)

**Feito** (após consulta aos PDFs em `pdf/`: Fusion 360 CAM, Class Handout
Fusion 360 e guia NX; também adicionado `pdf/NX12_Tutorial_CH9.pdf`):
- `ContourSelectionBar` deixou de ser uma barra só com contador/hint e virou um
  painel compacto de seleção com seção **Geometria**, linha
  **“☑ Selecionar objeto (N)”** e tabela **Conjunto | Tipo | Seleção | Itens**
  (estilo lista de contornos do NX/Fusion):
  - **Tipo de seleção**: Automático (contorno, face, sketch), Contorno fechado,
    Cadeia aberta (chain), Face, Sketch (e Furo/Face/Aresta circular na furação);
    as arestas são agrupadas em contornos fechados/cadeias abertas pelo
    `resolve_chains` e faces/sketches/furos aparecem com nome e contagem.
  - **Lado do corte (limite)**: Fora do contorno / Dentro do contorno / Sobre o
    contorno e **Sentido de corte** para contorno/chanfro/canal/fio (e sentido
    para cavidade/circular/Adaptive).
  - **Fronteira / limite 3D**: para Facear e estratégias 3D, a própria janela
    permite escolher Fronteira (Bruto/Seleção) e Posição da ferramenta
    (Dentro/Centro/Fora) — o “tool inside/center/outside boundary” do PDF.
  - Botões **Limpar seleção**, **Concluir seleção** e **Cancelar**; o filtro
    por tipo aceita só o tipo escolhido (ex.: modo Face ignora arestas e
    desabilita Concluir enquanto não houver face).
- As opções escolhidas na janela são aplicadas de volta ao painel da operação
  (`_apply_selection_options`) junto com a geometria; em Facear, escolher uma
  geometria no seletor muda automaticamente a Fronteira para Seleção.
- O fluxo não modal `done(2)` + `ContourSelectionBar` continua sendo usado
  para contorno, cavidade, furação, Adaptive, Trace/Engrave, fio, etc.
- Teste: `tests/ui_smoke.py` cobre a nova janela (lista de contorno fechado
  com 4 arestas, contagem no título, troca do lado para “Dentro”, aplicação no
  painel, filtro Face desabilitando Concluir com arestas). `scripts/test_ui.sh`
  e `scripts/test_gui.sh` OK.

### Ajustes visuais após feedback: nome FCam e botão Inserir no rodapé

- **Nome da bancada**: exibição alterada de “Fcam CAM” para **“FCam”** em
  `InitGui.py` (`Workbench.MenuText` e tooltip), no título da faixa
  (`QToolBar("FCam")`), no menu do FreeCAD (`FCam > ...`), nos comentários do
  pós Fanuc de fresamento/fio e no README; o identificador interno
  `FcamWorkbench` foi mantido para compatibilidade com comandos/testes.
  Capturas reais das três abas em `docs/capturas/` regeneradas mostrando
  **FCam** no seletor de workbench.
- **Gerenciador de ferramentas**: o botão **“Inserir no documento (N)”** saiu
  da barra superior central (ao lado de Novo/Duplicar/Excluir) e foi para o
  **rodapé**, à esquerda de “Salvar alterações”/“Fechar” — a ação de concluir
  fica embaixo, perto de onde o mouse termina a seleção. Teste de UI verifica
  que o botão fica abaixo da tabela.
- Testes: `scripts/test_ui.sh` OK; `scripts/test_gui.sh` OK (menu `FCam` e
  workbench `FcamWorkbench`).

### Parte 4 — Fio (W1–W4) e pós Fanuc de fio (FEITO, com parciais declarados)

**Feito**
- **Setup Wire**: `FcamSetup` ganhou `WireThickness`, `WireZeroZ`,
  `WireGuideUpperZ`, `WireGuideLowerZ` (PropertyFloat, aceitam negativos); o
  `SetupDialog` mostra o grupo “Fio (erosão)” só para `OperationType == Wire`
  e salva/reabre os campos; padrão 20 mm de espessura, zero Z=0, guias +30/
  -25 mm. `wire` foi adicionado aos tipos de ferramenta (biblioteca/ícone).
- **Núcleo `fcam/wire/`**:
  - `geo.py`: contexto do setup, resolução de contornos (face/aresta/sketch),
    offsets 2D (o mesmo OCCT do restante), amostragem/arcos por comprimento,
    sincronização de perfis (preservando cantos correspondentes e ponto de
    sincronismo), entrada/saída reta ou em arco a partir do furo, detecção de
    raio de arco menor que o offset para aviso de canto.
  - `toolpath.py`: gera `wire_contour`, `wire_taper`, `wire_4axis` e
    `wire_nocore` no formato neutro (moves com `x,y,z`, `top_xy`, `bottom_xy`,
    `guide_upper`, `guide_lower` e U/V), com `wire_passes` por passada
    (offset total, sobremetal, D, condição, avanço, direção, compensação) e
    `wire` com metadados do setup/tecnologia.
  - **W1**: contorno fechado/aberto; `side` inside/outside; furo de passagem
    por `geometry.start_hole` ou `linking.entry` absoluto; entrada/saída reta
    ou arco; offset total = diâmetro/2 + gap + sobremetal da passada; no
    controle o percurso é nominal e o pós emite G41/G42 + D (cada passada com
    D diferente); no CAM o percurso é deslocado e o pós não emite G41/G42/D
    (nunca os dois); `wire_skim_passes` com `wire_alternate_skim` alterna o
    sentido; `wire_passes` opcional sobrescreve a tabela; ponte de retenção
    (`wire_bridge`, comprimento, `M00`/`M01`, corte final em passada separada
    “bridge”); aviso de canto “Raio interno ... menor que o offset ...”.
  - **W2**: `wire_taper` com ângulo constante, `wire_taper_mode` inward/outward
    e `wire_taper_reference` upper/lower; diferença horizontal entre os planos
    superior/inferior = espessura × tan(ângulo); guias extrapolados pela mesma
    reta; `wire_max_angle` valida o ângulo; `wire_corner_treatment` registrado
    (sharp/conical) e propagado ao resultado/pós.
  - **W3**: `wire_4axis` com perfis superior/inferior (`upper_refs`/`lower_refs`
    ou dois contornos selecionados), sincronização por `sync_point` ou escolha
    automática que minimiza distâncias preservando cantos, cálculo do ângulo
    máximo entre perfis na espessura e erro se exceder `wire_max_angle`;
    movimentos levam U/V (diferença para o perfil superior) e o pós emite
    `G01 ... U.. V..`.
  - **W4**: `wire_nocore` gera offsets concêntricos internos; o passo é
    limitado a 1,9 × (raio do fio + gap) para sobrepor o corte, continuando
    até o offset falhar, e acrescenta um laço central final; resultado traz
    `core_consumed`, `offsets`, `nocore_stepover` e passada “core”.
- **Pós Fanuc de fio** (`fcam/wire/post.py`, arquivo próprio):
  - `fanuc_wire_gcode`, `write_wire_gcode`, `fanuc_wire_program`,
    `write_wire_program`; integrado a `fcam/post.py` (`fanuc_gcode`,
    `write_gcode`, `fanuc_program`, `write_program`).
  - Emite `G92 X Y` inicial, `M60` (enfiamento), `G01/G02/G03` (arcos de
    entrada com I/J), `G41/G42 D` e `G40` só no modo controle, `G51`/`G52`
    (`A` ângulo) e `G50` para cônico, `U/V` em 4 eixos, `M00`/`M01` antes da
    passada da ponte, `M50` (cortar fio), `M30`; condição da máquina sai em
    comentário por passada (códigos variam por fabricante/modelo).
- **Operações de fio habilitadas**: `implemented: True` em `operations.py`;
  botões da aba Fio deixam de ficar “em desenvolvimento”. `OperationDialog`
  ganhou grupo “Fio (erosão)” na aba Passes (diâmetro, gap, sobremetal,
  compensação controle/CAM, D inicial, condição, avanço, skims/alternância,
  cônico, canto, ângulo máximo, entrada, ponte/parada, no-core, tabela por
  passada editável com adicionar passada) e visibilidade por estratégia.
- **Simulação de fio**: `Simulation3DSession` detecta `wire_*`, não cria
  heightmap, desenha guias superior/inferior (cilindros) e o fio como linha
  entre os guias a cada ponto (usando `guide_upper`/`guide_lower` dos moves);
  o clique/navegação continua sendo o mesmo `sim.path` da Parte 2; barra de
  informação mostra X/Y e o fio em vez de rpm.
- **Testes**: `tests/test_wire.py` (quadrado 20x20 interno com offset,
  cantos/aviso, 3 passadas com D diferentes e skims alternados, compensação
  controle x CAM sem dupla compensação, entrada/saída em arco pelo furo,
  ponte de 4 mm com M00 e passada separada, cônico 2° com diferença = 20 ×
  tan 2°, recusa de ângulo acima da máquina, 4 eixos com sincronismo e U/V,
  recusa de ângulo 4 eixos acima do limite, no-core com miolo consumido,
  caminho/clique da simulação, cena de fio entre guias, persistência em
  `.FCStd` do setup e operação). Suíte completa: 114 testes OK (~149 s);
  `scripts/test_ui.sh` OK (inclui grupo de fio no painel e no setup);
  `scripts/test_gui.sh` OK.

**Parcial / não feito**
- **W1**: “tratamento de canto” do contorno 2 eixos é aviso quando há arco
  menor que o offset; cantos vivos são resolvidos pelo próprio offset de
  arame, sem construir raio de canto dedicado. A condição de corte sai como
  comentário (não como código M/S específico da máquina, que varia por
  fabricante/modelo — o próprio documento pede conferir no manual).
- **W2**: o canto cônico (`sharp`/`conical`) é registrado e propagado, mas não
  altera a geometria do percurso cônico (não há arcos de compensação de canto
  modelados).
- **W3**: o ponto de sincronismo pode ser dado em `geometry.sync_point`
  (coordenada XY no WCS) ou automático; não há ainda um botão no painel para
  clicar o ponto de sincronismo no modelo (o diálogo permite selecionar os
  perfis pelo contorno).
- **W4**: o passo é reduzido automaticamente para não deixar miolo solto;
  se `wire_nocore_max_passes` for atingido antes, o resultado avisa e
  `core_consumed` fica falso.
- **Simulação**: desenho do fio/guias validado com cena simulada e caminho
  clicável; não foi gerada captura de tela da simulação de fio (as capturas
  novas desta rodada são das três abas da faixa).

**Decisões**
- Arame calculado no CAM vs controle: no modo CAM o percurso recebe o offset e
  o pós omite G41/G42/D; no modo controle o percurso é nominal e cada passada
  leva G41/G42 com D próprio. Os dois nunca aparecem juntos.
- Passo do no-core limitado a 1,9 × (raio do fio + gap) porque dois cortes
  paralelos só se sobrepõem se a distância entre centros for menor que
  2 × (raio + gap); o laço central final garante o consumo do último miolo.
- G51 para cônico para dentro/referência superior e G52 para para fora; G50
  cancela. A convenção está registrada no pós de fio.

**Como testar**
- `scripts/test.sh` (114 testes com a persistência), `scripts/test_ui.sh`,
  `scripts/test_gui.sh`; arquivo dedicado `tests/test_wire.py`.

## Limitações conhecidas (herdadas de `fb845a8`)

Registradas no documento e ainda não corrigidas nesta execução:
- `docs/ABAS_E_PENDENCIAS.md` Parte 2/3/4 (V1–V4, P1–P6, W1–W4) abaixo.
- Itens simplificados já descritos na análise anterior: OpenCamLib não usado
  de fato, Adaptive 2D/3D próprio simplificado, templates de furação só
  preset, rest machining 2D simplificado, seleção de trecho do perfil do
  torno, simulação 3D específica.
