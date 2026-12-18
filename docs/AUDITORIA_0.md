# AUDITORIA_0 — Diagnóstico de confiabilidade do Fcam

Data: 17/12/2026  
Commit base: `edcccb6` (`main`, após a Parte 1 de `PROGRESSO_OPERACOES.md`)  
Escopo: **Marco 0 somente leitura**. Nenhum arquivo de código, teste, `.FCStd` ou interface foi alterado. Este relatório é o único artefato novo criado. Não há validação em máquina real nem conclusão de segurança de máquina.

---

## 1. Estrutura real do repositório e fluxo

### Módulos principais

- **Núcleo/FreeCAD**: `fcam/document.py` (objetos `FcamJob`, `FcamSetup`, `FcamTool`, `FcamOperation`, `FcamFolder` e view providers), `fcam/operations.py` (registro de tipos), `fcam/models.py` (normalização/validação de ferramenta e listas de materiais/refrigeração), `fcam/library.py` (catálogo de ferramentas).
- **Parâmetros e UI**: `fcam/operation_params.py` (padrões, merge de documentos antigos, alturas, validação e resumo), `fcam/operation_editor.py` (abas Ferramenta/Geometria/Alturas/Passes/Ligações e demais campos por família), `fcam/setup_editor.py`, `fcam/tool_manager.py`, `fcam/ribbon.py`, `fcam/commands.py`, `InitGui.py`.
- **Geração de trajetória**: `fcam/toolpath.py` (2,5D: contorno, canal, chanfro, facear, cavidade, furação; utilitários de altura/ligação/raio/arcos), `fcam/strategies_extra.py` (Adaptive, Bore, Circular, Roscar, Trace, Engrave), `fcam/area_adaptive.py` (geometria do Adaptive), `fcam/mill3d/` (`base.py`, `workspace.py`, `toolpath.py`, `strategies.py`), `fcam/lathe/` (`geo.py`, `toolpath.py`, `post.py`) e `fcam/wire/` (`geo.py`, `toolpath.py`, `post.py`).
- **Simulação**: `fcam/simulation.py` (estatísticas e prévia 2D simples), `fcam/sim/playback.py` (sessão 3D, painel, reprodução e chamada da varredura de colisão), `fcam/sim/material.py` (remoção de material), `fcam/sim/compare.py` (comparação com a peça), `fcam/sim/collision.py` (sólidos da ferramenta e colisão na pose), `fcam/sim/pathcheck.py` (varredura do percurso), `fcam/sim/path.py` (interpolação de movimentos/arcos e caminho), `fcam/sim/verify.py`, `fcam/sim/scene.py`, `fcam/sim/info.py`.
- **Pós e saída**: `fcam/post.py` (Fanuc de fresamento e programas compostos), `fcam/post_dialog.py` (número, comentário, WCS, unidade, posição segura), `fcam/lathe/post.py`, `fcam/wire/post.py`. `fcam/times.py` e `fcam/setup_sheet.py` apenas estimam tempo/geram HTML; não participam da trajetória ou do G-code.
- **Testes**: `tests/test_*.py` descobertos por `tests/run_all.py` via `scripts/test.sh`; `tests/ui_smoke.py` via `scripts/test_ui.sh`; `tests/gui_smoke.py` via `scripts/test_gui.sh`.

### Fluxo de dados

1. **Operação**: `operation_editor.py` monta o dicionário de parâmetros e o `document.add_operation()` cria `Fcam::Operation`. Persistência em `ParametersJson` (JSON), `GeometryJson` (seleções `["Objeto", "Face/EdgeN"]`), `ToolpathJson` (resultado gerado) e `Definition` na ferramenta (`document.py:356-438`; `FcamTool._ensure_props` em `document.py:123-158`). Estados: `Rascunho`, `Gerada`, `Desatualizada`, `Erro`; `Suppressed` exclui a operação (`document.py:388-404`). Alterar parâmetros/geometria de operação `Gerada`/`Erro` a marca `Desatualizada` (`document.py:409-428`). Não existe um “Motion Core” separado: o contrato é uma lista JSON de movimentos `{type,x,y,z,...}` em coordenadas do WCS, com `origin` global em coordenadas do documento/FreeCAD.
2. **Trajetória**: `toolpath.generate_operation()` (`toolpath.py:4283-4420`) despacha por `operation.Kind` para os geradores 2D (`toolpath.py:1534+`, `2748+`, `2915+`, `3495+`), `strategies_extra.py`, `mill3d/`, `lathe/` ou `wire/`. O resultado é gravado em `operation.ToolpathJson` e o status vira `Gerada`; exceções viram `Erro`/`Rascunho` com mensagem. Os geradores já aplicam `_apply_3d_rest_option`, `_apply_link_policy`, `_apply_entry_exit_links` e `_apply_pattern_offset` (`toolpath.py:4349-4381`).
3. **Simulação**: há dois caminhos. `simulation.simulate_operation()` (`simulation.py:24-94`) calcula comprimento/tempo e só verifica `rapid_below_retract`. A simulação 3D usa `Simulation3DSession` (`sim/playback.py:306+`): `sim/path.py` interpola os movimentos para pontos/segmentos, `HeightmapRemoval` ou `LatheRemoval` remove material, `compare.py` compara com a peça, `collision.py` cria sólidos OpenCascade temporários e `pathcheck.py` varre o percurso. A varredura é chamada automaticamente ao abrir a UI de simulação (`sim/playback.py:358-362`), mas o resultado fica apenas no painel/lista de ocorrências.
4. **Pós/G-code**: `post.fanuc_gcode()` (`post.py:81-285`) e `post.fanuc_program()` (`post.py:497-547`) fazem a triagem por família e delegam torno/fio a `lathe/post.py` e `wire/post.py`. O `PostDialog` lê/escreve opções no Setup (`post_dialog.py:19-72`). A UI do comando `Fcam_PostFanuc` (`commands.py:380-440`), o editor de operação (`operation_editor.py:4538-4583`) e o menu do trabalho (`document.py:667-741`) chamam `fanuc_gcode`/`fanuc_program` antes de salvar o arquivo. **Não existe uma etapa separada de validação pré-emissão além dessas funções de pós.**

---

## 2. Unidades e coordenadas

### Convenções atuais

