# PENDENCIAS_V2.md: o que falta depois do commit ac36eca

Para o opencode. Uma etapa por vez, com testes, um commit e push.
Atualizar `docs/RELATORIO.md`. Nunca marcar como pronto o que ficou simplificado ou sem teste.
Manter o visual atual.

## E0: testes de interface
- `tests/gui_smoke.py` falhou na linha 381 (`verify_session._widget` / `_event_installed`)
  num ambiente offscreen sem GL. Descobrir a causa: se for o ambiente, tratar no teste;
  se for o código, corrigir.
- `tests/ui_smoke.py` não terminou em 400 s no mesmo ambiente. Achar o trecho lento ou travado.
- Pronto quando: os três scripts terminam e passam, com tempo registrado.

## E1: confiança na colisão (segurança)
- Colisão no percurso: subdividir a amostragem pelo diâmetro da ferramenta e pela menor
  espessura, para colisões finas não passarem entre amostras.
- Torno: checagem contra o bruto restante, não só contra a peça.
- Botão **Cancelar** em geração e verificação longas.
- Pronto quando: teste com aleta de 0,3 mm no meio de um movimento longo acusa colisão.

## E2: editar geometrias item a item
- Cut Area, Wall, Check/Avoid e Trim: remover e substituir cada seleção na lista.
- Estender esses grupos a Cavidade, Adaptive e Contorno (Fio: só o que fizer sentido).
- Fora da área: tratar ilhas aninhadas.
- Pronto quando: remover um item muda o percurso; salvar e reabrir mantém as seleções.

## E3: prévia ao vivo
- Atualizar a prévia enquanto uma operação nova é editada, antes de salvar.
- Aplicar um atraso curto entre mudanças; cancelar o cálculo anterior.
- Pronto quando: mudar o passo lateral atualiza a vista; Cancelar não deixa nada no documento.

## E4: mover operação para outro setup
- Botão direito na árvore > Mover para setup. Só setups compatíveis.
- Recalcular o percurso no WCS novo; avisar se não for possível.

## E5: comparação com a peça (V4)
- Verde ok, azul sobra, vermelho invasão, com tolerância ajustável.
- Começar pelo fresamento 3 eixos e pelo torno.

## E6: fio
- Botão para clicar o ponto de sincronismo dos 4 eixos no modelo.
- Canto cônico com geometria de compensação.
- Canto menor que o offset: mostrar no viewport onde é, além do aviso.
- Sem retalho: ao atingir o limite de passes, marcar o resultado como incompleto e
  pedir confirmação antes de gerar o G-code.

## E7: estratégias ainda simplificadas
- Rest 2D por diferença de áreas (ferramenta anterior menos atual).
- Pré-furação como operação de furação separada, com a sua própria ferramenta.
- Trace/Engrave com offset pela normal da superfície.
- Pencil e sobra 3D completos.
- Tolerância e suavização uniformes.
- Editor de modelos de furação com vários passos.

## E8: interface
- Faixa rolável ou com recolhimento em telas estreitas e DPI alto. Testar em 1366x768 a 125%.
- Aproximar os ícones das maquetes.
- Painel "Tasks": não reaparecer dentro da bancada.

## E9: preparar o addon
- `LICENSE` (o autor escolhe; LGPL-2.1-or-later é comum) e `package.xml`.
- README com capturas reais e limitações.

## Limitações a declarar na tela (não precisam ser resolvidas agora)
- Mapa de alturas 3 eixos não representa rebaixos.
- Rosca no torno usa perfil simplificado na simulação.
- OpenCamLib real não validado; há cálculo próprio com aviso. Testar na máquina do autor.
