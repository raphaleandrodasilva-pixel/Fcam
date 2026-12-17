# OPERACOES_ESTILO_FUSION.md: o que falta nas operações para o fluxo ficar como o do Fusion

Base: commit f562331. Para o opencode.
Uma etapa por vez, com testes, um commit e push. Atualizar `docs/RELATORIO.md`.
Manter o visual atual. Nunca marcar como pronto o que ficou simplificado ou sem teste.

## Como li isto
- **Código:** li `operation_editor.py` (visibilidade por estratégia), `operation_params.py`
  (parâmetros) e o pós. Não executei a interface.
- **Fusion:** os 5 PDFs trazem poucos parâmetros por operação. Muitos itens abaixo vêm do meu
  conhecimento geral do Fusion, **não dos PDFs**. Marquei cada um: **[PDF]** está nos manuais,
  **[geral]** não está. Conferir os [geral] no Fusion real ou na ajuda da Autodesk antes de fixar o nome.
- Os PDFs do NX não foram lidos.

## Estrutura do Fusion (as 5 abas)
Ferramenta, Geometria, Alturas, Passes, Ligações. Já existem. O que muda entre operações é
**quais campos aparecem em cada aba**. Abaixo, o que falta por aba e por operação.

---

# A. Faltas que valem para quase todas as operações

## A1. Aba Ligações (a maior diferença)
Hoje só há entrada/saída (lead) em contorno, chanfro e ranhura, rampa e "manter ferramenta baixa".
- **Ligações do Facear:** a aba é escondida no Facear (`tabs.setTabVisible(4, not is_face)`).
  No Fusion ela existe. Mostrar entrada/saída e retração. [geral]
- **Política de retração** (completa, mínima, mais curta) e **distância de segurança**. [geral]
  Hoje só há "manter ferramenta baixa" (distância e elevação). Falta o conceito de retração entre passes.
- **Avanços de ligação:** avanço de entrada/saída, de retração e de transição separados do de corte.
  `cutting` só tem avanço por dente, mergulho e rampa. [geral]
- Entrada e saída nas operações 3D (hoje só "manter ferramenta baixa"), e entrada em Adaptive. [geral]

## A2. Aba Passes
- **Profundidade de acabamento separada** (passada fina em Z com número de passes). Hoje só há
  `max_stepdown` e `finish_passes` radiais. [geral]
- **Detecção de áreas planas** em cavidade e Adaptive. [PDF: aparece em MFG226547]
- **Usinagem de sobra (Rest)** como opção em cavidade, Adaptive e 3D. [PDF: MFG321, 4 menções]
  Hoje só contorno 2D tem; no 3D é uma operação à parte (`mill_3d_rest`), e o Fusion trata como opção.
- **Raio mínimo de corte** e **carga ótima** no Adaptive. [PDF: aparecem em MFG321]
  Hoje só `adaptive_load`.
- **Cantos arredondados** na cavidade. [geral]
- **Tolerância e suavização** estão em todas, mas conferir se afetam a trajetória em cada uma.

## A3. Aba Ferramenta
- **Velocidade de corte (m/min)** como alternativa ao RPM. Hoje `cutting` guarda RPM. [geral]
- Presets de corte por ferramenta e material (biblioteca). [geral]
- Refrigeração por operação já existe.

## A4. Árvore e fluxo do projeto
Nenhum destes existe no código (busquei):
- **Tempo estimado** por operação e do setup. [PDF: MFG226547 e Autodesk_Fusion_360_ citam]
- **Folha de setup** (setup sheet) com ferramentas, tempos e vistas. [geral]
- **Suprimir/desativar operação** sem apagar. [geral]
- **Estado da operação** (válida, desatualizada, com erro) com ícone na árvore e recálculo ao
  mudar a geometria. [PDF: MFG226547 trata de regeneração]
- **Padrão** de operações (repetir em matriz) e **pastas** para agrupar. [PDF: MFG321, 4 menções de Pattern]
- **Duplicar operação** e **criar a partir de modelo** (template). Parte existe em furação.
- **Diálogo de pós-processamento** com número do programa, comentário, deslocamento de trabalho
  (G54...), unidade e posição segura. Hoje o pós tem "O1001" e "G54" fixos no código.