- **Comprimentos**: todo o núcleo (parâmetros, ferramentas, estoque, alturas, trajetórias, tolerâncias, raios) trabalha implicitamente em **mm**. O G-code de fresamento converte para polegada apenas no pós; torno e fio não convertem valores.
- **Ângulos**: os parâmetros guardam graus (ex.: `steep_angle`, `pass_angle`, `taper_angle`, `ramp_angle`, `lead_*_sweep_angle`, `tab_angle`, `pencil_min_angle`, `waterline_*_slope`, ângulo da ponta). A conversão para radianos é feita pontualmente com `math.radians()` nos geradores (ex.: `toolpath.py:205,967,989,1203,1638,1763,1882,2031,2373,3492`; `mill3d/toolpath.py:55,862,1327`; `wire/toolpath.py:149,301`; `strategies_extra.py:642`). Os resultados angulares de retorno são convertidos com `math.degrees()` em `mill3d/toolpath.py:196,1065,1097`, `mill3d/strategies.py:50,226`, `wire/toolpath.py:621,675`. Arcos do torno usam `atan2` em radianos internamente (`lathe/geo.py:229,294`; `lathe/toolpath.py:124`).
- **Coordenadas da trajetória**: os movimentos são guardados em **WCS** (`x,y,z` em mm, exceto torno onde `x` é raio e `z` é eixo) e o resultado carrega `origin` global do documento (`toolpath._origin`, `toolpath.py:82-87`; `sim/path.build_path`, `sim/path.py:121-184` soma/subtrai `origin`).
- **`stock_context_for_setup()`** (`toolpath.py:31-79`) calcula:
  - `origin_x = centro_x_do_bbox_do_modelo + WCSOrigin.x`
  - `origin_y = centro_y_do_bbox + WCSOrigin.y`
  - `origin_z = stock_top_no_modelo + WCSOrigin.z`
  - alturas devolvidas já relativas ao WCS: `stock_top = -wcs_z`, `stock_bottom = -height-wcs_z`, etc.
- **2,5D**: cada gerador subtrai `origin_x/origin_y/origin_z` por conta própria: contorno em `toolpath.py:1545-1548,1795`; facear em `toolpath.py:2380-2382,2564,2573,2635-2636`; cavidade em `toolpath.py:2762-2765,2779,2801,2868,2879,2893`; furação em `toolpath.py:3500-3501,3587-3609`; estratégias extras em `strategies_extra.py:143-161,216-229,395,434,555,571,662,679`.
- **3D**: `mill3d/workspace.prepare()` (`mill3d/workspace.py:30-39`) tessela `model.Shape` e `base.tessellate_shape()` (`mill3d/base.py:92-104`) subtrai `origin` de cada vértice; a fronteira de seleção também subtrai `origin_x/y` em `workspace.py:76-88`. O `origin` é devolvido no resultado para simulação/prévia.
- **Fio**: `wire/geo.setup_context()` (`wire/geo.py:17-62`) usa `origin_x/origin_y` de `stock_context_for_setup` e, para Z, usa `WireZeroZ` (não `WCSOrigin.z`). `chain_to_local()` (`wire/geo.py:86-98`) subtrai `origin_x/y`; perfis são XY locais em mm.
- **Torno**: `lathe/geo.setup_context()` (`lathe/geo.py:79-124`) **ignora `WCSOrigin`**: centraliza em `(cx,cy)` do bbox e usa `face_z = bbox.ZMax`; devolve `origin=[cx,cy,face_z]`. `_map_point()` (`lathe/geo.py:146-149`) converte global para `(r = x - cx, z = z - face_z)`; o perfil e os movimentos usam **raio** em `x` (`lathe/toolpath.py:1,67`). `lathe/post.py:_move_lines()` converte raio para diâmetro com `xd = 2.0 * x` em `lathe/post.py:110` (linhas G00/G01/arcos usam `X{xd}` em `lathe/post.py:113,124,130`). A rosca é exceção: `generate_lathe_thread()` monta as strings `G76` com `X{x_final}` em **diâmetro** e formato fixo (`lathe/toolpath.py:714-740,762-766`); `lathe/post.py:125-128` emite essas strings sem conversão.

### Quem converte mm/polegada, grau/radiano, raio/diâmetro

| Conversão | Onde acontece | Observação |
|---|---|---|
| mm → polegada (fresamento) | `post.py:57-62` (`factor = 1/25.4`), `post.py:149-150` e `368-369` (`n()` multiplica coordenadas, avanços, diâmetro do comentário e posição segura) | Funciona no fresamento para movimentos e ciclos; ver ressalvas de RPM/avanço e de `G76`/torno/fio abaixo. |
| Cabeçalho G20/G21 | `post.py:164,539`; `lathe/post.py:163-166,198-202`; `wire/post.py:180-185,224-228` | Fresamento aplica fator; **torno e fio só trocam o código do cabeçalho**, sem escalar coordenadas, avanços, raios ou ciclos. |
| grau ↔ radiano | chamadas pontuais `math.radians/degrees` listadas acima | Não há helper único; cada gerador converte o que precisa. |
| torno raio → diâmetro | `lathe/post.py:110` (`xd = 2.0*x`) para movimentos normais | `G76` já nasce em diâmetro no gerador (`lathe/toolpath.py:714-740`), quebrando a regra de converter uma única vez no pós. |
| RPM ↔ velocidade de corte | `operation_params.effective_rpm()` (`operation_params.py:1214-1222`): `RPM = 1000*Vc/(π*Ø)` | Usado para `S` no pós (`post.py:152,371`), mas **não** para calcular avanço no pós (`post.py:134,355` usam `cutting["rpm"]` cru), nem na simulação (`simulation.py:49`; `sim/path.py:240-243`), nem no painel (`sim/path.py:240-243`). |
| padrão/offset pós-geração | `toolpath._apply_pattern_offset()` (`toolpath.py:4261-4280`) soma `PatternOffsetX/Y` aos movimentos | Desloca o percurso em WCS depois da geração; não transforma a geometria do modelo. |

### Reproduções executadas (somente leitura)

- **Peça deslocada/rotacionada por `Placement`**: com uma `Part::Feature` 60×40×10 e `Placement(Base=(100,50,0), Rotation Z=90°)`, o `Shape.BoundBox` e a cadeia resolvida já apareceram transformados (`bbox X 60..100, Y 50..110`; ponto resolvido `(60,110)`); `stock_context_for_setup` devolveu origem `(80,80,11)`. Portanto o `Placement` do objeto **não foi ignorado** nesse teste. Já `FcamSetup` não possui campo de rotação (propriedades em `document.py:252-340`, apenas `WCSOrigin` vetor e `WCSName`), e o torno ignora `WCSOrigin` (reproduzido: `setup.WCSOrigin=(100,50,0)` manteve `ctx["origin"]=[0,0,0]`).
- **Torno em polegadas**: `fanuc_lathe_gcode(op, unit="mm")` e `unit="in"` produziram as mesmas linhas `G00 X52.0 Z10.0`, `G00 X52.0 Z0.0`, `G01 X52.0 Z0.0 F0.2`, mudando só `G21`→`G20`.
- **Fio em polegadas**: `fanuc_gcode(wop, unit="mm")` e `unit="in"` produziram as mesmas linhas `G92 X0 Y0`, `G01 X-10 Y10 F6`, mudando só `G21`→`G20`.
- **Velocidade de corte no fresamento**: com `speed_mode="surface_speed"`, `surface_speed=100`, `rpm=500`, ferramenta Ø10, 2 canais, `fz=0.05`, o G-code saiu com `S3183 M03` (RPM efetivo correto) e `G01 ... F50` (avanço calculado com RPM cru 500) em vez de `F318.3` (`3183*2*0.05`). O `computed_summary` informou `feed_rate=318.3`.

