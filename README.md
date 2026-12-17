# Fcam2 — workbench CAM para FreeCAD

Bancada CAM própria para FreeCAD, com fluxo por operação no estilo dos CAMs modernos:
setup, operação, ferramenta, geometria, alturas, passes e ligações (lead-in, lead-out,
rampa) definidos no mesmo lugar, com prévia imediata.

Estado atual: base da workbench, documento CAM, gerenciador de ferramentas e os
**editores de Setup e de Operação** com as abas e o comportamento do Fusion descritos
nos manuais de referência em `pdf/`. A geração de trajetória (núcleo 2,5D), a seleção
de geometria no viewport, a simulação e o pós-processador entram nas próximas etapas.

## O que já funciona

- Workbench **Fcam CAM** registrada no FreeCAD, com barra de ferramentas e menu próprios.
- Árvore CAM salva no `.FCStd`:
  - `FcamJob` — trabalho CAM (grupo com setups, ferramentas e operações);
  - `FcamSetup` — máquina, tipo de operação, modelo, WCS, estoque, fixação, dados do programa e, para torno, Safe Z e plano do chuck; contém a pasta `Ferramentas`;
  - `FcamTool` — ferramenta embutida no documento com definição completa em JSON, guardada na pasta `Ferramentas` do setup;
  - `FcamOperation` — operação com tipo, setup, ferramenta, parâmetros e estado.
- Tema claro nos diálogos, no estilo da interface clara do Fusion, com popups de combo próprios que funcionam em qualquer tema do FreeCAD.
- **Editor de Setup** (abre em “Novo setup” e no duplo clique), com abas:
  - **Setup:** nome, modelo (só corpos/peças com sólido; `Body` e peças soltas), tipo de operação (fresamento, torneamento, mill-turn), máquina, fixação, WCS (G54–G59, pontos de origem clicáveis no estoque — topo-centro, cantos, meios e fundo — e origem X/Y/Z) e planos do torno;
  - **Estoque:** caixa fixa, caixa relativa ao modelo (folgas lateral/superior/inferior) ou cilindro, com arredondamento para cima;
  - **Prévia 3D interativa:** mostra a peça real (malha triangulada do modelo) dentro do estoque; arrastar gira, a roda dá zoom, duplo clique centraliza, e os pontos brancos do estoque são clicáveis para escolher o ponto zero;
  - **Pós-processamento:** número e comentário do programa.
- **Painel de Operação** (abre em “Nova operação” e no duplo clique), com as abas do Fusion:
  - **Ferramenta:** ferramenta do documento, preset de corte, rotação, avanço por dente, avanços de mergulho e rampa, refrigeração, avanço calculado e botão para inserir ferramenta pelo gerenciador;
  - **Geometria:** seleção no viewport 3D do FreeCAD habilitada para todas as estratégias de fresamento (botão **Selecionar no modelo** → faces, sketches fechados ou arestas → **Concluir seleção**), com lista de referências e detecção de vínculo perdido. Na **Furação**, a face selecionada detecta automaticamente os furos circulares (laços internos) e há filtro por faixa de diâmetro **Ø mín–Ø máx** para escolher todos os furos na faixa; também aceita arestas circulares avulsas;
  - **Alturas:** clearance, retração, entrada, topo e fundo por **referência + deslocamento**, com as mesmas referências em todas as linhas (inclusive **Face selecionada…**), valores padrão herdados do Setup e sobrescrita local por operação com botão de retorno ao padrão;
  - **Passes:** profundidades múltiplas, profundidade máxima, passo lateral, sobremetal radial/axial, passes de acabamento e número de passes calculado;
  - **Ligações:** entrada (lead-in), saída (lead-out), sobreposição, rampa (linear, zigue-zague ou helicoidal) e **pontos de entrada e saída** disponíveis em todas as operações, com modo automático, coordenada absoluta X/Y/Z (WCS) ou **Escolher no modelo…** para clicar no ponto do viewport (o ponto clicado é convertido para o WCS);
  - resumo lateral e avisos/erros ao vivo; Cancelar não deixa objeto no documento.
- **Contorno 2D e Furação funcionais:** ao salvar/criar a operação, o núcleo 2,5D resolve o contorno selecionado (ou os furos detectados na furação), aplica offset de ferramenta + sobremetal, calcula passes por profundidade, gera entrada (mergulho ou rampa), lead-in, corte, lead-out, pontos de entrada/saída e retração, grava os movimentos neutros em `ToolpathJson` e desenha a trajetória colorida no viewport 3D (rápido tracejado, corte azul, rampa laranja, lead verde). As demais estratégias já guardam a geometria selecionada e os pontos de entrada/saída, com geração de trajetória prevista para as próximas etapas. A operação passa para o estado **Gerada**; erros de geometria/offset deixam a operação em **Erro** com a mensagem no estado.
- **Gerenciador de ferramentas** completo para fresamento, furação e rosqueamento:
  - biblioteca padrão somente leitura com 15 ferramentas + biblioteca do usuário;
  - categorias, favoritas e busca por nome, número, tipo, código ou diâmetro;
  - criar, duplicar, editar, excluir, importar e exportar (`.fctools`/JSON);
  - abas Geral, Geometria, Suporte e Dados de corte por material;
  - prévia 2D da ferramenta e do suporte com cotas;
  - validação de geometria, números e nomes duplicados;
  - botão **Inserir no documento** para copiar a ferramenta para o trabalho CAM aberto.
