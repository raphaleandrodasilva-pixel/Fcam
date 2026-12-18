# Relatório de confiabilidade — Marcos 1, 2 e 3

Base: `docs/PLANO_CONFIABILIDADE.md` e `docs/AUDITORIA_0.md`.  
Execução: Marcos 1 a 3 concluídos com as simplificações/bloqueios declarados abaixo. Não há validação em máquina real; nada aqui deve ser lido como “seguro para máquina”.

## Resumo

- **Marco 1 (unidades e coordenadas)**: unidades centralizadas em `fcam/units.py` (mm/graus internos; conversão de G20/G21 no pós), avanço coerente com RPM/velocidade de corte em pós/simulação/tempos/painel, G20/G21 completo em fresamento/torno/fio (rosca G76 em polegada bloqueada com erro claro), rosca do torno em dados neutros com X em raio convertido uma vez no pós, validação de modos G96/G97/G94/G99, frame WCS centralizado em `fcam/coords.py`, WCS por setup em programa composto, `WCSOrigin`/rotação de setup bloqueados claramente no torno e rotação de WCS inexistente bloqueada.
- **Marco 2 (ligações e retração)**: `fcam/links.py` classifica cada `rapid`/`retract`/`link` em `CLEAR`, `UNSAFE` ou `UNKNOWN`; `UNKNOWN` nunca vira `CLEAR`; política `minimal`/`shortest` só reduz retração se o trajeto candidato inteiro ficar `CLEAR`; sem prova mantém a retração completa configurada; o pós bloqueia `UNSAFE` e em modo estrito bloqueia `UNKNOWN`; política e contagem de estados ficam explícitas no resultado/status/simulação; avisos de fixação/castanhas/haste não modeladas são emitidos.
- **Marco 3 (pós-processadores)**: `fcam/post_validation.py` declara capacidades de cada pós (unidades, precisão decimal, formato de arco, planos, ciclos, G98/G99, limites de eixo, início/fim) e valida antes de emitir; bloqueia ferramenta inválida, movimento/tipo não suportado, ciclo inválido, limite de eixo (`AxisLimitsJson`) e arco degenerado/raio divergente/plano não suportado; fresamento emite arcos G17/G18/G19; interpolador corrigido para G18 com `K=0`; suíte ganhou casos de arco nos quadrantes/negativos/180°/360° e de plano.

## Marco 1 — unidades e coordenadas

### Evidências e solução

- **Unidades**: `fcam/units.py` centraliza `normalize_unit`, `unit_code`, `unit_factor`, `mm_to_unit`, `unit_to_mm` e `surface_speed_to_unit` (m/min → ft/min em G20). O pós de fresamento usa esse fator; torno e fio passaram a escalar coordenadas, avanços, raios, parâmetros de ciclo, segurança e comentários.
- **Velocidade de corte × RPM × avanço**: `operation_params.effective_rpm`/`effective_feed_rate` passaram a alimentar `post.py` (`fanuc_gcode` e `_operation_section`), `simulation.py`, `sim/path.py` (`move_info`) e `times.py`. O teste reproduzido antes (`S3183`/`F50` em vez de `F318.3`) agora dá `F318.3`.
- **Torno**: `lathe/toolpath.py` deixou de montar strings `G76`; os movimentos `thread_pass` carregam `x` em raio e campos neutros (`thread_height`, `thread_pitch`, `thread_finish_passes`, etc.). `lathe/post.py` monta as duas linhas `G76`, converte `2*x` para diâmetro e escala a unidade uma única vez; trajetórias antigas com `g76_line1/2` em `.FCStd` continuam aceitas por fallback. `G76` em polegada é bloqueado com erro claro porque o formato de `P/Q/R` varia entre controles.
- **Modos de avanço/velocidade**: fresamento continua `G94` com avanço mm/min; torno `G99` com `feed_per_rev` e `G96/G97`; `lathe/post.py` agora valida `speed_mode` (`css`/`rpm`) e bloqueia RPM fixo zerado em vez de cair silenciosamente em G96. G98/G99 de furação permanecem no fresamento.
- **Coordenadas/WCS**: `fcam/coords.py` concentra `context_for_setup`, `to_wcs_xy/z/xyz`, `from_wcs_xy/xyz`, `z_wcs`, `roundtrip_error` (tolerância `WCS_ROUNDTRIP_TOL = 1e-3 mm`) e `normalize_wcs_name` (G54–G59). `toolpath.stock_context_for_setup` delega para `coords.context_for_setup`; os geradores 2D/extras/3D/fio/torno passaram a usar os helpers em vez de repetir `x - origin_x` etc.
- **Setup/peça**: `Placement` do modelo continua suportado (testado com peça deslocada e rotacionada 90° em Z); `WCSOrigin` desloca o percurso de forma consistente; no torno `WCSOrigin` diferente de zero é bloqueado com erro claro; `WCSRotation`/`SetupRotation` não identidade é bloqueado em `validate_setup_frame`; `WCSName` do torno passa a ser emitido no pós (e aceita override `wcs=`); programa composto usa o WCS/unidade/segurança de cada Setup quando não há override explícito e bloqueia origens diferentes sob o mesmo G5x ou override que juntaria setups com origens distintas.