---

## 3. Retrações, movimentos rápidos e altura segura

### Onde ficam

- **Alturas padrão/de operação**: `operation_params.py:227-234` define `clearance` (referência `clearance_plane`, offset 10), `retract` (`stock_top`, +5), `feed` (`stock_top`, +1), `top` (`model_top`, 0), `bottom` (`model_bottom`, 0). `default_parameters()` (`operation_params.py:544-580`) usa defaults de estoque; `heights_from_setup()`/`heights_to_setup_json()` (`742-812`) leem/gravam `Setup.DefaultHeightsJson` (`document.py:323-327`); `effective_heights()`/`resolve_height()`/`resolved_heights()` (`operation_params.py:815-853`) aplicam override da operação ou herdam do setup. O editor expõe essas alturas e `Clearance/Retract/Feed/Top/Bottom`.
- **`Setup.SafeZ`/`SafeX`**: propriedades em `document.py:286-287`, defaults em `document.py:334-335`; UI em `setup_editor.py:1524-1525`; gravadas pelo `PostDialog` (`post_dialog.py:49-72`). No fresamento, `post._resolve_post_fields()` (`post.py:36-78`) usa `safe_z` explícito ou `Setup.SafeZ` como `clearance` do cabeçalho/rodapé; `fanuc_gcode` usa `clearance` em `post.py:147,166,230,276` e `r_plane` de furação é `heights["retract"]` em `post.py:197`. No torno, `lathe/geo.lathe_heights()` (`lathe/geo.py:127-143`) força `clearance >= safe_z` e `retract >= stock_top+1`; `SafeX`/`SafeZ` também entram no contexto (`lathe/geo.py:109-123`). No fio, `safe_z` do diálogo/pós é ignorado no `wire/post.py`.
- **Geração de rápidos**: `_mv()` (`toolpath.py:1104-1105`) arredonda para 4 casas; `_add_rapid()` (`1108-1114`) e `_add_move()` (`1117-1122`) apenas evitam duplicatas consecutivas. `_audit_rapids()` (`1356-1363`) recusa rápido abaixo de `retract` ou acima de `clearance`; é chamado ao final dos geradores 2D/estratégias/3D (ex.: `toolpath.py:2045,2719,3260,3696`; `strategies_extra.py:204,308,375,604,714,902,1134`; `mill3d/toolpath.py:166,366,779,1030,1187,1261,1481`). No torno, `_audit_lathe()` (`lathe/toolpath.py:76-94`) recusa Z abaixo de `chuck_z+0.5` e rápido dentro do bruto; é chamado por todos os geradores de torno (`302,460,508,630,679,750`).
- **Política de retração**: parâmetros `linking.retract_policy` (`full`/`minimal`/`shortest`, `operation_params.py:32-36,376`) e `safe_distance` (`377`); UI em `operation_editor.py:2430-2438`. Em `generate_operation()`, depois da auditoria do gerador, `_apply_link_policy()` (`toolpath.py:4130-4191`) reclassifica movimentos `retract`/`rapid` que estejam exatamente em `retract`: para `minimal`/`shortest`, troca o Z por `min(retract, max(z_anterior_corte, z_próximo_corte)+safe_distance)` (`4174-4179`) e pode remover o `retract` no modo `shortest` (`4180-4181`). O resultado só grava `retract_policy`/`safe_distance` quando há mudança (`4185-4190`). O pós não lê `retract_policy`.
- **Emissão**: `post.py:242-247` e `456-461` emitem `rapid`/`retract` como `G00`; se `retract_feed > 0`, `retract` vira `G01` com avanço (`243-244,457-458`). `simulation.simulate_operation()` marca `rapid_below_retract` (`simulation.py:61-65`); `sim/pathcheck._rapid_crosses_stock()` (`sim/pathcheck.py:223-266`) testa rápido/retract contra o material restante.

### Problemas confirmados nesta área

- A política `minimal`/`shortest` **reduz a altura de retração para `max(corte_vizinho)+safe_distance` sem consultar obstáculo, parede ou estoque**, e roda depois de `_audit_rapids`; não há estado `CLEAR/UNSAFE/UNKNOWN` nem reauditoria. O teste `tests/test_p1_operations.py:202-215` inclusive exige que o Z de retração diminua. Isso conflita diretamente com o Marco 2 (“não reduzir altura de segurança só para encurtar percurso”; `UNKNOWN` nunca vira `CLEAR`).
- `Setup.SafeZ` e as alturas `clearance/retract` da operação são fontes independentes. `Heights` da operação não são recalculadas ao mudar `SafeZ` (`setup_editor.py:1524` e `1539`: alturas vêm do editor de alturas), e o pós sobrescreve `clearance` com `SafeZ` (`post.py:147,366`) sem validar contra `heights["retract"]`/`heights["clearance"]`; `validate_parameters()` só valida a hierarquia das alturas da operação (`operation_params.py:1098-1106`). Se o usuário baixar `SafeZ` abaixo de `retract` no diálogo de pós, o cabeçalho `G00 Z` e o `R`/`Z` de furação podem ficar incoerentes.
- No cabeçalho de fresamento, `G00 Z{clearance}` é emitido **antes de `T.. M06`, `G43 H..` e antes do WCS (`G54`…)** (`post.py:166-173`; no programa composto a mesma ordem ocorre por seção em `post.py:383-390`, com o cabeçalho do programa em `535-542`). Isso usa o offset de ferramenta/WCS anterior na primeira descida e é um risco de máquina. O torno emite `G28 U0 W0` antes do `T` (`lathe/post.py:166-168,202-204`), mas `safe_z`/WCS não são usados.

---

## 4. Colisão e remoção de material — método real

### Remoção de material

- **Fresamento**: `sim/material.py:78-379` usa **mapa de alturas** (`HeightmapRemoval`, grade `nx×ny`, numpy quando disponível, fallback Python puro) com resolução configurável (default 1 mm). Cada ponto cortado carimba o disco da ferramenta em `apply_tool_at()` (`139-208`), considerando ferramenta reta, esférica (`ball_end_mill`), toroidal (`bull_nose_end_mill`) e broca cônica (`drill`/`lathe_center_drill`); pontos são interpolados entre `prev_global` e `global` (`210-228`). A superfície é reconstruída como malha de topo + laterais (`mesh()` em `255-379`). A classe avisa explicitamente: “Mapa de alturas 3 eixos não representa rebaixos/undercuts” (`86`). **Não é voxel nem sólido CSG.**
- **Torno**: `LatheRemoval` (`sim/material.py:381-541`) usa dois arrays radiais por fatia de Z: `outer[]` (raio externo) e `inner[]` (raio interno), atualizados por `apply_point()` (`433-466`). Também não é voxel/sólido; rosca usa perfil simplificado e emite aviso (`390-391`). `inner/outer/profile_at` são ligados em `555-570`. A remoção não modela largura/inserto/nariz da ferramenta no torno: para operações externas, basta `x < outer` para reduzir o raio (`459-465`), e todas as operações `lathe_*` caem nesse mesmo ramo (`461`).
- **Fio**: não há remoção de material; `Simulation3DSession._init_material()` retorna sem material para fio (`sim/playback.py:570-578`) e a UI mostra aviso de que o fio é desenhado entre guias.
- **Comparação com a peça**: `sim/compare.py:43-118` (`heightmap_target`) tessela a peça e projeta a altura superior em cada célula do mapa; `classify_heightmap()` (`121-158`) classifica verde/azul/vermelho (ok/sobremetal/`gouge`) com tolerância. Para torno, `lathe_target()` (`185-213`) fatia a peça em Z com `Part.slice` e extrai raio externo/interno por wire (`_wire_radius`, `161-182`); `classify_lathe()` (`216-246`) compara perfis. A comparação é opcional na UI (`sim/playback.py:661-712`).

