# FCam — workbench CAM para FreeCAD

Bancada CAM própria para FreeCAD com fluxo por operação no estilo dos CAMs
modernos: setup, operação, ferramenta, geometria, alturas, passes e ligações
(lead-in, lead-out, rampa) definidos no mesmo lugar, com prévia imediata.
Cobre **fresamento 2D/3D, torneamento, fio (erosão), simulação com remoção de
material, verificação de colisão e pós-processador Fanuc**.

Estado atual: as etapas **E0 a E9** de `docs/PENDENCIAS_V2.md` estão
implementadas, com testes de núcleo, interface e integração GUI. Onde algo
ficou simplificado ou sem validação em ambiente real, isso está declarado
abaixo e também na tela (avisos no painel de operação/simulação e na árvore).

## Capturas reais

### Peça e caminhos

Caminhos gerados pelo FCam numa peça de teste (bloco 100×60×20 com cavidade,
ressalto e furos). As imagens saem do próprio motor do FCam, sem edição: a
geometria e os movimentos são os mesmos que viram G-code.

![Adaptive 2D na cavidade com ressalto, com a ferramenta (corte, haste e suporte)](docs/capturas/adaptive_ferramenta.png)

![Adaptive, contorno externo e furação na mesma peça](docs/capturas/operacoes_2d.png)

![Adaptive visto de cima: engajamento constante contornando o ressalto](docs/capturas/adaptive_topo.png)

Em azul os movimentos de corte, em laranja tracejado os rápidos; no
contorno (verde) aparecem as passadas em profundidade e na furação (rosa) os
ciclos nos furos.

### Preferências

Editar → Preferências → FCam: recursos que dependem da interface do FreeCAD
podem ser desligados, e o diagnóstico de compatibilidade grava um log
OK/FALHOU depois de atualizar o FreeCAD.

![Página de preferências do FCam](docs/capturas/preferencias_fcam.png)

### Interface

Capturas reais da janela do FreeCAD (offscreen, com a workbench FCam ativa):

![Aba Fresamento — faixa e grupos 2D, 3D, Furação e Ações](docs/capturas/1_aba_fresamento.png)

![Aba Torneamento — seis estratégias de torno visíveis](docs/capturas/2_aba_torneamento.png)

![Aba Fio (erosão) — 2 eixos, cônico e 4 eixos](docs/capturas/3_aba_fio.png)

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
  roscar), Bore, Circular e Rosca; Rest 2D por diferença de áreas no contorno
  fechado; pré-furação como **operação de furação separada** com ferramenta
  própria; Trace/Engrave com offset pela **normal da superfície** em modelo
  inclinado; Arcos G2/G3 no pós.
- **Estratégias 3D:** Desbaste, Paralelo, Contorno 3D (waterline), Horizontal,
  Scallop, Pencil e Sobra 3D; classificação de arestas de canto
  convexas/concavas, metadados de tolerância/suavização; cálculo próprio
  (drop-cutter/waterline e offsets) e uso de OpenCamLib quando disponível.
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
  geometria), **Mover para cima/baixo**, **Ver log/avisos**, Regenerar, Excluir,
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
  e fio) e scripts do FreeCAD CAM (GRBL, LinuxCNC, Mach3/Mach4 e Heidenhain)
  para fresamento; a incompatibilidade de família/unidade/rotação de WCS é
  bloqueada com mensagem clara. G-code só para operação **Gerada** (recusa
  Rascunho, Desatualizada ou Erro; no fio incompleto pede confirmação).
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
- **Verificar posição e simulação:** clique nas linhas do percurso funciona
  com o viewport focado ou não, setas ←/→ e Esc funcionam, e a varredura de
  colisão usa amostragem adaptativa com cache de poses para percursos longos.

## Limitações declaradas na tela

- **Mapa de alturas 3 eixos não representa rebaixos/undercuts** — limitação
  técnica documentada (não é mais exibida como aviso no painel de simulação).
- **Rosca no torno usa perfil simplificado na simulação** — aviso no painel de
  simulação ao abrir uma operação de rosca do torno.
- **OpenCamLib real não validada** — o cálculo próprio (drop-cutter/waterline
  3D) é usado como fallback com aviso no painel de operação 3D e na mensagem
  de status/resultado da operação; mesmo quando a OpenCamLib é detectada, o
  aviso orienta conferir o percurso e testar na máquina do autor.

Outras simplificações conhecidas (detalhadas em `docs/RELATORIO.md`):
Rest 2D booleano cobre contorno fechado (Cavidade/Adaptive seguem com seus
offsets); a pré-furação cria ferramenta própria de broca derivada do diâmetro
(ou `pre_drill_tool_diameter`), sem escolher da biblioteca; Trace/Engrave usam
a normal da malha tessellada quando o ponto está sobre/pouco acima da
superfície; Pencil/Sobra 3D não fazem reconstrução volumétrica completa;
tolerância/suavização têm tratamento próprio por família; editor de modelos de
furação edita papel/ciclo/Ø/peck/dwell com dados de corte padrão.

