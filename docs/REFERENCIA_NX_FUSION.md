# Referências consultadas (NX CAM e Fusion 360 CAM)

Resumo das referências nos PDFs de `pdf/` usadas para a janela de seleção e
para os conceitos de geometria/limite das operações.

## NX CAM (`pdf/nx_cam_apostila_completa.pdf`, `face_milling.pdf`, `acabamento_de_paredes.pdf`, `tutorial_mill_finish.pdf`, `tutorial_superficie.pdf`)

- **Workpiece**: reúne **Part** (peça final), **Blank** (matéria-prima) e
  **Check** (geometria de evita/prevenção, ex.: fixação).
- **MILL_BOUNDARY** (usinagem planar 2,5/3 eixos): fronteiras **Part**,
  **Blank**, **Check**, **Trim Boundary** (fronteira de restrição) e
  **Floor Plane** (plano do fundo). Há offsets de grupo (`Part Offset`,
  `Boundary Offset`, `Member Offset`).
- **MILL_AREA**: **Part**, **Check**, **Cut Area** (área de corte: seleção
  direta de face/região), **Wall** (parede) e **Trim Boundary**.
- **Face Milling**:
  - **Face Boundary**: face/curvas/pontos no plano de altura final;
  - **Check**: corpo ou boundary para evitar;
  - **Cut Area**: seleção direta das faces/região a usinar;
  - **Wall Geometry**: seleção manual ou **Automatic Walls** (paredes
    adjacentes à Cut Area; permite remover/editar/adicionar);
  - **Cut Pattern**, **Stepover** (Constant/Scallop/% Tool Flat/Variable
    Average), **Blank Distance** (excesso em Z) e **Depth per Cut**.
- **Cut Area + Walls**: a parede é vinculada à área de corte; permite
  sobremetal de parede (`Wall Stock`) diferente do `Part Stock`.
- Nos slides de `face_milling.pdf` e `acabamento_de_paredes.pdf` aparecem o
  Operation Navigator, o **Geometry View** (MCS/WORKPIECE) e os diálogos de
  seleção de Cut Area / Walls / Face Boundary nas operações de Face Milling e
  acabamento de paredes.

## Fusion 360 CAM (`Autodesk Fusion 360 CAM.pdf`, `Class_Handout_MFG321728_Paul_Clauss.pdf`, `IM3206...pdf`, `MFG226547...pdf`)

- **2D Contour**: arestas/faces/sketch em laços fechados, laços parciais
  (open chain) ou arestas únicas; a seta no contorno alterna cortar por
  **fora** ou **por dentro** do perfil.
- **Pocket/Contour Selections** definem onde a ferramenta pode se mover;
  **Stock Contour Selections** definem a região de material a remover.
- **3D Machining Boundary**: limite de usinagem com condição **tool inside
  boundary**, **tool center on boundary** ou **tool outside boundary**.
- **Geometry Selections**: Open Chain, Closed Chain, Silhouette, Hole Faces,
  Faces etc.; cada item aparece como seleção editável (com X para limpar).
- **Pockets/roughing**: o lado escolhido define onde a região é recortada:
  dentro da área (o contorno/face vira cavidade) ou fora da área (a
  face/contorno vira ilha protegida e a usinagem fica ao redor, no bruto).

## Tolerâncias (`pdf/nx_cam_apostila_completa.pdf`, seção de métodos)

- O material cita **Intol/Outtol = Tolerância Cordal** (precisão das
  interpolações/raios) e `sobre-metal + tolerâncias` por método de usinagem.
- Menciona ainda **tolerância de 0,03 mm** em usinagem aeronáutica e valores
  menores para acabamento; no FCam o Setup guarda **tolerância de acabamento
  (0,01 mm)** e **de desbaste (0,03 mm)**, e cada operação pode sobrescrever
  o valor (Bolsão, Adaptive e Desbaste 3D herdam a de desbaste; contorno,
  Facear e demais usam a de acabamento).

## Correspondência no FCam

- Janela de seleção (`ContourSelectionBar`): lista **Conjunto | Tipo |
  Seleção | Itens** com **contorno fechado (cadeia fechada)**, **cadeia
  aberta**, face, sketch e furos; filtro por tipo; lado **Fora/Dentro/Sobre**;
  sentido de corte; **Lado da boundary (Dentro da área / Fora da área)** para
  Bolsão/Adaptive; e para Facear/3D **Fronteira (Bruto/Seleção)** + **Posição
  da ferramenta (Dentro/Centro/Fora)**. No modo **Cadeia aberta**, uma aresta
  única não é expandida em laço fechado.
- Já existentes no painel: `side`, `direction`, `boundary_mode`,
  `tool_position`, `boundary_offset`, `boundary_side` e contorno do bruto da
  cavidade.
- Implementados também: **Cut Area**, **Wall Geometry (Automática)**, **Check/
  Avoid**, **Trim Boundary**, **Blank Distance**, **Floor Stock** e
  **Wall Stock** em `fcam/toolpath.py`/`fcam/mill3d/workspace.py`.