### Colisão

- **Sólidos da ferramenta**: `sim/collision.py:tool_solids_for_pose()` (`19-109`) cria sólidos temporários OpenCascade na pose global: fresamento com `cut` (cilindro/esfera/cone conforme tipo), `neck`, `shank`, `holder`; torno com inserto em caixa (`Part.makeBox(w, 2r, 1.5w)` em `50`), suporte cilíndrico ao longo de +X (`59-61`; `gauge` default 30 mm em `55`). Não há castanhas, mordaças, fixação, mesa ou geometria real de inserto/porta-ferramenta.
- **Verificação na pose**: `check_tool_collision()` (`collision.py:186-260`) faz descarte por AABB (`216`) e depois `common()`/`distToShape()` do OpenCascade (`119-137,218-245`). Para `cut`, colisão = volume de interseção com a peça acima de `cut_volume_tol`; para `shank`/`holder`, volume > 1e-7 ou distância <= tolerância. `stock_shape` só é medido em `stock_distances` (`246-250`) e não é incluído em `colliding`. A representação de `bull_nose_end_mill` é aproximada por dois cilindros (`70-76`), não pelo toro real; `lathe_thread_tool`/`chamfer_mill` usam cone+cilindro (`85-91`).
- **Varredura do percurso**: `PathCollisionScanner` (`sim/pathcheck.py:23-385`) subdivide cada segmento por `min(diâmetro*0.25, espessura_fina*0.5)` (`52-59,364-375`) e verifica:
  1. `_part_collision_for_pose()` (`127-146`): corte/haste/suporte contra `part_shape` via `check_tool_collision` com `check_cut=True`; exceções são engolidas e retornam `[]` (`145-146`); se `part` é `None`, retorna `[]` (`129-130`).
  2. `_stock_collision_for_pose()` (`148-221`): haste/suporte contra o bruto restante no mapa de alturas (amostra 9 pontos no raio) ou contra perfil externo/interno do torno; se `material` é `None`, retorna `[]` (`151-152`). No torno, usa `tip_r = abs(wx)` e só testa holder/shank (`158-188`), sem largura/inserto nem castanhas.
  3. `_rapid_crosses_stock()` (`223-266`): rápido/retract passando abaixo da altura do bruto restante (ou dentro do perfil do torno); se não há material compatível, retorna `False` (`228-229,266`).
  As ocorrências são apenas `kind` `rapid/cut/shank/holder` (`269-284`); não existe `CLEAR/UNSAFE/UNKNOWN`. A varredura é iniciada na UI de simulação (`sim/playback.py:358-362,1045-1115`), e erros da varredura na UI são convertidos em `issues=[]` (`1082-1086`) — ou seja, uma falha de verificação pode ser exibida como “Nenhuma colisão no percurso” (`1112-1114`).

---

## 5. Resultado da suíte de testes e cobertura ausente

### Resultado real desta execução (código em `edcccb6`, sem alterações)

| Comando | Resultado |
|---|---|
| `scripts/test.sh` | **168 testes, 168 OK** (`Ran 168 tests in 180.713s`, exit 0) |
| `scripts/test_ui.sh` | **OK** (`UI SMOKE OK` / `UI EDITORS OK`, exit 0) |
| `scripts/test_gui.sh` | **OK** (`GUI SMOKE OK`, exit 0) |

As suítes de UI/GUI rodaram em modo offscreen; o log registra `No valid GL context found!`, então a captura/validação visual real do viewport 3D não é coberta por elas.

### O que NÃO é coberto

- **Golden G-code**: `tests/golden_gcode/` **não existe**. Os testes fazem asserções pontuais de substrings (ex.: `test_p1_operations.py:70-88`, `test_post_simulation.py:54-186`, `test_lathe.py:123-147`), não comparam arquivos completos revisados por humano.
- **Unidades**: não há teste de equivalência física completa mm × polegada (mesmas dimensões/percurso/avanços/arcos/ciclos) em fresamento; não há G20 no torno nem no fio; não há teste que verifique avanço `F` coerente com `S`/`effective_rpm` no modo velocidade de corte (o teste `P1Stage7Test` em `test_p1_operations.py:591-623` só verifica `S` e `computed_summary`).
- **Coordenadas/setup**: só há teste de contexto `stock_context` com `WCSOrigin` deslocado (`test_toolpath.py:105-126`), sem gerar/validar G-code correspondente; não há teste de peça fora da origem no torno/fio, de `Placement` rotacionado no pós, de `Setup` rotacionado, nem de programa com vários setups usando WCS diferentes; não há teste de ida-e-volta de transformação central (não existe helper central).
- **Torno**: os testes verificam X em diâmetro para face/perfil (`test_lathe.py:145-147,169-175`) e G76 básico (`177+`), mas não G20, `WCSOrigin`, deslocamento de peça, arcos no simulador com `K=0`, nem mistura de unidades em `G76`.
- **Retração/colisão**: não há teste de `CLEAR/UNSAFE/UNKNOWN`, nem de política `minimal/shortest` com parede/ilha/fixação entre regiões; o teste existente exige apenas que a retração baixe (`test_p1_operations.py:202-215`). Os testes de simulação cobrem colisão básica parede/haste/holder, aleta fina, rápido no bruto e comparador (`test_sim.py:74-384`), mas não fixação/castanhas, não “geometria insuficiente ⇒ UNKNOWN”, não bloqueio de pós por colisão, não ferramenta longa vs curta em todos os cenários e não falha de varredura (`issues=[]`).
- **Pós-processadores**: não há validação de plano G17/G18/G19, formato I/J/K×R, precisão decimal configurável, limites de eixo, dados de máquina, ciclos não suportados, movimentos inválidos ou `UNSAFE/UNKNOWN`; não há testes de arcos nos três planos/quadrantes/180°/360°/coincidentes/raio inválido. O teste de arcos cobre um semicírculo XY (`test_sim.py:39-63`), lead-out 90°/180° (`test_toolpath.py:806-824`) e G02/G03 de Bore/Rosca (`test_p6.py:128-178`), sem os casos degenerados exigidos.
- **Simulação/3D**: não cobre rebaixos/undercuts (limitação declarada do mapa de alturas), rosca real no torno (só aviso de perfil simplificado em `test_e9.py:109`), OpenCamLib real (teste usa backend simulado/fallback em `test_mill3d.py:418+`), isolamento em subprocesso, nem fidelidade de remoção/colisão em todas as geometrias de ferramenta.
- **Persistência `.FCStd`**: há testes básicos de salvar/reabrir (`test_document.py:171+`, `test_p1_operations.py:627+`), mas não há versão de esquema nem teste de migração de documento antigo para cada propriedade nova.

