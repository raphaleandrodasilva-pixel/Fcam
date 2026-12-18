# Casos golden de G-code — candidatos pendentes de revisão humana

Esta pasta existe para os casos pequenos previstos no Marco 3 do
`docs/PLANO_CONFIABILIDADE.md`. Nenhum arquivo `.nc` desta pasta é usado como
referência automática de teste até ser **gerado, inspecionado e aprovado por uma
pessoa**; os testes atuais não geram e aceitam a própria saída como golden.

Casos que precisam ser produzidos e revisados antes de virarem referência:

- `facear_mm.nc`
- `contorno_externo_mm.nc`
- `cavidade_com_ilha_mm.nc`
- `furacao_mm.nc`
- `arco_g17_g18_g19_mm.nc`
- `perfil_externo_torno_mm.nc`
- `facear_torno_mm.nc`
- `canal_torno_mm.nc`
- `rosca_torno_mm.nc`
- `troca_de_ferramenta_mm.nc`
- `mudanca_wcs_g55_mm.nc`
- `facear_polegada.nc` (G20)

Critério de revisão humana: conferir cabeçalho/rodapé, unidades e escala,
WCS, ferramenta/compensação, coordenadas dos movimentos, ciclos, arcos e
retração antes de remover o sufixo de candidato e referenciar o arquivo em um
teste de comparação. Até lá, o Marco 3 fica marcado como simplificado nesse
ponto no relatório de confiabilidade.
