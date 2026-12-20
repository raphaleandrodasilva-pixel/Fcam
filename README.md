# FCam — workbench CAM para FreeCAD

Bancada CAM própria para FreeCAD com fluxo por operação no estilo dos CAMs
modernos: setup, operação, ferramenta, geometria, alturas, passes e ligações
(lead-in, lead-out, rampa) definidos no mesmo lugar, com prévia imediata.
Cobre **fresamento 2D/3D, torneamento, fio (erosão), simulação com remoção de
material, verificação de colisão e pós-processadores Fanuc, Fagor, Heidenhain
e dialetos GRBL/LinuxCNC/Mach3/Mach4**.

Estado atual: fresamento 2D/3D, furação, torno, fio, simulação e pós estão
implementados, com testes de núcleo, interface e um cenário 2D de ponta a
ponta. Onde algo ficou simplificado ou sem validação em ambiente real, isso
está declarado abaixo e também na tela (avisos no painel de operação/simulação
e na árvore).

## Capturas reais

### Peça e caminhos

Caminhos gerados pelo FCam numa peça de teste (bloco 100×60×20 com cavidade,
ressalto e furos). As imagens saem do próprio motor do FCam, sem edição: a
geometria e os movimentos são os mesmos que viram G-code.

![Adaptive 2D na cavidade com ressalto, com a ferramenta (corte, haste e suporte)](docs/capturas/adaptive_ferramenta.png)

![Adaptive, contorno externo e furação na mesma peça](docs/capturas/operacoes_2d.png)

![Adaptive visto de cima: engajamento constante contornando o ressalto](docs/capturas/adaptive_topo.png)

### Peça programada no FCam — capturas do workbench

Peça aberta no FreeCAD 26.3 com o workbench **FCam** ativo. O trabalho CAM tem
o setup com WCS G54 e cinco operações geradas: **Facear 1**, **Adaptive 2D 1**,
**Cavidade 2D 1**, **Furação 1** e **Interpolação helicoidal (furo) 1**.

![Workbench FCam com a peça programada, árvore de operações e trajetórias](docs/capturas/peca_fcam_isometrico.png)

Vista isométrica: cortes em azul, rápidos/ligações em laranja e fronteiras em
rosa; na árvore aparecem o trabalho CAM, o setup, o WCS, as ferramentas e as
cinco operações programadas.

![Peça programada vista de topo com as trajetórias das operações](docs/capturas/peca_fcam_topo.png)

Vista de topo da mesma peça, mostrando a distribuição das passadas de Facear,
Adaptive 2D, Cavidade 2D, Furação e Interpolação helicoidal.

![Operação selecionada na árvore com o painel de propriedades do CAM](docs/capturas/peca_fcam_operacoes.png)

Operação selecionada com o painel de propriedades do FCam: parâmetros,
ferramenta, status, grupo de prévia e dados da trajetória.

![Simulação 3D do percurso no workbench FCam](docs/capturas/peca_fcam_simulacao.png)

Simulação 3D do percurso da operação selecionada, com ferramenta, haste,
suporte, bruto, peça, player, velocidade e comparação com a peça.

### Preferências

Editar → Preferências → FCam: recursos que dependem da interface do FreeCAD
podem ser desligados, e o diagnóstico de compatibilidade grava um log
OK/FALHOU depois de atualizar o FreeCAD.

![Página de preferências do FCam](docs/capturas/preferencias_fcam.png)

### Simulação

Painel de simulação 3D (mostrar, bruto, trajetória, alcance e avisos de
limitação):

![Painel de simulação 3D](docs/capturas/proposta_painel_simulacao.png)

## O que funciona

- Workbench **FCam** registrada no FreeCAD (menu e faixa em abas Fresamento,
  Torneamento e Fio (erosão)).
- **Faixa rolável** em telas estreitas/DPI alto (cada aba tem rolagem
  horizontal, botões de 80 px e ícones próprios de 40 px, sem espremer o
  layout; testada em 1093×614 lógicos, equivalente a 1366×768 a 125%) e painel
  nativo **Tasks** oculto dentro da bancada.