---

## 6. Riscos dos Marcos 1, 2 e 3 — confirmado / corrigido / descartado

Legenda: **confirmado** = o risco existe no código atual (com linha); **corrigido** = já existe tratamento testado; **descartado** = o comportamento temido não ocorre no código atual para o ponto verificado.

### Marco 1 — unidades e coordenadas

| ID | Risco do plano | Status | Evidência (arquivo:linha) e observação |
|---|---|---|---|
| M1-1 | Convenção interna única mm/graus; converter só na entrada/saída | **confirmado** | Internamente mm/graus na maior parte, mas conversões são pontuais e não há camada única: `math.radians/degrees` espalhados (`toolpath.py:205,967,989,1203`; `mill3d/*`, `wire/toolpath.py:149,301`; `lathe/geo.py:229,294`); G76 do torno já guarda string em mm/diâmetro no gerador (`lathe/toolpath.py:714-740`), não na saída. |
| M1-2 | Cabeçalho G20/G21 deve bater com valores emitidos, incluindo avanço, profundidade, posição segura e parâmetros de ciclo | **confirmado** | Fresamento aplica `factor` em `post.py:57-62,149-150,368-369`; mas no modo `surface_speed` `F` usa RPM cru (`post.py:134,355`) enquanto `S` usa `effective_rpm` (`152,371`) — reproduzido `S3183`/`F50` em vez de `F318.3`. Torno e fio só trocam `G21/G20` sem escalar (`lathe/post.py:163-166,198-202`; `wire/post.py:180-185,224-228`), reproduzido com coordenadas idênticas. Comentário de seção do programa composto diz `mm` mesmo em polegadas (`post.py:382`). |
| M1-3 | Torno: dizer onde X é raio/diâmetro e converter uma única vez no pós | **confirmado** | Movimentos normais estão corretos: `lathe/toolpath.py:1,67` guarda raio; `lathe/post.py:110` faz `xd=2*x` uma vez para G00/G01/arcos (`113,124,130`) — descartado para esse caso. Porém a rosca já nasce em diâmetro/string `G76` no gerador (`lathe/toolpath.py:714-740`) e o pós só copia (`lathe/post.py:125-128`); não é uma conversão única no pós e não responde a G20. |
| M1-4 | Avanço/min vs rotação (G94/G95, G98/G99 no torno) e velocidade de corte vs RPM | **confirmado** | Fresamento emite `G94` (`post.py:164,539`), torno emite `G99` fixo (`lathe/post.py:166,202`), sem opção G95 nem G98/G99 configurável no torno; fio emite `G94` (`wire/post.py:185,228`). `G98/G99` de furação só existe no fresamento (`operation_params.py:1061-1064`, `post.py:182-231`). RPM de velocidade de corte é coerente em `effective_rpm` (`operation_params.py:1214-1222`) mas não no avanço do pós (`post.py:134,355`), na simulação (`simulation.py:49`) nem no painel (`sim/path.py:240-243`). |
| M1-5 | Centralizar transformações geometria local/global/WCS/setup; nenhuma estratégia interpreta WCS por conta própria | **confirmado** | Não há helper central; `stock_context_for_setup` (`toolpath.py:31-79`) devolve origem, mas cada gerador subtrai `origin_x/y/z` separadamente (`toolpath.py:1545-1548,1795,2380-2382,2564,2573,2635-2636,2762-2765,2779,2801,2868,2879,2893,3500-3501,3587-3609`; `strategies_extra.py:143-161,216-229,395,434,555,571,662,679`; `mill3d/workspace.py:76-88`; `wire/geo.py:86-98`). O torno usa outra convenção de origem (`lathe/geo.py:79-124`). |
| M1-6 | Setup rotacionado ou peça fora da origem: suportar testado ou bloquear com erro claro | **confirmado** | `FcamSetup` não tem propriedade de rotação (`document.py:252-340`: só `WCSOrigin` vetor e `WCSName`); não há validação que bloqueie rotação de setup/WCS. O torno ignora `WCSOrigin` e recentra no bbox (`lathe/geo.py:79-124`, reproduzido); o fio usa `WireZeroZ` separado de `WCSOrigin.z` (`wire/geo.py:21-62`). Programa composto usa um único `pf["wcs"]`/`unit`/`safe_z` de `setup0` para todas as seções (`post.py:525-534`, `post.py:362-367`), mesmo se as operações forem de setups diferentes. |
| M1-7 | Testes: mesmo percurso mm/pol; X torno raio/diâmetro; origem/deslocada/rotacionada; ida e volta de transformação com tolerância única | **confirmado** | Cobertura ausente conforme seção 5: G20 de fresamento só verifica um X e Z (`test_p1_operations.py:80-88`), sem polegada em torno/fio, sem rotação, sem `Placement`/WCS no G-code, sem teste de ida-e-volta (não existe helper central). |
| — | `Placement` do objeto é ignorado | **descartado** | Teste executado com `Placement(100,50,0)+rotação Z 90°`: `Shape.BoundBox` e `resolve_chains` refletiram a transformação (`bbox 60..100, 50..110`; ponto `(60,110)`). O risco permanece para rotação de Setup/WCS, não para Placement do objeto nesse cenário. |
| — | Fresamento ignora G20 em coordenadas/avanços normais | **descartado** | `_resolve_post_fields` (`post.py:57-62`) e `n()` (`149-150,368-369`) escalam coordenadas, segurança, diâmetro e avanços; o defeito restante é o RPM/avanço no modo `surface_speed` e o comentário `mm` da seção composta. |

### Marco 2 — ligações e retração