## Instalação no FreeCAD

O addon é um pacote no formato do Addon Manager (`package.xml`, licença
LGPL-2.1-or-later em `LICENSE`). Para instalar manualmente, coloque a pasta na
pasta `Mod` do usuário do FreeCAD. Para o FreeCAD snap:

```bash
mkdir -p ~/snap/freecad/common/Mod
ln -sfn /home/rafa/My_apps/Fcam2 ~/snap/freecad/common/Mod/Fcam2
```

Para outras instalações, use a pasta `Mod` correspondente (por exemplo
`~/.local/share/FreeCAD/Mod/Fcam2`). Depois **reinicie o FreeCAD** e escolha
**FCam** no seletor de workbenches.

## Como usar

1. Escolha a workbench **FCam**.
2. **Novo trabalho CAM** cria o grupo `Trabalho CAM`.
3. Selecione um corpo no modelo e clique em **Novo setup**: o painel abre com
   o modelo já escolhido e um estoque inicial; ajuste estoque, WCS, tipo de
   operação e dados do programa e clique em **Salvar setup**. Duplo clique no
   setup reabre o painel.
4. **Gerenciador de ferramentas** abre a biblioteca. Ferramentas padrão são
   somente leitura: use **Duplicar** para editar em “Minha biblioteca”.
   **Inserir no documento** copia a ferramenta selecionada para o trabalho CAM
   ativo.
5. **Nova operação** abre o painel. Escolha a estratégia (pela faixa, menu ou
   botão), configure Ferramenta, Geometria, Alturas, Passes e Ligações e clique
   em **Criar operação**. A prévia atualiza ao vivo; a operação passa para
   **Gerada** com a trajetória no viewport. Duplo clique reabre; o botão direito
   oferece editar, duplicar, regenerar, excluir e mover para setup.
6. Com a operação selecionada, use **Simular**, **Verificar posição** e
   **G-code (Fanuc)** na faixa ou no painel.

Arquivos do usuário:

- Biblioteca: `UserAppData/Fcam/libraries/user.fctools`
  (no snap: `~/snap/freecad/common/Fcam/libraries/user.fctools`).
- Modelos de furação: `UserAppData/Fcam/drill_templates.json`.
- Arquivos corrompidos do usuário são copiados para `.corrompido-<data>.bak` e
  a workbench continua com a biblioteca padrão.

## Testes

Os testes rodam dentro do FreeCAD (`freecad.cmd` para núcleo e
`freecad` offscreen para GUI):

```bash
scripts/test.sh       # núcleo, geometria, pós, simulação, assets, packaging
scripts/test_ui.sh    # painéis e diálogos em Qt offscreen
scripts/test_gui.sh   # workbench carregada no FreeCAD com GUI offscreen
```

Capturas reais da faixa podem ser regeneradas com
`FCAM_RIBBON_SHOTS=docs/capturas scripts/test_gui.sh`.

## Estrutura

```text
InitGui.py                  registro da workbench no FreeCAD
package.xml                 metadados do addon (Addon Manager)
LICENSE                     GNU LGPL 2.1 (LGPL-2.1-or-later)
fcam/
  models.py, library.py     ferramentas, materiais, validação, bibliotecas
  document.py               objetos CAM persistentes, ViewProviders, mover setup
  operations.py             registro dos tipos de operação
  operation_params.py       parâmetros, alturas, validação e resumo
  operation_editor.py       painel de operação (abas, seleção, prévia ao vivo)
  toolpath.py               2D, furação, adaptativo, pré-furação, extras, pós
  strategies_extra.py       Trace/Engrave por normal, adaptive, circular, rosca
  mill3d/                   3D (base/drop-cutter, toolpath, OCL opcional)
  lathe/                    torno (geo, toolpath, post)
  wire/                     fio/erosão (geo, toolpath, post, sync/cantos)
  sim/                      simulação 3D, material, colisão, comparação
  drill_templates.py        persistência de modelos de furação
  drill_template_editor.py  editor de modelos com vários passos
  ribbon.py                 faixa rolável, menus, ícones e guard do Tasks
  tool_manager.py, tool_editor.py, setup_editor.py, preview.py
  commands.py, icons.py, paths.py, theme.py, version.py
resources/
  icons/*.svg, tools/starter_library.json
scripts/
  generate_icons.py, test.sh, test_ui.sh, test_gui.sh
tests/
docs/
  PENDENCIAS_V2.md, RELATORIO.md, capturas/, mockups/, referências
```

## Referências e licença

Os PDFs em `pdf/` (Fusion 360 CAM, apostilas de fresamento 2D/3D e setup de
torneamento) são usados apenas como referência de fluxo, abas, parâmetros,
alturas, ligações e biblioteca de ferramentas. Nenhum texto, ícone ou arquivo
da Autodesk é copiado para a workbench. O projeto é distribuído sob
**LGPL-2.1-or-later** (veja `LICENSE`).