- **Árvore CAM** salva no `.FCStd`:
  - `FcamJob` (trabalho CAM), `FcamSetup` (máquina, tipo, modelo, WCS,
    estoque, fixação, pós e planos do torno/fio), `FcamTool` (ferramenta
    embutida na pasta Ferramentas do setup) e `FcamOperation` (parâmetros,
    geometria, estado e trajetória).
- **Editor de Setup**: abas Setup, Estoque, Prévia 3D interativa e
  Pós-processamento; estoque caixa fixa, caixa relativa ao modelo ou cilindro;
  WCS G54–G59 com pontos clicáveis no estoque e nos planos do torno/fio.
- **Painel de Operação** (não modal durante a seleção no viewport):
  - **Ferramenta:** ferramenta do documento, preset de corte, RPM, avanço por
    dente, mergulho/rampa, refrigeração, avanço calculado e inserção pelo
    gerenciador;
  - **Geometria:** seleção no viewport 3D para todas as estratégias; clique em
    aresta horizontal completa o laço planar; cadeias abertas/fechadas
    múltiplas; seta de lado/sentido; furos detectados por face cilíndrica com
    topo/fundo, mesmo diâmetro, filtro de Ø e edição item a item
    (remover/substituir) de Cut Area, Wall, Check/Avoid, Trim e grupos extras,
    com persistência; ilhas aninhadas no modo **Fora da área**;
  - **Alturas:** clearance, retração, entrada, topo e fundo por referência +
    deslocamento, com sobrescrita local por operação e retorno ao padrão;
  - **Passes:** profundidades múltiplas, passo lateral, sobremetal
    radial/axial, acabamento; opções específicas por estratégia; **Tolerância e
    Suavização** disponíveis para todas as estratégias (inclusive torno, fio e
    furação);
  - **Ligações:** lead-in/lead-out, sobreposição, rampa, pontos de entrada e
    saída automáticos/absolutos/clicados no modelo;
  - **Prévia ao vivo** da operação nova com debounce e cancelamento do cálculo
    anterior; Cancelar não cria objeto no documento;
  - **Modelos de furação:** preset ou modelos salvos com **editor de vários
    passos** (centro/furo/rosca, ciclo, Ø, peck, dwell; adicionar, remover,
    reordenar, salvar e excluir).
- **Estratégias 2D e furação:** Adaptive, Cavidade, Facear, Contorno 2D,
  Canal, Trace, Chanfro, Engrave, Furação (furar, quebra-cavaco, pica-pau,
  roscar), Bore, Circular e Rosca; Rest 2D por booleana de áreas (sobra da
  ferramenta anterior) no contorno fechado, Cavidade e Adaptive; pré-furação como **operação de furação separada** com ferramenta
  própria; Trace/Engrave com offset pela **normal da superfície** em modelo
  inclinado; Arcos G2/G3 no pós.
- **Estratégias 3D:** Desbaste, Paralelo, Contorno 3D (waterline), Horizontal,
  Scallop, Pencil e Sobra 3D; classificação de arestas de canto
  convexas/concavas, metadados de tolerância/suavização; cálculo próprio
  (drop-cutter/waterline exatos, validados contra geometria analítica);
  OpenCamLib opcional com `FCAM_USE_OCL=1`.
- **Torneamento:** Facear, Perfil externo, Mandrilar, Canal, Corte, Rosca
  (G76 externa/interna, multi-entradas, acabamento e passadas vazias) e Furar
  centro; detecção de perfil no modelo, remoção de rebaixos não usináveis com
  aviso e pós Fanuc de torno (G50/G96/G97/G76).
- **Fio (erosão):** setup de fio (espessura, zero, guias), Contorno 2/4 eixos,
  cônico, sem retalho, offsets/compensação G41/G42 ou CAM (nunca os dois),
  ponte, ponto de sincronismo dos 4 eixos clicável, compensação de canto
  cônico, marcador de canto no viewport e aviso/confirmacão para G-code
  incompleto (no-core sem retalho).