| ID | Risco do plano | Status | Evidência (arquivo:linha) e observação |
|---|---|---|---|
| M2-1 | Distinguir no percurso rápido, corte e aproximação; cada ligação com estado | **confirmado** | Há tipos distintos (`rapid`, `retract`, `cut`, `ramp`, `plunge`, `lead_in/out`, `link`, `dwell`, `arc_*`; `toolpath.py:1104-1122,4152,4209`), mas não há contrato de “aproximação” separado de `link`/lead e não há transformação de tipos em estados de segurança. O pós trata `link` como `G01` (`post.py:259-260,473-474`) e a varredura só distingue rapid/retract no teste de estoque (`pathcheck.py:224-226`). |
| M2-2 | Cada ligação tem `CLEAR`/`UNSAFE`/`UNKNOWN`; `UNKNOWN` nunca vira `CLEAR`; sem prova, retração conservadora ou bloqueio | **confirmado** | Não existe nenhum dos três estados no código (busca em `fcam/` sem ocorrências). `pathcheck._issue` só classifica `rapid/cut/shank/holder` (`pathcheck.py:269-284`); ausência de peça/material retorna `[]` (`129-130,151-152`); exceções em `_part_collision_for_pose` retornam `[]` (`145-146`); erro da varredura na UI vira `issues=[]` (`playback.py:1082-1086`) e a UI pode mostrar “Nenhuma colisão” (`1112-1114`). |
| M2-3 | Não reduzir altura de segurança só para encurtar percurso | **confirmado** | `_apply_link_policy` reduz `retract`/`rapid` para `min(retract, max(pz,nz)+safe)` sem consultar obstáculos (`toolpath.py:4174-4179`), após `_audit_rapids` (`toolpath.py:1356-1363`; ordem em `4371-4377`). O teste `test_p1_operations.py:202-215` exige essa redução. |
| M2-4 | Política de retração usada fica explícita na operação e no relatório | **confirmado** | Fica apenas em `ParametersJson.linking.retract_policy`/`safe_distance` (`operation_params.py:376-377`) e na UI (`operation_editor.py:2430-2438`); `result["retract_policy"]` só é gravado se mudou (`toolpath.py:4185-4190`), e pós/simulação/status não exibem nem validam a política (`post.py` não lê `retract_policy`). |
| M2-5 | Avisar o que não está modelado (fixação, castanha, haste) | **confirmado** | O aviso do mapa de alturas cobre só rebaixos (`sim/material.py:86`); `LatheRemoval` só avisa rosca (`390-391`). `Setup.Fixture` é texto livre (`document.py:271`; `setup_editor.py:729-731`; `setup_sheet.py:47-48`) e não é usado por colisão/pós. `collision.py:47-62` modela inserto/suporte simplificados sem castanhas/mordaças; `pathcheck.py:127-221` não verifica fixação/castanhas; `ensure_holder` (`collision.py:263+`) só pergunta dimensões do suporte via UI, não avisa sobre fixação. |
| M2-6 | Testes: duas regiões sem obstáculo; parede alta; ilha elevada; fixação perto; ferramenta longa/curta; geometria insuficiente deve dar `UNKNOWN` | **confirmado** | Existem testes de colisão de parede, haste/holder, aleta fina, rápido no bruto e torno (`test_sim.py:74-299`), mas nenhum testa estados `CLEAR/UNSAFE/UNKNOWN`, política `minimal/shortest` contra obstáculo, fixação/castanha, ilha elevada vs retração, ferramenta longa/curta em matriz de casos ou `UNKNOWN` por falta de geometria. |
| — | Pós aceita operação suprimida/em erro/rascunho | **descartado** | `post.py:85,104-116`; `lathe/post.py:49-59`; `wire/post.py:42-52` recusam esses estados; `fanuc_program` filtra suprimidas (`post.py:502,554`) e `_operation_section` recusa suprimida (`319-320`). |
| — | Furação de fresamento sem G98/G99 | **descartado** | Parâmetro `drill_return_plane` (`operation_params.py:168-171,1061-1064`), usado no pós (`post.py:185-188,399-402`), com teste que altera G-code (`test_p1_operations.py:148-200`). |

### Marco 3 — pós-processadores

| ID | Risco do plano | Status | Evidência (arquivo:linha) e observação |
|---|---|---|---|
| M3-1 | Cada pós declara e valida unidades, formato de arco (I/J/K ou R), planos G17/G18/G19, precisão decimal, ciclos suportados, plano de retorno G98/G99, limites de eixo e início/fim | **confirmado** | Não existe descritor/validador de capacidades. Fresamento fixa `G17 … G94` (`post.py:164,539`), torno fixa `G18 … G99` (`lathe/post.py:166,202`), fio fixa `G17 … G94` (`wire/post.py:185,228`). Decimais são fixos em `_num` 3 casas (`post.py:20-26`), `_fmt` 3 casas (`lathe/post.py:16-30`), `_num` 3 casas (`wire/post.py:23-29`). G98/G99 só é parâmetro na furação de fresamento; torno fixa G99 e não expõe retorno. Não há campos/validação de limites de eixo; `Machine`/`Fixture` são só texto (`document.py:271-272`; uso em `setup_sheet.py:47-48`). Início/fim de mill/lathe/wire existem no texto, mas sem validação de compatibilidade. |
| M3-2 | Etapa de validação antes de emitir; bloquear operação sem ferramenta válida, ciclo/eixo não suportado, coordenada fora do limite, movimento inválido, dados de máquina ausentes, ligação `UNSAFE`; `UNKNOWN` bloqueia/avisa conforme configuração | **confirmado** | A única checagem pré-emissão é status/suprimida/movimentos/ferramenta presente: `post.py:85,104-128`; `lathe/post.py:42-64` + `_tool_setup` `67-82`; `wire/post.py:36-57` (fio nem exige ferramenta). Não valida `validate_tool` completo no pós, ciclos não suportados caem em fallback silencioso (fresamento: `else` vira G81 em `post.py:227-229,441-443`; torno: `else` vira G01 em `lathe/post.py:129-130`; fio: `else` vira G01 em `wire/post.py:121-122`), não há limites de eixo/dados de máquina, não consulta colisão/`UNSAFE`/`UNKNOWN`. No fio, trajetória incompleta só gera comentário de aviso (`wire/post.py:135-137`); a confirmação é apenas diálogo na UI (`commands.py:415-427`; `operation_editor.py:4557-4572`), não bloqueio do pós. |
| M3-3 | Arcos: testar G02/G03 nos três planos, quadrantes, coordenadas negativas, perto de 180/360 e degenerados; linearizar com tolerância ou parar com erro claro | **confirmado** | Fresamento sempre emite G02/G03 em G17 com I/J (`post.py:263-270,477-484`) sem validar raio/coincidência nem suportar G18/G19; torno emite G02/G03 I/K (`lathe/post.py:120-124`) mas tem ramo `elif ... and mv.get("arc"): pass` (`118-119`) que descarta movimento com metadado `arc`; fio emite G02/G03 I/J em G17 (`wire/post.py:113-120`). O interpolador do simulador trata arco do torno como XY quando `k == 0` (`sim/path.py:28-63`); reproduzido `arc_ccw` de `(10,0,0)` para `(-10,0,0)` com `i=-10,k=0`: retorno em `t=0.5` foi `(0,10,0)` (interpretado como `x=0,y=10`), não um arco XZ. Testes cobrem só casos XY simples/lead-out (`test_sim.py:25-63`; `test_toolpath.py:806-824`; `test_p6.py:128-178`), sem os casos exigidos. |
| M3-4 | Pasta `tests/golden_gcode/` com casos pequenos e arquivos esperados revisados por humano antes de virarem referência | **confirmado** | Diretório inexistente (`ls tests/golden_gcode` falhou); os testes atuais são asserções por substring, não arquivos golden. Nenhum caso de troca de ferramenta/WCS/mm-pol/facear/contorno/cavidade com ilha/furação/arco/torno/canal/rosca em golden. |
| — | Pós não bloqueia operação suprimida/em erro/rascunho | **descartado** | Mesmos pontos de M2 (`post.py:85,104-116`; `lathe/post.py:49-59`; `wire/post.py:42-52`). |
| — | `G94` no fresamento e `G99` no torno estão ausentes | **descartado** | Fresamento emite `G94` (`post.py:164,539`); torno emite `G99` (`lathe/post.py:166,202`); fio emite `G94` (`wire/post.py:185,228`). O risco restante é a falta de opção/validação de G95/G98/G99 e a coerência de unidades/velocidade. |

