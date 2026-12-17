# ABAS_E_PENDENCIAS.md: abas, simulador 3D, verificação de posição, pendências e erosão a fio

Base: commit fb845a8. Para o opencode.
Uma etapa por vez, com testes e um commit. Manter o visual atual.
Ordem: Parte 1 (abas), Parte 2 (V1 a V4), Parte 3 (pendências), Parte 4 (fio, W1 a W4).

---

# Referência visual
Maquetes em `docs/mockups/`. Servem para layout e comportamento, não para copiar medidas,
valores ou desenho da peça. Manter o tema atual do FreeCAD.
- `1_aba_fresamento.png`, `2_aba_torneamento.png`, `3_aba_fio.png`
- `4_verificar_posicao.png` (V1), `5_simulacao_3d.png` (V2)

---

# Parte 1: abas como no Fusion (fazer primeiro)

Hoje há uma única barra "Fcam CAM" com 6 botões, e o tipo de usinagem é escolhido
numa lista dentro do painel de operação.

## Layout
Barra própria (`fcam/ribbon.py`): um `QToolBar` com um `QTabWidget`.
Três abas: **Fresamento**, **Torneamento** e **Fio (erosão)**. Cada aba tem grupos separados, com o nome do grupo embaixo.
Cada grupo mostra até 3 botões grandes (ícone e texto) e um menu "▾" com todos os itens.

### Aba Fresamento
| Grupo | Itens (`kind`) |
|---|---|
| Configurar | Novo trabalho, Novo setup, Ferramentas |
| 2D | `mill_adaptive`, `mill_pocket_2d`, `mill_face`, `mill_contour_2d`, `mill_slot`, `mill_trace`, `mill_chamfer_2d`, `mill_engrave` |
| 3D | `mill_3d_roughing`, `mill_3d_parallel`, `mill_3d_waterline`, `mill_3d_horizontal`, `mill_3d_scallop`, `mill_3d_pencil`, `mill_3d_rest` |
| Furação | `mill_drill`, `mill_bore`, `mill_circle`, `mill_thread` |
| Ações | Simular, G-code |

### Aba Torneamento (criar já, com todas as operações)
| Grupo | Botão | `kind` | Campos principais do painel |
|---|---|---|---|
| Configurar | Novo trabalho, Novo setup de torno, Ferramentas de torno | | bruto (diâmetro, comprimento, face), placa, zero na face |
| Torneamento | Facear | `lathe_face` | diâmetro inicial e final, profundidade por passe, sobremetal em Z |
| Torneamento | Perfil externo | `lathe_profile` | desbaste e acabamento, sobremetal X e Z, profundidade, raio de ponta |
| Torneamento | Mandrilar | `lathe_bore` | furo inicial, diâmetro mínimo da barra, balanço, sobremetal |
| Torneamento | Canal | `lathe_groove` | largura, sobreposição, quebra-cavaco, tempo no fundo |
| Torneamento | Corte | `lathe_partoff` | posição Z, passar do centro, redução de avanço |
| Torneamento | Rosca | `lathe_thread` | externa ou interna, passo, comprimento, entradas, passadas |
| Furação | Furar no centro | `lathe_drill` | profundidade, ciclo, quebra-cavaco, tempo no fundo |
| Ações | Verificar posição, Simular, G-code | | |

As sete operações de torno já têm geração de percurso no código. Falta a aba própria.
Painel do torno: velocidade constante (m/min) ou RPM, RPM máximo, avanço em mm/rot.

### Aba Fio (erosão a fio)
| Grupo | Botão | `kind` | Situação |
|---|---|---|---|
| Configurar | Novo trabalho, Novo setup de fio, Fio e tecnologia | | criar |
| 2 eixos | Contorno | `wire_contour` | só existe o nome, sem percurso |
| 2 eixos | Sem retalho (cavidade) | `wire_nocore` | criar |
| Cônico e 4 eixos | Contorno cônico | `wire_taper` | criar |
| Cônico e 4 eixos | 4 eixos (perfis superior e inferior) | `wire_4axis` | criar |
| Ações | Verificar posição, Simular, G-code | | criar para fio |

Enquanto uma operação não gerar percurso, o botão aparece desativado com a dica "em desenvolvimento".

## Comportamento
1. Um comando por estratégia (`Fcam_Op_<kind>`), usado nos botões e no menu.
2. Clicar no botão abre o painel já na estratégia escolhida. A lista "Tipo" mostra só a mesma família.
3. Setup compatível:
   - Torno usa setup `Turning` ou `MillTurn`; fresamento usa `Milling` ou `MillTurn`; fio usa um tipo novo, `Wire`.
   - Se o setup ativo não servir, trocar para um compatível.
   - Se não houver, abrir o painel de setup já com o tipo certo. Se cancelar, não criar operação.