- **Ações de operação:** menu de contexto com Editar, Duplicar (Ctrl+D),
  **Derivar como** (outra estratégia da mesma família mantendo parâmetros e
  geometria), **arrastar a operação na árvore** (soltar sobre outra operação
  ou no Setup para reordenar o programa, inclusive a partir de pastas),
  **Mover para cima/baixo**, **Ver log/avisos**, Regenerar, Excluir,
  **Mover para setup** (somente setups compatíveis; recalcula no WCS novo e
  avisa se falhar, marcando Erro) e mover para pasta. A seleção de geometria é
  feita sem fechar o painel: o editor fica não modal, a geometria atualiza ao
  vivo e uma mini-barra flutuante permite aceitar, inverter o sentido ou
  cancelar; a seta de sentido no viewport também é clicável.
- **Gerenciador de ferramentas** completo: biblioteca padrão + do usuário,
  favoritas, busca, criar/duplicar/editar/excluir/importar/exportar, abas
  Geral/Geometria/Suporte/Dados de corte, prévia 2D, validação e **Inserir no
  documento**.
- **Simulação 3D** única (o simulador 2D legado foi removido) com painel flutuante: mostrar ferramenta/haste/suporte/
  peça/bruto, bruto sólido/transparente/oculto, trajetória toda/até a
  posição/oculta, rápidos, alcance por operação ou todas do setup, barra de
  reprodução com velocidade 0,25×–50×, barra de informação e remoção de
  material por mapa de alturas 3 eixos (fresamento) ou perfil de torno.
- **Comparação com a peça:** verde = ok, azul = sobremetal, vermelho =
  invasão, com tolerância ajustável (fresamento 3 eixos por célula e torno
  por fatias).
- **Verificação de colisão:** varredura do percurso inteiro com subdivisão por
  diâmetro da ferramenta/espessura mínima (detecta aleta de 0,3 mm), rápido
  atravessando bruto restante, haste/suporte contra peça e bruto, lista de
  ocorrências clicável e cancelamento cooperativo.
- **Pós-processadores por perfil no Setup:** Fanuc nativo (fresamento, torno
  e fio), Heidenhain e Fagor, além dos dialetos GRBL, LinuxCNC e
  Mach3/Mach4; gerenciador de pós por tipo de máquina e fabricante, com perfis
  editáveis, originais de fábrica preservados e restauração. A
  incompatibilidade de família/unidade/rotação de WCS é bloqueada com mensagem
  clara; G-code só para operação **Gerada** (recusa Rascunho, Desatualizada ou
  Erro; no fio incompleto pede confirmação).
- **WCS manipulável no Setup:** nó `WCS — G5x` na árvore com origem e rotação
  (campos X/Y/Z e alinhar Z à face / X à aresta selecionada), tríade no
  viewport e compensação de peça inclinada no pós Fanuc nativo (arcos são
  bloqueados sob WCS rotacionado).
- **Modo de rotação pelo Setup:** Fresamento usa RPM/G97, Torneamento usa
  velocidade de corte/G96, Mill-turn escolhe na operação e Fio oculta os
  campos de rotação.
- **Árvore CAM:** operações, pastas e o nó WCS aparecem dentro do Setup; a
  exclusão da operação também remove a pasta `Trajetória` órfã. O pós mostra
  qual WCS pertence a cada Setup.
- **Interface limpa:** tooltips claros de alto contraste independentes do tema,
  ajuda contextual oculta (`?`) no lugar dos textos tutoriais fixos da aba
  Geometria, prévia 3D temporária da ferramenta ao selecioná-la na árvore e
  indicador visual de lado/sentido (setas, offset e início/fim) em contornos;
  cada item da lista de contornos exibe ↻ horário / ↺ anti-horário e permite
  inverter o sentido com um clique.
