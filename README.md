# Fcam2 — workbench CAM para FreeCAD

Bancada CAM própria para FreeCAD, com fluxo por operação no estilo dos CAMs modernos:
setup, operação, ferramenta, geometria, alturas, passes e ligações (lead-in, lead-out,
rampa) definidos no mesmo lugar, com prévia imediata.

Estado atual: as etapas 0 a 5 do `docs/FLUXO_2D.md` estão implementadas —
correções do Contorno 2D, Facear, Contorno 2D completo, Cavidade 2D, Furação e
Simulação + pós-processador Fanuc — com testes de núcleo, UI e GUI.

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
  - **Geometria:** seleção no viewport 3D do FreeCAD habilitada para todas as estratégias (o painel permanece aberto durante a seleção e cada clique atualiza a lista); clicar em uma aresta horizontal completa o laço planar da face, permitindo várias cadeias por operação e contornos abertos/fechados. Seta clicável mostra lado e sentido e inverte o sentido ao clicar. Na **Furação**, clicar em uma face cilíndrica detecta o furo com topo e fundo pela geometria; a opção **Selecionar todos os furos do mesmo diâmetro** inclui os demais furos iguais do modelo, além do filtro **Ø mín–Ø máx**;
  - **Alturas:** clearance, retração, entrada, topo e fundo por **referência + deslocamento**, com as mesmas referências em todas as linhas (inclusive **Face selecionada…**), valores padrão herdados do Setup e sobrescrita local por operação com botão de retorno ao padrão;
  - **Passes:** profundidades múltiplas, profundidade máxima, passo lateral, sobremetal radial/axial, passes de acabamento; para **Facear** direção e modo do passe (X/Y, vai-e-volta ou mão única); para **Furação** ciclos Furar (G81), Quebra-cavaco (G73), Pica-pau (G83) e Roscar (G84), profundidade do pica-pau, retração do quebra-cavaco e **ponta da broca atravessa o fundo**; campos sem efeito na estratégia ficam ocultos;
  - **Ligações:** aproximação (lead-in), afastamento (lead-out), sobreposição, rampa de entrada e **pontos de entrada e saída**, com modo automático, coordenada absoluta X/Y/Z (WCS) ou **Escolher no modelo…**; opção **Saída igual à entrada (mesmo tipo de aproximação)**; a aba mostra só os grupos usados pela estratégia;
  - resumo lateral e avisos/erros ao vivo; Cancelar não deixa objeto no documento.
- **Núcleo 2,5D completo (etapas 0–4):**
  - **Facear:** geometria automática do topo do bruto ao topo do modelo, direção/modo de passe, passo lateral, sobremetal axial, profundidades múltiplas e entrada/saída por fora do bruto;
  - **Contorno 2D:** correções da etapa 0 (nenhum rápido abaixo da retração, descida em avanço até a rampa, altura `feed`, rampa acompanhando o percurso em todos os passes, sentido concordante/discordante conforme M3), cadeias múltiplas, contornos abertos/fechados, cada cadeia no seu nível Z, passes por profundidade, sobremetal radial/axial, passes de acabamento e compensação G41/G42 no pós;
  - **Chanfro 2D e Canal:** mesma base do contorno, com offset da ponta no chanfro;
  - **Cavidade 2D:** face do fundo ou contorno, ilhas respeitadas, laços concêntricos com passo lateral, sobremetal radial/axial, entrada em rampa, erro claro quando a ferramenta não cabe;
  - **Furação:** furos por face cilíndrica/faces com laços/arestas circulares, profundidade pela geometria, ponta além do fundo, mesmo diâmetro e ciclos de furar/quebra-cavaco/pica-pau/roscar.
  A operação passa para **Gerada**; erros deixam em **Erro** com a mensagem visível; alterar parâmetros/geometria marca **Desatualizada**. A trajetória neutra fica em `ToolpathJson` e é desenhada no viewport 3D.
- **Simulação e pós Fanuc:** botão **Simular** (ou comando na barra) abre a simulação com play/pausa, passo, velocidade, barra de progresso, prévia 2D e estatísticas (corte, rápido, tempo, verificação de rápido abaixo da retração). **G-code Fanuc** só é gerado para operação **Gerada** (recusa Erro, Desatualizada ou Rascunho), com cabeçalho `%`/`Oxxxx`, `G21`, `G54–G59`, troca de ferramenta, `M03`, refrigeração, `G81/G73/G83/G84`, compensação `G41/G42` e `M30`.
- **Ações de operação:** menu de botão direito na árvore com **Editar operação**, **Duplicar operação (Ctrl+D)**, **Regenerar trajetória** e **Excluir operação**; duplicar copia parâmetros/geometria e já regenera, permitindo trocar só a geometria e regenerar.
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
   documento, use **Inserir ferramenta…** dentro do painel. Escolha a estratégia,
   configure Ferramenta, Geometria, Alturas, Passes e Ligações e clique em
   **Criar operação**: a trajetória é gerada e mostrada no viewport. Duplo clique na
   operação reabre o painel; o botão direito oferece editar, duplicar (Ctrl+D),
   regenerar e excluir. Com a operação selecionada, use **Simular trajetória** e
   **Gerar G-code (Fanuc)** na barra de ferramentas (ou os botões no painel).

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

## Depois das etapas 0–5

Itens previstos no fim do `docs/FLUXO_2D.md` para as próximas fases: 2D Adaptive,
mandrilamento (bore), modelos de operações (templates), remoção de estoque completa
na simulação e estratégias de torno/fio.

## Referências

Os PDFs em `pdf/` (Fusion 360 CAM, apostilas de fresamento 2D/3D e setup de torneamento)
são usados como referência de fluxo, abas, parâmetros, alturas, ligações e biblioteca de
ferramentas. Nenhum texto, ícone ou arquivo da Autodesk é copiado para a workbench.