### Arquivos alterados

`fcam/units.py` (novo), `fcam/coords.py` (novo), `fcam/operation_params.py`, `fcam/post.py`, `fcam/simulation.py`, `fcam/sim/path.py`, `fcam/times.py`, `fcam/toolpath.py`, `fcam/strategies_extra.py`, `fcam/mill3d/base.py`, `fcam/mill3d/workspace.py`, `fcam/mill3d/strategies.py`, `fcam/wire/geo.py`, `fcam/wire/toolpath.py`, `fcam/wire/post.py`, `fcam/lathe/geo.py`, `fcam/lathe/toolpath.py`, `fcam/lathe/post.py`, `tests/test_m1_reliability.py` (novo) e o ajuste de fixture em teste existente abaixo.

### Simplificações / bloqueios do Marco 1

- Rosca G76 em polegadas está **bloqueada com erro claro**, não implementada, até definir a convenção de P/Q/R do controle.
- Torneamento v1 usa zero no centro/face do modelo; `WCSOrigin` não nulo é bloqueado em vez de gerar G-code duvidoso.
- `WCSName` do fio não é emitido (o fio usa `G92`; o zero X/Y do WCS continua sendo aplicado nas coordenadas locais).
- `Placement` de objeto é suportado via geometria global do `Shape`; “Setup rotacionado” não existe na interface do Fcam v1 e uma eventual propriedade de rotação não identidade é bloqueada.
- A precisão decimal segue fixa em 3 casas (declarada no Marco 3); não há campo de UI para alterá-la.

## Marco 2 — movimentos de ligação e retração

### Evidências e solução

- **Estados**: `fcam/links.py` define `CLEAR`, `UNSAFE`, `UNKNOWN` e `verify_links`. Os movimentos `rapid`, `retract` e `link` recebem `link_state`/`link_reason` no resultado (e em `ToolpathJson`); `link_counts` e relatório ficam no resultado. `UNKNOWN` nunca é promovido a `CLEAR`.
- **Método de verificação**: para fresamento usa o mapa de alturas do bruto restante (`HeightmapRemoval`), aplicando os cortes anteriores; checa disco da ferramenta (com superfície cônica/esférica/toroidal) e haste/suporte contra material restante; `rapid`/`retract` exigem trajeto livre, `link` em avanço é tratado como transição de corte (checa peça, não bloqueia material que ele próprio corta). Para torneamento externo usa o perfil radial restante (`LatheRemoval`). Amostras em `CLEAR`/`UNSAFE` são verificadas contra a grade/células; a casca tangente de 1/4 de célula é ignorada para não marcar tangência como colisão.
- **Política de retração**: `_apply_link_policy` (em `toolpath.py`) só aceita `minimal`/`shortest` se o candidato inteiro ficar `CLEAR`; se houver `UNSAFE` ou `UNKNOWN`, mantém a retração completa configurada e grava o motivo. `retract_policy`, `retract_policy_safe_distance`, `retract_policy_applied`, `retract_policy_reason` e `link_counts` ficam no resultado; `StatusMessage` passa a mostrar “Retração: … (CLEAR/UNSAFE/UNKNOWN)” e `simulation.simulate_operation` expõe os mesmos campos e falha com `ok=False` se houver ligação `UNSAFE`.
- **Pós**: `fanuc_gcode`/`fanuc_program` (e os pós de torno/fio) validam as ligações antes de emitir; `UNSAFE` é sempre bloqueado; `UNKNOWN` é avisado por padrão (retração conservadora permanece) e bloqueado quando `strict_links=True`. `validate_for_post` recomputa os estados se a assinatura de contexto (ferramenta/fixación/geometria/parâmetros) mudou desde a geração.
- **Avisos**: avisos explícitos de que a verificação não modela fixação, castanhas/mordaças, mesa nem geometria real de haste/suporte; fixação declarada no Setup (`Setup.Fixture`) torna as ligações `UNKNOWN` (não modelada), nunca `CLEAR`.
- **Testes**: `tests/test_m2_links.py` cobre duas regiões/corredor livre (`CLEAR`), parede/bruto não cortado entre regiões (`UNSAFE`), ilha elevada em cavidade (`UNSAFE`), fixação declarada (`UNKNOWN` + avisos), ferramenta longa × curta (haste colide na curta), geometria ausente (`UNKNOWN` e bloqueio estrito), política sem prova (não reduz; `UNKNOWN` mantém retração) e política com prova (`CLEAR` reduz), além de bloqueio de `UNSAFE` e `UNKNOWN` estrito no pós.