- **Verificar posição:** clique no percurso leva a ferramenta ao ponto (o
  clique reconhece o caminho, não a peça), setas ←/→, Esc e o mesmo **player**
  da simulação (início, passo, play/pausa, fim, barra e velocidade). Mostra só
  peça e percurso (o bruto não é desenhado) e a peça some quando o Body está
  oculto. A ferramenta vira **sólidos temporários selecionáveis** (corte,
  haste, suporte e eixo de centro) para medir com o **Measure** do FreeCAD,
  com realce/ímã de arestas ao passar o mouse; tudo é removido ao sair.
- **Setup ativo:** como o "Active body" do PartDesign — botão direito →
  **Ativar setup**, ícone com marca verde; novas operações entram no setup
  ativo e aparecem dentro dele na árvore.
- **Menu de contexto do FCam:** dentro da bancada o botão direito mostra só os
  comandos do FCam (Setup, Operação e Trabalho) e abre junto ao clique; nas
  outras bancadas o menu do FreeCAD fica intacto.
- **Painel Tasks:** oculto na bancada, mas aparece sozinho enquanto um comando
  nativo precisa dele (Measure, Sketcher…), escondendo Relatório/console.
- **Padrões do usuário (botão ⋮):** salvar os valores atuais como padrão em
  Setup, Operações, Gerenciador e Editor de ferramentas (vale para itens
  novos).
- **WCS dinâmico no estilo NX:** manipulador para mover e girar o WCS no
  viewport com incremento ajustável (passos de 15° na rotação).
- **Fronteiras em etapas:** adicionar contorno (face, sketch ou linhas do
  Draft), escolher **Dentro/Fora** e só então liberar o próximo; zonas de
  evitar e janelas (manter dentro) na mesma lista.
- **Avanço e rotação no estilo Fusion:** RPM ⇄ velocidade de corte ligados,
  **avanço de corte (mm/min) em destaque** com o avanço por dente recalculado
  e a fórmula Vf = fz × Z × n; avanços de entrada, saída, transição, rampa,
  mergulho e retração na mesma aba.
- **Ilustração animada do parâmetro em foco:** ao editar passes, passo lateral,
  profundidades, rampa, alturas, furação, ligações ou velocidades, o painel
  lateral mostra um esquema animado com os valores atuais da operação (estilo
  NX), mantendo o foco no campo escolhido.
- **Refrigeração com código M:** Inundação (M08) e Ar comprimido (M07); os
  demais ficam sem código fixo (variam por fabricante).
- **Chanfro 2D** pela largura do chanfro e afastamento da ponta (geometria
  da ferramenta), com erro claro se o chanfro não cabe na ferramenta.
- **Colisão com a ferramenta modelada (opcional):** nas Ligações, usar haste,
  pescoço e suporte modelados ou só o diâmetro; colisão em corte vira UNSAFE e
  bloqueia o pós.
- **Adaptive sem travar:** prévia ao vivo com progresso e cancelamento, motor
  `area.Adaptive2d` com tolerância mínima configurável e pré-filtro rápido da
  verificação de ligações.
- **Preferências (Editar → Preferências → FCam):** liga/desliga dos recursos
  que dependem da interface do FreeCAD (incluindo painel de propriedades só
  para elementos do CAM), padrões (Adaptive rápido, colisão com ferramenta
  modelada, velocidade do player), conjunto de ícones automático/claro/escuro
  e restauração das bibliotecas de ferramentas e pós-processadores de fábrica.
- **Diagnóstico de compatibilidade** (menu FCam ou Preferências): depois de
  atualizar o FreeCAD, testa motor do Adaptive, OpenCASCADE, painéis, menu,
  seleção, vista 3D e Measure e grava `fcam_diagnostico.txt` com OK/FALHOU.

## Limitações declaradas na tela

- **Mapa de alturas 3 eixos não representa rebaixos/undercuts** — limitação
  técnica documentada (não é mais exibida como aviso no painel de simulação).