4. Ferramentas: no painel, mostrar só as compatíveis com a família.
5. A barra aparece ao ativar a bancada e some ao sair dela.
6. Menu: Fcam CAM > Fresamento > 2D, 3D, Furação; Fcam CAM > Torneamento; Fcam CAM > Fio.
7. Ícone próprio para cada estratégia (hoje várias repetem o mesmo).

## Pontos no código
- `fcam/commands.py`: `TOOLBAR`, `NewOperationCommand`, `register_commands`.
- `InitGui.py`: `Initialize`, `Activated`, `Deactivated`.
- `OperationDialog`: receber `kind` inicial e filtrar `kind_combo` e `setup_combo`.
- `SetupDialog`: receber o tipo de operação inicial.
- `add_operation` sem setup cria um de fresamento: não pode acontecer numa operação de torno.
- `tests/gui_smoke.py` espera 6 ações na barra "Fcam CAM": atualizar.

## Aceite
Captura de tela das três abas; cada botão abre a estratégia certa; operação de torno
nunca fica em setup de fresamento; trocar de bancada esconde a barra.

---

# Parte 2: simulador 3D e verificação de posição

Hoje `fcam/simulation.py` abre uma janela com desenho 2D só em XY (`PathCanvas`).
Substituir pela simulação na vista 3D do FreeCAD, com um painel de controle.

## Base comum (`fcam/sim/`)
- Desenhar com nós temporários (Coin3D/pivy) na vista. Não criar objetos no documento nem
  marcar o arquivo como modificado. Remover tudo ao fechar.
- Ferramenta 3D por revolução do perfil: corte (reta, esférica, toroidal, broca, chanfro),
  pescoço, haste e suporte (`holder`: diâmetro, comprimento, `gauge_length`).
- Torno: inserto e suporte. Pedir as dimensões do suporte se a biblioteca não tiver.
- Interpolar arcos e hélices; a ferramenta anda sobre a curva, não só entre pontos finais.

## V1: verificar posição no percurso (comportamento do NX)
Sem animação: o usuário clica no percurso e a ferramenta vai para aquele ponto.
- Botão "Verificar posição" no grupo Ações das duas abas.
- Clique a até 8 px do percurso: projetar os segmentos na tela, achar o mais próximo e
  posicionar no ponto clicado do segmento (não só no vértice).
- Setas esquerda/direita: ponto anterior e próximo. Esc: sair.
- Girar e aproximar a vista continua funcionando.
- Ferramenta semitransparente, para enxergar o contato com a peça.

### Barra de informação (embaixo da vista, sempre visível neste modo)
`Operação | Ferramenta | Ponto 124/980 | Corte | X 25,000  Y -10,500  Z -3,000 | F 600 | S 6000`
- Coordenadas no zero do setup (WCS). No torno, mostrar Z e X em diâmetro.
- Clique na peça (fora do percurso): mostrar X Y Z do ponto clicado e o nome da face ou aresta.
- Botão para copiar as coordenadas.

### Colisão na posição
- Testar o sólido da ferramenta contra a peça (OpenCascade: `common` e `distToShape`).
- Corte: invasão com volume acima da tolerância. Haste e suporte: qualquer toque.
- Parte que colide fica vermelha; a barra diz qual (corte, haste ou suporte) e, sem colisão,
  a menor distância da haste e do suporte até a peça.

## V2: simulação 3D com painel como no Fusion
| Grupo | Opções |
|---|---|
| Mostrar | Ferramenta, Haste, Suporte, Peça, Bruto |
| Bruto | Sólido, Transparente, Oculto |
| Trajetória | Toda, Até a posição atual, Oculta; mostrar ou esconder rápidos |
| Controles | Início, voltar um, Play/Pausa, avançar um, Fim, barra de posição, velocidade |
| Alcance | Operação selecionada ou todas do setup, em ordem |

A barra de informação do V1 aparece aqui também.

## V3: remoção de material
- Fresa 3 eixos: mapa de alturas do bruto (grade em Z, resolução ajustável), com numpy.
  Não representa rebaixos; avisar.
- Torno: perfil de raio externo e interno ao longo de Z, girado para formar o sólido.
- Guardar estados intermediários para voltar sem recalcular tudo.
- Cor por operação no material usinado.

## V4: colisões no percurso inteiro
- Haste ou suporte contra peça e bruto restante; rápido atravessando o bruto.
- Lista de ocorrências embaixo; clicar leva a ferramenta ao ponto.
- Depois: comparação com a peça (verde ok, azul sobra, vermelho invasão).

## Testes e aceite
- Ponto clicado no meio de uma reta e de um arco: coordenadas corretas.
- Fresa D6 encostada numa parede: sem colisão. Invadindo 0,5 mm: colisão no corte.
- Parede mais alta que o comprimento de corte: colisão na haste ou suporte.
- Fechar o simulador não deixa objetos nem altera o documento.
- Capturas de tela do V1 e do V2.