### Arquivos alterados

`fcam/links.py` (novo), `fcam/toolpath.py`, `fcam/simulation.py`, `fcam/post.py`, `fcam/lathe/post.py`, `fcam/wire/post.py`, `tests/test_m2_links.py` (novo) e `tests/test_p1_operations.py` (ajuste explicado abaixo).

### Ajuste de teste existente (explicação)

`tests/test_p1_operations.py::P1Stage2Test.test_retraction_policy_and_link_feeds_change_path_and_gcode` esperava que `minimal` reduzisse a retração **sem verificar obstáculo** e que `shortest` removesse movimentos de retract. Esse era exatamente o comportamento antigo que o Marco 2 proíbe. O teste foi atualizado para verificar o novo contrato: política explícita no resultado/status; neste contorno o candidato tem ligação `UNSAFE`/`UNKNOWN`, então a retração completa é mantida; a política `shortest` também não remove retract sem prova. O caso de redução **com** prova `CLEAR` está coberto no novo `test_retraction_policy_does_not_reduce_without_clear_proof`. Nenhum G-code de referência existente foi alterado para mascarar falha.

### Simplificações / bloqueios do Marco 2

- A prova de fresamento usa o bruto restante como proxy da peça (não faz booleanos OpenCASCADE por amostra); para operações com compensação no controle (`G41/G42`), padrão deslocado, furo pré-existente (`mill_thread`/`mill_bore`), operações internas/ciclos do torno (`lathe_bore`, `lathe_drill`, `lathe_thread`) e fio, o estado é `UNKNOWN` com motivo claro.
- `link` em avanço é tratado como transição de corte (não bloqueia material que ele corta); `rapid`/`retract` são os movimentos de deslocamento livre verificados contra o bruto.
- Fixação, castanhas, mesa e geometria real de haste/suporte não são modeladas; só há aviso e `UNKNOWN` quando a fixação é declarada.
- `strict_links` é opção de API do pós; não foi adicionado controle visual novo à interface para não mudar aparência.

## Marco 3 — pós-processadores

### Evidências e solução

- **Capacidades**: `fcam/post_validation.py` declara `CAPABILITIES` para `milling`, `turning` e `wire` com `id`, `units`, `decimal_precision`, `arc_format`, `planes`, `cycles`, `return_planes`, `axis_limits`, `start`, `end` e `move_types`.
- **Validação antes de emitir**: `pv.validate_all` roda no fresamento (`fanuc_gcode` e `_operation_section`), no torno (`fanuc_lathe_gcode`/`_operation_lines`/programa) e no fio (`_validate_wire`) antes de montar linhas. Bloqueia: ferramenta inválida (`models.validate_tool`), tipo de movimento não suportado (sem fallback G01/G81 silencioso), ciclo de furação desconhecido, plano de retorno inválido, movimento sem coordenada/finita, arco inválido, limite de eixo configurado (`FcamSetup.AxisLimitsJson`, mm; vazio = sem limite) e ligação `UNSAFE`/`UNKNOWN` estrito.
- **Arcos**: `pv.validate_arcs` valida plano declarado/suportado, centro/raio inicial×final com tolerância configurável (usa `passes.tolerance`), raio nulo e pontos coincidentes sem centro; casos não suportados param com mensagem clara (não linearizam silenciosamente). Fresamento emite G02/G03 em G17, G18 (X/Z/I/K) e G19 (Y/Z/J/K) com troca de plano e restauração de G17; torno declara G18/I/K; fio G17/I/J. `sim/path.point_on_move` foi corrigido para interpretar planos e arcos G18 com `K=0` (e G19).
- **G98/G99 e ciclos**: furação de fresamento continua validando G98/G99 e ciclos G81/G82/G83/G73/G84/G85/G86/G89; torno declara G76 e G99; fio não declara ciclos.
- **Golden**: `tests/golden_gcode/README.md` criado com a lista dos casos obrigatórios e a regra de que nenhum `.nc` vira referência automática antes de revisão humana; os candidatos `.nc` ainda não foram gerados/revisados (simplificado/bloqueado por revisão humana).