- **Rosca no torno** — simulada com o filete helicoidal em V (passo, entradas e
  ângulo da operação), na profundidade final do ciclo G76.
- **OpenCamLib opcional e não validada** — o padrão é o cálculo próprio
  (drop-cutter/waterline 3D exatos, conferidos em `tests/test_mill3d_exact.py`).
  A OpenCamLib só é usada com `FCAM_USE_OCL=1` e, nesse caso, aparece um aviso
  para conferir o percurso. Ela não tem pacote para o Python 3.12 do FreeCAD 1.x.

Outras simplificações conhecidas:
A pré-furação cria ferramenta própria de broca derivada do diâmetro
(ou `pre_drill_tool_diameter`), sem escolher da biblioteca;
tolerância/suavização têm tratamento próprio por família; editor de modelos de
furação edita papel/ciclo/Ø/peck/dwell com dados de corte padrão.

## Instalação no FreeCAD

O addon é um pacote no formato do Addon Manager (`package.xml`, licença
LGPL-2.1-or-later em `LICENSE`). Para instalar manualmente, coloque a pasta na
pasta `Mod` do usuário do FreeCAD. Para o FreeCAD snap:

```bash
mkdir -p ~/snap/freecad/common/Mod
ln -sfn "<pasta onde você clonou>/Fcam2" ~/snap/freecad/common/Mod/Fcam2
```

Para outras instalações, use a pasta `Mod` correspondente (por exemplo
`~/.local/share/FreeCAD/Mod/Fcam2`). Depois **reinicie o FreeCAD** e escolha
**FCam** no seletor de workbenches.

## Como usar

1. Escolha a workbench **FCam**.
2. Selecione um corpo no modelo e clique em **Novo setup**: o grupo
   `Trabalho CAM` é criado sozinho na primeira vez e o painel abre com o
   modelo já escolhido e um estoque inicial; ajuste estoque, WCS, tipo de
   operação e dados do programa e clique em **Salvar setup**. Duplo clique no
   setup reabre o painel; com vários setups, use **Ativar setup** no botão
   direito para escolher onde as novas operações entram.
3. **Gerenciador de ferramentas** abre a biblioteca. Ferramentas padrão são
   somente leitura: use **Duplicar** para editar em “Minha biblioteca”.
   **Inserir no documento** copia a ferramenta selecionada para o trabalho CAM
   ativo.
4. **Nova operação** abre o painel. Escolha a estratégia (pela faixa, menu ou
   botão), configure Ferramenta, Geometria, Alturas, Passes e Ligações e clique
   em **Criar operação**. A prévia atualiza ao vivo; a operação passa para
   **Gerada** com a trajetória no viewport. Duplo clique reabre; o botão direito
   oferece editar, duplicar, regenerar, excluir e mover para setup.
5. Com a operação selecionada, use **Simular**, **Verificar posição** e
   **G-code** na faixa ou no painel (o pós vem do perfil escolhido no Setup).
6. Depois de atualizar o FreeCAD, rode **FCam → Diagnóstico de
   compatibilidade**; se algo da interface parar de funcionar, desligue o
   recurso em **Editar → Preferências → FCam**.

Arquivos do usuário:

- Biblioteca: `UserAppData/Fcam/libraries/user.fctools`
  (no snap: `~/snap/freecad/common/Fcam/libraries/user.fctools`).
- Modelos de furação: `UserAppData/Fcam/drill_templates.json`.
- Padrões do usuário (botão ⋮) e preferências: parâmetros do FreeCAD
  (`BaseApp/Preferences/Mod/Fcam`).
- Log do diagnóstico: `UserAppData/fcam_diagnostico.txt`.
- Arquivos corrompidos do usuário são copiados para `.corrompido-<data>.bak` e
  a workbench continua com a biblioteca padrão.

## Testes

Os testes rodam dentro do FreeCAD (`freecad.cmd` para núcleo e
`freecad` offscreen para GUI):