- Ícones SVG próprios no estilo da faixa do Fusion: fundo transparente, bloco isométrico,
  trajetória azul e ferramenta laranja; o ícone da workbench mantém o quadro escuro.

## Instalação no FreeCAD

O addon precisa estar na pasta `Mod` do usuário do FreeCAD. Para o FreeCAD snap:

```bash
mkdir -p ~/snap/freecad/common/Mod
ln -sfn /home/rafa/My_apps/Fcam2 ~/snap/freecad/common/Mod/Fcam2
```

Para outras instalações, use a pasta `Mod` correspondente (por exemplo
`~/.local/share/FreeCAD/Mod/Fcam2`). Depois **reinicie o FreeCAD** e escolha
**Fcam CAM** no seletor de workbenches.

## Como usar

1. Escolha a workbench **Fcam CAM**.
2. **Novo trabalho CAM** cria o grupo `Trabalho CAM`.
3. Selecione um corpo no modelo e clique em **Novo setup**: o painel abre com o modelo
   já escolhido e um estoque inicial um pouco maior que o corpo. Ajuste estoque, WCS e
   dados do programa e clique em **Salvar setup**. Duplo clique no setup reabre o painel.
4. **Gerenciador de ferramentas** abre a biblioteca. As ferramentas da biblioteca
   padrão são somente leitura: use **Duplicar** para criar uma cópia editável em
   “Minha biblioteca”. **Inserir no documento** copia a ferramenta selecionada para o
   trabalho CAM do documento ativo.
5. **Nova operação** abre o painel de operação. Se ainda não houver ferramenta no
   documento, use **Inserir ferramenta…** dentro do painel. Configure Ferramenta,
   Geometria, Alturas, Passes e Ligações e clique em **Criar operação**. Duplo clique
   na operação reabre o mesmo painel. A trajetória ainda não é gerada nesta etapa.

Arquivos do usuário:

- Biblioteca: `UserAppData/Fcam/libraries/user.fctools`
  (no snap: `~/snap/freecad/common/Fcam/libraries/user.fctools`).
- Se o arquivo do usuário estiver corrompido, ele é copiado para
  `user.fctools.corrompido-<data>.bak` e a workbench continua com a biblioteca padrão.

## Testes

Os testes rodam dentro do console do FreeCAD (`freecad.cmd`):

```bash
scripts/test.sh       # modelos, biblioteca, documento, ícones e assets
scripts/test_ui.sh    # fluxo do gerenciador de ferramentas em Qt offscreen
scripts/test_gui.sh   # workbench carregada no FreeCAD com GUI offscreen (addon instalado)
```

## Estrutura

```text
InitGui.py                  registro da workbench no FreeCAD
fcam/
  models.py                 tipos de ferramenta, materiais, normalização e validação
  library.py                catálogo: biblioteca padrão + biblioteca do usuário
  document.py               objetos CAM persistentes e ViewProviders
  operations.py             registro dos tipos de operação
  tool_manager.py           janela do gerenciador de ferramentas
  preview.py                prévia 2D da ferramenta e do suporte
  commands.py               comandos e barra de ferramentas
  icons.py, paths.py        acesso a ícones e caminhos
resources/
  icons/*.svg               ícones próprios
  tools/starter_library.json
scripts/
  generate_icons.py         recria os ícones SVG
  test.sh, test_ui.sh, test_gui.sh
tests/
```

## Próxima etapa — Núcleo 2,5D e seleção no viewport

1. Seleção de geometria por papel no modelo (contorno, face, cadeia aberta, silhueta, furos),
   com destaque, lista de seleções e editor de contorno.
2. Núcleo de trajetória: movimentos neutros, passes, alturas resolvidas, ligações, lead-in/out e rampas.
3. Prévia da trajetória na vista 3D e verificação por avisos/erros.
4. Depois: cavidade, faceamento, furação, simulação com remoção de estoque, pós Fanuc, torno e fio.

## Referências

Os PDFs em `pdf/` (Fusion 360 CAM, apostilas de fresamento 2D/3D e setup de torneamento)
são usados como referência de fluxo, abas, parâmetros, alturas, ligações e biblioteca de
ferramentas. Nenhum texto, ícone ou arquivo da Autodesk é copiado para a workbench.