### Arquivos alterados

`fcam/post_validation.py` (novo), `fcam/post.py`, `fcam/lathe/post.py`, `fcam/wire/post.py`, `fcam/sim/path.py`, `fcam/document.py` (propriedade opcional `AxisLimitsJson`), `tests/test_m3_post_validation.py` (novo), `tests/golden_gcode/README.md` (novo).

### Simplificações / bloqueios do Marco 3

- Arcos inválidos param com erro claro; não há linearização automática com tolerância configurável (permitido pelo plano: “linearize … ou pare com mensagem clara”).
- Limites de eixo existem via `AxisLimitsJson` (mm) sem novos campos visuais; se vazio, não há limite configurado. Para torno, X é comparado em diâmetro.
- `Setup.Machine` continua descritivo; não foi tornado obrigatório para não quebrar documentos/posts Fanuc padrão existentes. A validação bloqueia quando falta capacidade/ferramenta/ciclo/limite aplicável; “dados de máquina ausentes” como perfil obrigatório ficou simplificado.
- Golden G-code ainda depende de geração/revisão humana; nenhum arquivo esperado foi aceito automaticamente.

## Testes executados (resultado real)

- Antes desta rodada (baseline registrado em `docs/PROGRESSO_OPERACOES.md`): `scripts/test.sh` **138 testes OK** (base histórica; na Parte 1 já estava em 168). Ao iniciar o Marco 0 desta rodada: **168 testes OK**, UI smoke OK, GUI smoke OK.
- Durante os marcos foram executados testes direcionados por etapa (M1 `test_m1_reliability`, M2 `test_m2_links`, M3 `test_m3_post_validation`, além de `test_p1_operations`, `test_post_simulation`, `test_lathe`, `test_wire`, `test_toolpath`, `test_document`, etc.); todos passaram após os ajustes documentados.
- Suíte completa final desta rodada: **202 testes OK** (`Ran 202 tests in 370.889s`); `scripts/test_ui.sh`: **OK** (`UI SMOKE OK` / `UI EDITORS OK`, exit 0); `scripts/test_gui.sh`: **OK** (`GUI SMOKE OK`, exit 0).

## Compatibilidade com `.FCStd`

- A única propriedade nova no documento é `FcamSetup.AxisLimitsJson` (string opcional), adicionada por `_ensure_props` em documentos restaurados; vazia = sem limites, portanto documentos antigos continuam válidos.
- `ToolpathJson` antigo sem estados de ligação é aceito: `validate_for_post` recalcula os estados antes do pós; `g76_line1/2` antigos têm fallback no pós de torno.
- Os testes de salvar/reabrir existentes (`test_document.py`, `test_p1_operations.py`) continuam passando; não foi criado campo de versão de esquema.

## Riscos restantes e o que ficou sem comprovação

- Nada foi validado em máquina/controlador Fanuc real; o simulador do comando e a validação na máquina continuam obrigatórios.
- Verificação de ligações é conservadora/amostrada e não substitui o simulador de comando; não modela fixação/castanhas/mesa/suporte real; operações `UNKNOWN` só são bloqueadas com `strict_links=True` (padrão avisa e mantém retração conservadora).
- Rosca G76 em polegadas, torneamento com `WCSOrigin` não nulo, rotação de Setup/WCS, furos pré-existentes no estoque, compensação no controle e ciclos internos de torno são bloqueados ou marcados `UNKNOWN` em vez de validados geometricamente.
- Golden G-code depende de revisão humana; casos G18/G19 de fresamento foram testados com movimentos sintéticos no pós/interpolador, não com estratégias geradoras que emitam esses planos.
- OpenCamLib real, colisão detalhada de inserto/castanhas, simulação de rebaixos/rosca real e versão de esquema `.FCStd` continuam na rodada futura do plano.

## Próximo passo

Marcos 1 a 3 encerrados conforme o plano: parar aqui e entregar o resumo final curto e a lista do que ficou sem comprovação. A rodada futura do plano não foi iniciada.