```bash
scripts/test_quick.sh # dia a dia (~2,5 min): pula os testes lentos de tests/slow_tests.txt
scripts/test.sh       # completa (~10 min), antes de commit/push: núcleo, geometria, pós, simulação…
scripts/test_ui.sh    # painéis e diálogos em Qt offscreen
scripts/test_gui.sh   # workbench carregada no FreeCAD com GUI offscreen
```

Para testar mudanças sem reiniciar o FreeCAD, rode no console Python:
`exec(open("<pasta do Fcam2>/reload_fcam.py").read())` (fecha verificação/
simulação abertas e recarrega os módulos; ViewProviders novos pedem reabrir o
documento).

## Estrutura

```text
InitGui.py                  registro da workbench no FreeCAD
package.xml                 metadados do addon (Addon Manager)
LICENSE                     GNU LGPL 2.1 (LGPL-2.1-or-later)
fcam/
  models.py, library.py     ferramentas, materiais, refrigeração, bibliotecas
  document.py               objetos CAM persistentes, ViewProviders, setup ativo,
                            menus de contexto, mover setup
  operations.py             registro dos tipos de operação
  operation_params.py       parâmetros, alturas, validação e resumo
  operation_editor.py       painel de operação (monta os mixins de opeditor/)
  opeditor/                 abas e partes do painel (passes, ligações, seleção ao vivo…)
  toolpath/                 2D por estratégia (contour, face, pocket, drill), entrada, máscaras e ligações
  strategies_extra.py       Trace/Engrave por normal, adaptive, circular, rosca
  area_adaptive.py          adaptador do motor area.Adaptive2d (progresso/cancelar)
  links.py                  verificação de ligações e colisão (envelope + booleanos)
  wcs_editor.py, wcs_manipulator.py, wcs_overlay.py   WCS e manipulador estilo NX
  user_defaults.py          padrões do usuário (botão ⋮)
  preferences.py            página Editar → Preferências → FCam
  user_defaults.py, ui_messages.py, factory.py
                            padrões do usuário, mensagens e restauração
  property_filter.py        painel de propriedades só para seleção CAM
  diagnostics.py            diagnóstico de compatibilidade com o FreeCAD
  post.py, post_profiles.py, post_validation.py, post_freecad.py, post_dialog.py
                            pós-processadores, perfis e validação
  post_heidenhain.py        dialeto Heidenhain Klartext
  post_manager.py           gerenciador de pós por máquina/fabricante
  factory.py                bibliotecas de fábrica e restauração
  param_illustration.py     ilustração animada do parâmetro em foco
  tool_preview.py           prévia 3D da ferramenta selecionada na árvore
  mill3d/                   3D (base/drop-cutter, toolpath, OCL opcional)
  lathe/                    torno (geo, toolpath, post)
  wire/                     fio/erosão (geo, toolpath, post, sync/cantos)
  sim/                      simulação 3D, verificar posição, material, colisão
  drill_templates.py        persistência de modelos de furação
  drill_template_editor.py  editor de modelos com vários passos
  ribbon.py                 faixa rolável, ícones e controle do painel Tasks
  tool_manager.py, tool_editor.py, setup_editor.py, preview.py
  commands.py, icons.py, paths.py, theme.py, version.py
resources/
  icons/*.svg, tools/starter_library.json
scripts/
  generate_icons.py, test.sh, test_quick.sh, test_ui.sh, test_gui.sh
reload_fcam.py              recarregar o FCam sem reiniciar o FreeCAD
tests/
docs/
  capturas/, mockups/
```

## Referências e licença

Os PDFs em `pdf/` (Fusion 360 CAM, apostilas de fresamento 2D/3D e setup de
torneamento) são usados apenas como referência de fluxo, abas, parâmetros,
alturas, ligações e biblioteca de ferramentas. Nenhum texto, ícone ou arquivo
da Autodesk é copiado para a workbench. O projeto é distribuído sob
**LGPL-2.1-or-later** (veja `LICENSE`).