---

## 7. Lista priorizada de problemas comprovados

Ordenada por risco de G-code incorreto/colisão e impacto no plano.

1. **[P0 — confirmado, reproduzido] Avanço do fresamento ignora RPM efetivo no modo velocidade de corte.** `post.py:134,355` usa `cutting["rpm"]` para `feed_rate`/`plunge`/`ramp`, enquanto `post.py:152,371` usa `effective_rpm` em `S`. Também ocorre em `simulation.py:49` e `sim/path.py:240-243`. Repro: `S3183` com `F50` em vez de `F318.3`.
2. **[P0 — confirmado, reproduzido] G20 do torno e do fio só troca o cabeçalho.** `lathe/post.py:163-166,198-202` e `wire/post.py:180-185,224-228` não aplicam fator; todos os valores continuam em mm (e `lathe` `G76` já vem em string mm/diâmetro de `lathe/toolpath.py:714-740`). Repro: `fanuc_lathe_gcode(unit="in")` emitiu `G00 X52.0 Z10.0`; `fanuc_gcode(wire, unit="in")` emitiu `G01 X-10 Y10 F6`.
3. **[P0 — confirmado] Política `minimal/shortest` reduz retração sem prova de obstáculo.** `toolpath.py:4130-4191`, especialmente `4174-4179`; roda depois de `_audit_rapids` (`4371-4377`) e antes do pós; `post.py` não valida nem mostra a política. Teste atual `test_p1_operations.py:202-215` consolida a redução.
4. **[P0 — confirmado] Sem estados `CLEAR/UNSAFE/UNKNOWN` e sem bloqueio de pós por colisão.** Ausência no código; `pathcheck.py:127-266,269-284`; falhas/ausência de geometria retornam lista vazia (`129-130,145-146,151-152,228-229`), e erro de varredura na UI vira `issues=[]` (`playback.py:1082-1086`), podendo exibir “Nenhuma colisão”. Não modela fixação/castanhas e só modela haste/suporte simplificados (`collision.py:19-109,186-260`).
5. **[P0/P1 — confirmado por leitura] Ordem insegura do cabeçalho de fresamento.** `G00 Z{clearance}` antes de `T.. M06`, `G43 H..` e do WCS (`post.py:166-173`); em programa composto, repetido em cada seção (`383-390`) com o mesmo problema; o cabeçalho do programa só declara G90/G94 (`535-542`).
6. **[P1 — confirmado, reproduzido] Coordenadas/WCS não centralizados e divergentes por família.** Subtrações repetidas em cada gerador (seção 2); torno recentra no bbox e ignora `WCSOrigin` (`lathe/geo.py:79-124`, repro `origin=[0,0,0]` com WCS `(100,50,0)`); `Setup` não tem rotação (`document.py:252-340`); programa composto força um único `wcs/unit/safe_z` de `setup0` para todas as seções (`post.py:525-534,362-367`); `lathe/post.py` e `wire/post.py` ignoram `wcs` e `safe_z` por completo (assinaturas em `lathe/post.py:151-153`, `wire/post.py:164-166`).
7. **[P1 — confirmado] Alturas seguras têm duas fontes não validadas entre si.** Alturas da operação (`operation_params.py:227-234,742-853`) vs `Setup.SafeZ` (`document.py:286`, `post_dialog.py:49-72`, usado em `post.py:147,366`); `validate_parameters` só valida as alturas da operação (`operation_params.py:1098-1106`), não o `safe_z` do pós contra retract/clearance.
8. **[P1 — confirmado, reproduzido] Arcos sem validação/planos e bug de interpolação XZ.** `post.py:263-270,477-484` (sempre G17/IJ), `wire/post.py:113-120`, `lathe/post.py:118-124` (ramo `pass` descarta `arc`); `sim/path.py:28-63` classifica arco XZ como XY quando `k=0` (repro `(0,10,0)` para arco no plano XZ). Nenhum teste de quadrantes/180/360/degenerados/3 planos.
9. **[P1 — confirmado] Validação pré-emissão ausente e fallbacks silenciosos.** `post.py:85-128`; `lathe/post.py:42-82`; `wire/post.py:36-57`; ciclos desconhecidos viram G81/G01 (`post.py:227-229,441-443`; `lathe/post.py:129-130`; `wire/post.py:121-122`); sem limites de eixo/dados de máquina; fio incompleto só avisa/confirma na UI (`wire/post.py:135-137`; `commands.py:415-427`; `operation_editor.py:4557-4572`).
10. **[P2 — confirmado] Simulação tem divergências de velocidade/unidade e limitações materiais.** `simulation.py:49`, `sim/path.py:240-243` usam RPM cru; `LatheRemoval` é perfil radial simplificado (`sim/material.py:381-466`); `HeightmapRemoval` não representa rebaixos (`79,86`); a expansão de rosca do torno em `sim/path.py:82-118` usa `x = raio*cos(ang)` com `y=0`, enquanto `LatheRemoval.apply_point` lê `x` como raio (`material.py:443-465`), podendo marcar corte excessivo na simulação; `bull_nose`/inserto de torno são aproximações de caixa/cilindros (`collision.py:47-94`). Isso é fidelidade de simulação, não altera o G76.
11. **[P2 — confirmado] Cobertura de testes insuficiente para os Marcos 1–3.** Ver seção 5: sem golden G-code, sem equivalência mm/in completa, sem torno/fio em G20, sem WCS/rotação/multi-setup, sem estados de ligação/obstáculos/`UNKNOWN`, sem arcos completos/planos/limites/ciclos não suportados, sem OpenCamLib real em subprocesso.

---

## 8. Plano proposto em commits pequenos (para depois da aprovação)

Ordem sugerida, cada commit com um assunto, teste próprio e sem alterar teste/G-code de referência existente para “fazer passar” (se algum teste existente precisar mudar, explicar antes o motivo). Não executar nada disto no Marco 0.