---

# Parte 3: o que ficou parcial (em ordem de prioridade)

## P1: painel e seleção ao vivo
- [ ] O painel fica aberto durante a seleção no modelo.
- [ ] Lista e prévia atualizam a cada clique.
- [ ] Ligações: mostrar só os campos que afetam a trajetória (ex.: rampa em Circular e Adaptive).

## P2: trecho do perfil do torno
- [ ] Escolher início e fim do trecho no modelo, com extensão em cada ponta.
- [ ] Detectar de verdade peça que não é de revolução (hoje o aviso é genérico, por faces planas).
- [ ] Rebaixos: retirar do percurso, além de avisar.
- [ ] Revisar desbaste e saída a 45 graus, hoje simplificados.
- [ ] Simulação do torno: coberta pela Parte 2.

## P3: modelos de furação
- [ ] Modelo cria a sequência spot + furo + rosca como operações reais, salvável e reutilizável.
      Hoje o `drill_template` só troca ciclo e temporização de uma operação.

## P4: OpenCamLib
- [ ] Usar de fato no drop-cutter e no waterline quando instalado (hoje `HAS_OCL` só é definido).
- [ ] Avisar na tela quando faltar e que o cálculo próprio está em uso.
- [ ] Comparar os dois: rampa z = x/2, fresa esférica D6 dá ponta em z = 0,354 em x = 0; reta D6, z = 1,5.

## P5: Adaptive 2D real
- [ ] Usar `area.Adaptive2d` do FreeCAD (ver como `Path/Op/Adaptive.py` chama).
- [ ] Usar também no desbaste 3D (D4); tratar várias regiões e ilhas; melhorar a velocidade.

## P6: demais itens
- [ ] Pré-furação na posição de entrada escolhida.
- [ ] Tolerância e suavização em todas as estratégias, não só contorno e cavidade.
- [ ] Rest machining 2D dos cantos que sobraram (hoje é um passe radial extra).
- [ ] Thread e Bore com arcos G2/G3 (hoje hélice em G1).
- [ ] Trace e Engrave com compensação e offset 3D.
- [ ] Scallop de crista constante real (hoje é paralelo com passo calculado).
- [ ] Pencil e sobra 3D completos.

---

# Parte 4: erosão a fio (geração de percurso)

## W1: base e contorno em 2 eixos
- Setup `Wire`: espessura da peça, zero, plano do guia superior e inferior.
- Fio e tecnologia: diâmetro, material, folga de faísca (gap) e tabela por passada
  (offset, número D ou H, condição de corte da máquina, avanço).
- Geometria: contorno fechado ou aberto; lado interno ou externo; furo de passagem (início).
- Entrada e saída: reta ou arco a partir do furo de passagem.
- Offset = raio do fio + gap + sobremetal da passada. No controle (G41/G42 com D) ou calculado no CAM,
  nunca os dois.
- Passadas de acabamento (skim), com opção de alternar o sentido.
- Ponte de retenção: comprimento, parada programada e corte final separado.
- Cantos: raio mínimo interno = offset; avisar quando o desenho pedir menos.

## W2: cônico
- Ângulo constante, para dentro ou para fora, referência no plano superior ou inferior.
- Tratamento de cantos: aresta viva ou cônica.

## W3: 4 eixos
- Perfil inferior em XY e superior em UV, com pontos de sincronismo escolhidos no modelo.
- Conferir o ângulo máximo da máquina.

## W4: sem retalho
- Offsets concêntricos até consumir o miolo, sem peça solta.

## Pós de fio (arquivo próprio, Fanuc como primeiro alvo)
- Usar: G92 (posição inicial), G01/G02/G03, G41/G42/G40 com D, G51/G52/G50 (cônico),
  M50 (cortar fio), M60 (passar fio), M00/M01 (parada).
- Códigos de condição de corte e de enfiamento mudam por fabricante e modelo:
  conferir no manual da sua máquina antes de rodar.

## Verificação
- Simulação: fio desenhado entre os guias, com o mesmo clique no percurso da Parte 2.
- Testes: quadrado 20x20 interno (offset e cantos), três passadas com D diferentes,
  cone de 2 graus (diferença entre os planos = espessura x tan 2), ponte de retenção.

Os campos de fio vêm de prática geral de CAM de erosão, não dos PDFs do Fusion.

---

# Situação verificada em fb845a8
- 92 testes automáticos passam dentro do FreeCAD 26.3 (conda-forge).
- Os testes de interface (`gui_smoke.py`, `ui_smoke.py`) não foram concluídos.
- A lista de parciais veio do relatório de implementação. Conferi no código só o OpenCamLib,
  o Adaptive e o modelo de furação; os demais itens devem ser confirmados antes de mexer.
- Nada foi testado em máquina.
