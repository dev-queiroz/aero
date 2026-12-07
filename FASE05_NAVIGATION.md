# Fase 05 — navegação visual e mapeamento

## Implementação

- `aero_visual_odometry.py` fornece fluxo óptico LK com verificação forward/backward, ORB, razão de Lowe, matriz essencial e RANSAC/recoverPose. Quadros com poucos inliers, confiança baixa ou referência degradada são rejeitados. A translação recuperada tem direção, mas não escala métrica.
- `aero_visual_navigation.py` integra incrementos relativos, seleciona keyframes por distância, detecta perda/recuperação de referência, faz busca experimental de lugares via ORB + homografia RANSAC e exporta JSON/CSV. Fechamento é recusado se dois keyframes candidatos tiverem pontuações muito próximas. Mesmo com essa regra, lugares repetitivos ainda podem causar associações erradas; não usar o mapa para navegação física.
- O fluxo inferior só vira deslocamento em metros quando recebe altura e intrínsecos válidos. A triangulação monocular usa baseline unitário e declara escala arbitrária. Marcadores ArUco/AprilTag retornam distância apenas com dimensão conhecida, calibração válida e geometria aproximadamente frontal; o detector de plataforma depende de IDs configurados.
- `aero_depth.py` executa MiDaS v2.1 small local em ONNX/CPU. A saída é profundidade inversa **relativa**, nunca distância em metros. O download é explícito (`baixar_modelo_depth.py`), verificado por SHA-256, e o peso não é versionado. O upstream declara MIT: [MiDaS](https://github.com/isl-org/MiDaS).
- `aero_path_planning.py` usa A* 3D em grade com inflação de obstáculos, validação de arestas e simplificação de linha de visada. `aero_control.py` replaneja por segmento em loop exclusivamente no runtime do simulador. A assistência visual só emite sugestões locais e não possui canal de transmissão.
- `aero_camera_degradation.py` modela os perfis declarados para câmera frontal (640×480, 22 FPS) e inferior (240×320, 15 FPS), JPEG, blur, iluminação, perda e latência variável. A troca é serial: não assume transmissão simultânea. São limites configuráveis de ensaio, não medição do T6.
- O Control Center expõe o mapa relativo, trajetória, exportação, sugestões visuais e troca simulada de câmera; origem sintética/gravada permanece identificada e motores bloqueados. Screenshot X11 real: `resultados/control-center/phase5-control-center.png` (1920×1080, evidência local ignorada pelo Git).

## Avaliação reprodutível

Dataset: sequência oficial TUM RGB-D `freiburg1_xyz`; comparação usa RGB e pose ground truth sincronizadas por timestamp, sem interpolação. Licença e instruções estão na [página oficial TUM RGB-D](https://cvg.cit.tum.de/data/datasets/rgbd-dataset). O checkout local já continha os dados; nenhum download adicional foi necessário. Relatórios e amostras RGB-D locais estão sob `resultados/datasets/` (ignorados pelo Git). As métricas abaixo são específicas da bancada Linux e do conjunto de amostras.

### Odometria relativa (pares com stride 10; perfil da câmera altera amostragem)

| Ensaio | Associados / aceitos | Rejeitados / quadros perdidos | Erro rotacional mediano / P90 | Erro de direção mediano / P90 | Latência VO mediana / P90 | FPS de algoritmo | CPU total |
|---|---:|---:|---:|---:|---:|---:|---:|
| TUM nativo sem degradação | 80 / 76 | 4 / 0 | 1,948° / 6,518° | 15,194° / 117,165° | 29,0 / 33,9 ms | 33,20 | 99,98% |
| Perfil frontal degradado | 84 / 69 | 15 / 6 | 1,569° / 6,385° | 11,564° / 109,468° | 26,9 / 29,4 ms | 37,68 | 99,98% |
| Perfil inferior degradado | 80 / 51 | 29 / 16 | 3,051° / 8,991° | 24,754° / 91,229° | 7,0 / 9,1 ms | 142,41 | 99,98% |

Perfis degradados usam JPEG Q45, kernel de blur 5, brilho 0,48 e perda de quadro de 8% frontal / 12% inferior, com latência sorteada de 35–150 ms / 55–210 ms. `camera_seed=20261207`, seed OpenCV 7 e thread count 1. Algoritmo rápido no perfil inferior decorre da resolução menor; não representa frequência física da câmera. O erro direcional P90 acima de 90° revela ambiguidade grave em alguns pares, inclusive sem degradação. A métrica só considera pares aceitos, por isso cobertura/rejeições devem ser lidas junto ao erro. Números reproduzidos em `phase5-vo-*.json`.

Comando (escolha perfil `native`, `front` ou `bottom`; acrescente `--degraded` para o ensaio degradado):

```bash
./.aero-venv/bin/python aero_vo_eval.py --dataset resultados/datasets/tum-freiburg1-xyz --profile bottom --degraded --stride 5 --camera-seed 20261207 --output /tmp/vo.json
```

### A* sob perturbação aleatória de obstáculos

`aero_path_eval.py --count 100 --seed 20261207` cria quatro esferas por cenário em distribuição uniforme fixa, mantém início (0,0,1) e destino (3,0,1), usa grade de 0,2 m e margem de 0,12 m e valida cada caminho suavizado. Os 100/100 cenários resultaram em caminho livre validado; zero sem caminho e zero inválidos, comprimento médio 3,040 m, 2,70 pontos por caminho e 1,614 s (61,94 cenários/s). Isto testa planejamento geométrico, não dinâmica de voo, detecção de obstáculo, eficácia do controlador ou comportamento físico. O relatório gerado está em `resultados/phase5-path-eval.json` (local/ignorado). Reproduza com:

```bash
./.aero-venv/bin/python aero_path_eval.py --count 100 --seed 20261207 --output /tmp/path-eval.json
```

### Mapeamento relativo

Após reduzir a escala visual arbitrária de cada translação de unidade para 0,1 unidade e rejeitar relocalização ambígua, o ensaio stride 10 processou 81 imagens com ground truth associado, formou 32 keyframes, detectou 9 perdas, 6 recuperações e 31 fechamentos de lugar. Latência mediana/P90 101,6/217,3 ms; 8,58 FPS, CPU 99,98% de um núcleo. O ATE após melhor alinhamento Sim(3) somente para avaliação foi mediana 0,155 m, P90 0,281 m e máximo 0,357 m. Esse erro não é uma estimativa em metros gerada pelo mapper: alinhamento ajusta escala, rotação e translação usando o ground truth, e a trajetória emitida permanece arbitrária. A versão inicial reconhecia 59 lugares e alinhava em 0,143 m mediano; a regra de ambiguidade baixou os fechamentos para 31 e o alinhamento ficou 0,155 m. O ensaio continua vulnerável a falsos positivos e não é resultado de navegação absoluta. Relatório da nova execução: `resultados/phase5-map-eval-rerun.json` (local/ignorado).

### Profundidade relativa

24 quadros TUM RGB-D, amostragem de pixels a cada 8 px, configuração atual com quatro threads OpenCV: Spearman para profundidade inversa relativa 0,841; RMSE após alinhamento de escala/deslocamento 0,106 em domínio normalizado; latência mediana/P95 35,1/41,9 ms; 18,20 FPS de ponta a ponta; CPU agregado 305%; pico RSS de processo 1056,7 MB (inclui pico de carregamento). O teste usa profundidade RGB-D como referência e alinhamento ajustado por imagem; não valida distância absoluta nem segurança de desvio. Bench de inferência isolada para 1/2/4/8 threads OpenCV mediu 9,25/15,8/26,36/32,31 FPS e latências medianas 102,8/57,7/32,6/25,5 ms; ponta-a-ponta inclui leitura e comparação de quadros. O limite local varia com o host. Resultado atual: `phase5-depth-current.json`; execução inicial de uma thread está em `midas-depth-evaluation.json`.

## Execução de regressão e limitações

Testes unitários novos cobrem perda/recuperação, escala desconhecida, relocalização e rejeição de ambiguidade, câmera bottom com/sem referência de altura, marcadores gerados, A*, replanejamento dinâmico, degradação e profundidade. A suíte completa é registrada em `PROJECT_STATE.md` após validação desta revisão.

Não há evidência de T6 físico nesta fase. O TUM é uma sequência indoor de câmera diferente; o perfil e degradações T6 são sintéticos. CPU ocupada perto de 100% nos ensaios de visão indica que o pipeline ainda precisa de orçamento temporal, limitação de taxa e benchmarks com o perfil de hardware-alvo. A telemetria do dataset serve apenas para avaliação offline. Nenhum método atual deve controlar o drone.

## Experimento passivo no T6 — sem hélices

Pré-condições: ambiente aberto e autorizado; remover todas as hélices e inspecionar remoção; não conectar bateria de voo se vídeo puder ser alimentado por USB; manter controlador fora de modo de armamento; usar captura receive-only; não executar comandos de controle, atualização de firmware ou configuração de rede. Se remover hélices ou assegurar não-armamento não for possível, parar.

1. Fotografar e registrar o estado inicial e identificar fisicamente câmera frontal/inferior sem presumir os nomes do protocolo. Capturar uma fonte por vez e usar o adaptador de vídeo já validado no Studio; registrar apenas os perfis/protocolos conhecidos e não fazer varredura de endereços.
2. Para cada canal selecionado manualmente, gravar ao menos 60 s em cena estática e em movimento manual do equipamento (motores desligados). Guardar captura original e hash; registrar resolução, FPS de chegada, quadros duplicados/perdidos, latência e uso de CPU. Esperado: fronteira de fonte identificada, sem comandos ou telemetria física inventada.
3. Imprimir `aero_calibration.py` checkerboard e medir o lado quadrado com régua. Em cada resolução/câmera, capturar pelo menos 15 vistas nítidas distribuídas pelo campo visual; rejeitar blur/reflexo/cobertura insuficiente. Registrar RMS reprojection error e intrínsecos por serial/nome identificador; critério inicial experimental: RMS < 1,0 px e imagens cobrindo bordas/centro, sem tratar como certificação.
4. Com motores desligados, movimentar manualmente o T6 em translações e rotações pequenas, repetíveis e anotadas com régua/transferidor; capturar sequências para fluxo óptico/VO e registrar retorno ao mesmo padrão texturizado. Comparar somente deslocamento relativo, contagem de perdas, recuperação e latência. Sem escala externa, aceitar apenas direção relativa; rejeitar output com confiança baixa.
5. Colocar marcador ArUco/AprilTag impresso de tamanho medido em planos quase frontais e inclinados; comparar distâncias calculadas por tamanho conhecido com distância medida à mão em diferentes alcances seguros. Validar que remover dimensão/calibração elimina resultado métrico. Testar plataforma com IDs autorizados.
6. Revisar antes de encerrar: desligar fonte, confirmar nenhum estado de armamento, armazenar vídeo/log/calibração e checksums, restaurar apenas configurações locais do assistente se qualquer ajuste manual foi feito e anexar evidência. Não alterar firmware nem rede. Qualquer aquecimento, hélice, armamento ou protocolo inesperado interrompe o teste.

Critérios de aprovação nesta etapa são apenas evidência de ingestão passiva e validade da calibração: resolução e timestamps consistentes, perda e latência registradas, calibração abaixo do limiar experimental, sugestões sem transmissão e nenhuma abertura do canal de comandos. Resultados físicos ainda precisam ser coletados; não foram inferidos desta bancada.