1. **M1-1 — Base de unidades/coordenadas e velocidade efetiva no fresamento**
   - Criar/centralizar helper de conversão e contexto de WCS (uma única função de transformação e teste de ida-e-volta com tolerância definida em um lugar).
   - Fazer `feed_rate`, `plunge_feed`, `ramp_feed`, `lead_*`, `transition_feed` e simulação usarem o mesmo RPM efetivo de `effective_rpm` (`post.py`, `simulation.py`, `sim/path.py`, `times.py` se aplicável).
   - Testes: `S` e `F` coerentes no modo `surface_speed`; resumo/pós/simulação com o mesmo `feed_rate`; teste de regressão do modo RPM.
2. **M1-2 — G20/G21 completo em fresamento, torno e fio**
   - Escalar coordenadas, avanços, raios/diâmetros, segurança, ciclos e `G76` nos três pós; corrigir comentário `mm` da seção composta.
   - Testes: mesmo percurso físico em mm e polegada (coordenadas ×25,4, avanços equivalentes, G20/G21, ciclo de furação, `G76` do torno, fio); nenhum teste existente deve ser afrouxado.
3. **M1-3 — Raio/diâmetro do torno em um único ponto**
   - Refatorar a rosca para o pós formatar `G76` a partir de dados neutros (ou dados em raio/diâmetro explicitamente documentados), convertendo diâmetro somente no pós junto com unidade.
   - Testes: X em diâmetro para G00/G01/G02/G03/G76; raio/diâmetro em mm e polegada; perfil interno/externo.
4. **M1-4 — Normalizar modos de avanço/velocidade e retorno**
   - Expor/validar G94/G95 no torno, G96/G97 já existente (corrigir unidade/arredondamento), G98/G99 configurável também no torno; garantir que `G94/G95` corresponda ao avanço emitido.
   - Testes: G94/G95, G96/G97, G98/G99 no torno e fresamento; velocidade de corte × RPM × avanço.
5. **M1-5 — WCS/setup fora da origem e rotação: suportar ou bloquear**
   - Definir explicitamente se `Setup` suporta rotação/WCS rotacionado; se não suportar, bloquear com mensagem clara antes de gerar/pós-processar; validar `WCSOrigin` no torno/fio e programa composto multi-setup (não forçar um único WCS silenciosamente).
   - Testes: peça na origem, deslocada e rotacionada; torno com `WCSOrigin`; programa com dois setups/WCS diferentes (suportar ou erro claro); ida-e-volta de transformação.
6. **M2-1 — Contrato de ligações e estados `CLEAR/UNSAFE/UNKNOWN`**
   - Definir estado/razão no resultado de cada ligação (ou estrutura equivalente no resultado neutro), manter `UNKNOWN` distinto de `CLEAR`, e exibir a política de retração no relatório/status.
   - Testes: ligação verificada sem obstáculo = `CLEAR`; colisão = `UNSAFE`; falta de geometria/material = `UNKNOWN`; `UNKNOWN` conservador/bloqueio configurável.
7. **M2-2 — Verificação de colisão na política de retração e bloqueio no pós**
   - Integrar a verificação de colisão/estoque à decisão de `minimal/shortest` (substituir redução cega por verificação; nunca baixar para `UNKNOWN`); bloquear/avisar conforme configuração antes de emitir; incluir aviso de fixação/castanhas não modeladas e não transformar falha de varredura em “sem colisão”.
   - Testes: duas regiões sem obstáculo; parede alta entre regiões; ilha elevada em cavidade; fixação/castanha perto; ferramenta longa/curta; falta de geometria ⇒ `UNKNOWN`; pós bloqueia `UNSAFE` e trata `UNKNOWN` conforme configuração.
8. **M3-1 — Validação pré-emissão e descritor de capacidades dos pós**
   - Criar validação antes de montar linhas: ferramenta válida, unidades, plano, formato de arco, precisão, ciclos suportados, G98/G99, limites de eixo/dados de máquina, início/fim; bloquear ou avisar (`UNKNOWN`) por configuração; corrigir ordem do cabeçalho (WCS/ferramenta/segurança) e remover fallbacks silenciosos de ciclo/movimento.
   - Testes: cada condição de bloqueio; unidade/plano/ciclo não suportado; limite de eixo; movimento inválido; ligação `UNSAFE`/`UNKNOWN`; ordem do cabeçalho.
9. **M3-2 — Arcos completos nos três planos**
   - Testar/validar G02/G03 em G17/G18/G19, quatro quadrantes, coordenadas negativas, 180°/360°, raio inválido/pontos coincidentes; linearizar com tolerância configurável ou retornar erro claro; corrigir `sim/path.py` para arcos XZ com `K=0` e o ramo `pass` do torno.
   - Testes paramétricos desses casos e comparação com golden/valores calculados.
10. **M3-3 — Casos golden revisados**
    - Criar `tests/golden_gcode/` com casos pequenos (facear, contorno externo, cavidade com ilha, furação, arco, perfil externo e facear no torno, canal, rosca, troca de ferramenta, mudança de WCS, mm e polegada), marcando os arquivos como **candidatos** até revisão humana antes de virarem referência; testes não devem apenas gerar e aceitar a própria saída.

---

## Encerramento do Marco 0

- **Resumo**: o código tem uma base funcional ampla (2,5D, 3D, torno, fio, simulação por mapa de alturas/perfil radial e colisão OpenCascade pontual), mas o contrato entre trajetória, simulação e pós é fraco nos pontos centrais do plano: unidades só completas no fresamento, WCS/transformações duplicados, retração agressiva sem prova, ausência de estados de ligação e ausência de validação pré-emissão.
- **Evidências**: todas as referências de arquivo/linha e as quatro reproduções desta auditoria estão nas seções 2, 3 e 6.
- **Solução proposta**: commits pequenos do plano acima, sem implementar antes da aprovação.
- **Arquivos alterados neste marco**: somente `docs/AUDITORIA_0.md` (o `docs/PLANO_CONFIABILIDADE.md` já estava não rastreado no workspace e não foi modificado). Nenhum código, teste, recurso ou `.FCStd` foi alterado.
- **Testes executados**: `scripts/test.sh` 168/168 OK; `scripts/test_ui.sh` OK; `scripts/test_gui.sh` OK (offscreen, sem GL válido).
- **Compatibilidade `.FCStd`**: nenhuma alteração de esquema neste marco. O código atual restaura propriedades ausentes com `_ensure_props()`/`_ensure_toolpath_prop()` (`document.py:252-340,345-347,356-407`), e os testes existentes de salvar/reabrir passam; não há campo de versão de esquema. Qualquer propriedade nova dos marcos seguintes deve seguir esse padrão e ganhar teste de reabertura/migração.
- **Riscos restantes**: não há garantia de máquina; simulação visual/numérica não substitui o simulador do comando e a validação na máquina real. A cobertura de testes ainda não prova os cenários dos Marcos 1–3 (seção 5).
- **Próximo passo**: **aguardar aprovação do usuário** antes de iniciar o Marco 1. Não fazer alterações de código neste momento.