---

# B. Por operação

## B1. Facear
- Mostrar a aba Ligações. Entrada e saída. Passada de acabamento e profundidade fina.
- Respeitar o modo de seleção por item (ver `CORRECAO_SELECOES_FRONTEIRAS.md`).

## B2. Contorno 2D
- Já tem: lado, compensação, abas, cônico, extensão de cadeia aberta, rest, entrada/saída.
- Falta: tipo de compensação **inversa de desgaste** e **desligada com raio no CAM** como opções
  separadas [geral]; avanço próprio de entrada/saída (A1); aviso quando o laço de entrada
  invade a peça (conferir).

## B3. Cavidade (Pocket) e Adaptive
- Já tem: padrões offset/espiral/morph, ilhas, rampa, rest só radial.
- Falta: Rest (A2), áreas planas, cantos arredondados, entrada em Adaptive, raio mínimo de corte.
- **Ordem por profundidade ou por região** existe só na cavidade; no Adaptive não.
- Sem pré-furação como operação separada (já listada em `PENDENCIAS_V2.md`, E7).

## B4. Furação
- Já tem: ciclos, modelos, ordem de furos, tempo de espera, alargar, escarear.
- Falta: **plano de retorno** (G98 ou G99): o pós de fresa não emite, só o de torno. [geral]
- Falta: ordem otimizada pelo menor caminho (conferir o `drill_order`). [geral]
- Falta: profundidade de rompimento (além de "ponta atravessa"). [geral]

## B5. Ranhura, chanfro, círculo, rosca, bore, trace, engrave
- Conferir um por um que **todo campo da tela altera o percurso** (regra do `FLUXO_2D.md`).
- Rosca e bore: arcos G2/G3 já saíram; confirmar no pós e no G-code de verdade.

## B6. Estratégias 3D que o Fusion tem e aqui não
Existem: paralelo, waterline (contorno), desbaste, horizontal, scallop, pencil, rest.
Faltam [geral, mas os nomes aparecem nos PDFs]:
| Estratégia | Para que serve |
|---|---|
| Rampa (Ramp) | acabamento de paredes inclinadas em passes contínuos |
| Espiral (Spiral) | acabamento de peças redondas |
| Radial | acabamento de peças redondas com centro |
| Aço e raso (Steep and Shallow) | combina contorno nas paredes e paralelo no plano |
| Projeção (Project) | projeta curvas sobre a superfície |
| Cavidade 3D (Pocket Clearing) | desbaste por níveis de cavidades |
| Adaptive 3D | o `mill_3d_roughing` é um desbaste por níveis; conferir se é carga constante |
Começar por **Aço e raso**, **Espiral** e **Radial**.

## B7. Torno
- Já tem: facear, perfil, mandrilar, canal, corte, rosca, furar.
- Falta: seleção de trecho no modelo e rebaixos (já em `PENDENCIAS_V2.md`);
  avanço e velocidade constante por operação; **ciclo de acabamento** separado;
  entrada e saída configuráveis no perfil (como as ligações do fresamento). [geral]

## B8. Fio
- Falta o que já está em `PENDENCIAS_V2.md` (E6).

---

# C. Ordem sugerida
1. A4: estado da operação, suprimir, diálogo de pós (muda o dia a dia de quem usa).
2. A1: aba Ligações do Facear, política de retração e avanços de ligação.
3. B4: plano de retorno G98/G99 no pós de fresa.
4. A2: Rest como opção; profundidade de acabamento; áreas planas; raio mínimo no Adaptive.
5. A4: tempo estimado e folha de setup.
6. B6: Aço e raso, Espiral, Radial.
7. A3: velocidade de corte e presets.
8. Padrões e pastas.

## Aceite
- Cada campo novo muda o percurso ou o G-code, com teste automático que prove isso.
- Cada operação mostra só os campos que a afetam.
- Capturas reais das abas Ligações e Passes por operação.
