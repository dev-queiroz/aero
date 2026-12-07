# Estado do projeto AERO

Atualizado: 2026-12-07
Base da Fase 03: commit `c585529` em `main`. A seção da Fase 02 abaixo preserva o histórico anterior.

## Fase 05 — navegação visual e mapeamento

Base da implementação: commit `683b732`; evidências, comandos, parâmetros e protocolo de bancada sem hélices em [`FASE05_NAVIGATION.md`](FASE05_NAVIGATION.md). Implementação permanece experimental e sem caminho de comando físico.

- `aero_visual_odometry.py` reforça LK com verificação forward/backward e trata resultados KNN ORB sem par; Essential matrix/RANSAC continuam emitindo movimento relativo e rejeitando confiança baixa.
- `aero_visual_navigation.py` implementa integração incremental, keyframes com memória limitada, perda/recuperação de referência, relocalização ORB/RANSAC com recusa de candidatos ambíguos e exportação JSON/CSV. Coordenadas/escala do mapa permanecem arbitrárias; alinhamento Sim(3) do avaliador é somente offline.
- `aero_visual_markers.py` oferece detecção ArUco/AprilTag, distância somente quando intrínsecos e dimensão conhecida são fornecidos e indicação de plataforma por IDs selecionados. Câmera inferior só fornece deslocamento métrico quando recebe altura de referência.
- `aero_depth.py` e `aero_depth_eval.py` executam modelo MiDaS v2.1 small local em CPU; saída é inversa/profundidade relativa e não distância. Peso opcional verificado por SHA-256 fica fora do Git. `aero_path_planning.py` calcula A* 3D e `aero_control.py` executa replanejamento por segmento somente no simulador.
- `aero_camera_degradation.py` modela perfil frontal 640×480/22 FPS e inferior 240×320/15 FPS, compressão, blur, iluminação, perdas e latência configuráveis. Câmeras alternam serialmente, sem pressupor simultaneidade. A interface exibe mapa e sugestões de assistência sem transmissão. Captura X11 real [phase5-control-center.png](resultados/control-center/phase5-control-center.png), 1920×1080; o indicador da janela afirma “SIMULAÇÃO LOCAL · MOTORES BLOQUEADOS”.
- Avaliação TUM `freiburg1_xyz`: VO nativo 76/80 pares aceitos (rotação mediana/P90 1,948°/6,518°, direção 15,194°/117,165°); degradação frontal 69/84 (1,569°/6,385°, direção 11,564°/109,468°); inferior 51/80 (3,051°/8,991°, direção 24,754°/91,229°). Há erros de direção extremos e redução de cobertura: ainda não é adequado a navegação sem referência externa/failsafe. CPU ~100% de um núcleo em todos os ensaios. FPS do algoritmo: 33,20 nativo, 37,68 frontal, 142,41 inferior; latência de algoritmo inferior decorre da imagem 240×320 e não é a latência de captura (perfil simulado médio 138,6 ms).
- Mapeador stride 10: 81 quadros com pose associada, 32 keyframes, 9 perdas e 6 recuperações, 31 relocalizações após rejeição de ambiguidades. ATE Sim(3)-alinhado mediano/P90 0,155/0,281 m é apenas avaliação ajustada com ground truth; a pose exportada segue em escala arbitrária. Latência mediana/P90 101,6/217,3 ms; 8,58 FPS; CPU ~100%. Textura repetitiva ainda tem risco de falsa relocalização.
- MiDaS medido em 24 quadros TUM com a configuração final de quatro threads: Spearman da profundidade inversa relativa 0,841; RMSE alinhado em domínio normalizado 0,106; latência mediana/P95 35,1/41,9 ms; 18,20 FPS ponta-a-ponta; CPU agregado 305%; pico RSS do processo 1056,7 MB incluindo carregamento. Saída não tem unidade métrica. Medições ficam em `phase5-depth-current.json` (dataset local ignorado).
- `aero_path_eval.py`: avaliação reproduzível de 100 sementes, quatro obstáculos esféricos por cenário: 100 caminhos livres validados, 0 sem caminho, 0 inválidos; comprimento médio 3,040 m; 2,70 waypoints médios; 1,614 s, 61,94 cenários/s. Métrica verifica geometria planejada em simulação, não evita obstáculos físicos.
- Regressão final X11/Linux: `DISPLAY=:1 ./.aero-venv/bin/python -m unittest discover -q` — **112 testes passaram**; `compileall` e `git diff --check` passaram. Não houve voo, comando de motor, alteração de rede ou compra. Teste físico, Windows PowerShell e câmeras do T6 não estão disponíveis nesta máquina; sequência de experimentos passivos (motores desabilitados, hélices removidas) foi preparada no documento Fase 05.

### Fila técnica atualizada

1. Resolver falsos fechamentos/erro direcional de VO com validação em sequências adicionais e referências independentes; manter rejeição de baixa confiança e escala relativa enquanto não houver referência.
2. Orçar latência de VO, mapeamento e MiDaS para executar fora da thread da interface no hardware-alvo; benchmark atual satura CPU da bancada.
3. No acesso supervisionado ao T6, coletar as evidências passivas do protocolo em `FASE05_NAVIGATION.md`, sem habilitar motores; testar calibração e perfil serial das câmeras.
4. Validar desvio A* com cenários de obstáculos variados e cobrir regressões de missão/replanejamento; executar ensaio físico somente após processo de segurança separado e autorização apropriada.
5. Medir no Windows instalação/assistente/captura após os testes offline; scripts de rede continuam sem execução automática e sem alteração nesta bancada.

## Fase 04 — integração e confiabilidade

Base de código desta continuação: commit `e32478f`. Evidências detalhadas, parâmetros e limitações em [`FASE04_RELIABILITY.md`](FASE04_RELIABILITY.md).

- `aero_simulation.py`: padrão de massa atualizado para 0,113 kg conforme informação documentada do T6 fornecida para esta fase. Arrasto translacional padrão 0,018 N·s/m foi escalado a partir do valor anterior para preservar o amortecimento aproximado; inércia, arrasto angular, força/torque máximos e bateria seguem estimativas não medidas. Falha de link aciona somente no simulador uma descida local, com seleção de coluna livre, deslocamento lateral quando necessário e velocidade de toque pré-recorte registrada. Não é failsafe físico nem modelo validado.
- `aero_stress.py`: cada execução agora registra configuração completa, obstáculo, missão, distância mínima da rota sem o obstáculo, contagem de falhas injetadas/observadas e pouso/collision durante failsafe. Repetições de 300 execuções: semente `20261207`: 266 completas, 12 colisões esperadas por interseção da rota, 0 inesperadas, 22/22 falhas observadas com pouso simulado e 0 incompletas (3,95 s); semente `42`: 257, 21, 0, 22/22, 0 (3,99 s); semente `20261208`: 255, 24, 0, 21/21, 0 (4,28 s). As colisões são cenários em que o obstáculo aleatório atravessa a rota; ainda não existe desvio de obstáculo.
- A auditoria da execução anterior confirmou as 13 colisões da Fase 03 como interseções de obstáculos de raio 0,45 m com as rotas nominais, não crashes numéricos. 12 sementes ainda colidem com o perfil de massa/arrasto revisado; uma deixou de colidir sob essa alteração. As falhas anteriores encerravam comandos e deixavam a aeronave simulada cair; agora a mesma classe de falha tem resposta autônoma **simulada** e critérios de toque medidos antes de clipping do solo.
- `aero_media.py`: `CapturedJpegPlayback` lê `quadros.csv`/JPEGs produzidos pelo AERO Studio/PCAP, limita a caminhos locais no diretório selecionado e preserva timestamps relativos. O Control Center oferece replay offline desta captura.
- `aero_camera_source.py`: webcam explicitamente selecionada, worker independente, fila de último quadro e métricas de cadência; nenhum dispositivo é varrido ou aberto automaticamente. `aero_studio_adapter.py` reutiliza o receptor/guarda do Studio em Windows, com escolha confirmada de perfil Bv/By e sem interface de voo. O Control Center permite as fontes sintética, arquivo, PCAP, webcam ou T6_VIDEO. Vídeo ao vivo usa origem explícita e telemetria física não é inventada.
- `aero_calibration.py` e Control Center: tabuleiro SVG imprimível, qualidade por imagem, calibração intrínseca/erro de reprojeção e persistência por identificador de câmera. Testes usam imagens sintéticas; sem imagens/calibração de uma câmera física. A escala da odometria monocular permanece relativa.
- `assistente_bancada_windows.ps1` / `ASSISTENTE_BANCADA_WINDOWS.md`: inventário de rede/câmeras somente leitura, diagnóstico local, coleta de evidências e revisão de captura gravada. Testes estáticos não encontraram comandos de alteração automática de rede. `pwsh` não existe nesta bancada; script não foi executado no Windows.
- Regressão completa em X11/Linux: `DISPLAY=:1 .aero-venv/bin/python -m unittest discover -q` — **84 testes passaram**; `compileall` e `git diff --check` passaram. A interface capturada em [phase4-control-center.png](resultados/control-center/phase4-control-center.png), 1540×970.
- Benchmark de UI local: 4,011 s, arquivo SIMULATED 640×360 a 24 FPS nominais, 85 quadros/21,193 FPS observados, intervalo mediano 45,162 ms/P95 52,500 ms, zero descarte, CPU 68,2% de um núcleo, RSS amostrado máximo 264,4 MB e pico inicial 947,5 MB. Essa configuração não sustenta os 24 FPS solicitados; os resultados são específicos da bancada.
- Nenhum motor, rede do host, voo físico ou compra foi acionado. Os receptores T6, webcam real e assistente PowerShell não puderam ser exercitados neste Linux sem AX201/Windows/T6.

### Pendências técnicas priorizadas

1. Validar o adaptador AERO Studio/Control Center no Windows dentro da sessão supervisionada, após parar o receptor do Studio, verificando vídeos e a guarda de UDP/8090; coletar resolução, FPS, perdas e logs sem telemetria inventada.
2. Reproduzir capturas PCAP reais e testar webcam identificada, gravação/replay e calibração com pelo menos três vistas reais por câmera/resolução; o modo PowerShell e o hardware não estão disponíveis nesta bancada.
3. Desenvolver e avaliar replanejamento em torno dos obstáculos que cruzam rotas; por enquanto o comportamento correto é classificar e interromper a colisão simulada.
4. Ampliar avaliações quantitativas de fluxo/VO e validação de massa, inércia, arrasto e pouso com evidência independente. Valores físicos e failsafe continuam estimativas/simulação, sem autorização para atuação de motores.

Sem cronograma por datas; cada pendência depende da evidência ou do acesso acima.

## Fase 03 — estado e evidências desta bancada

- O proprietário informou que **as oito verificações manuais da Fase 02 passaram** na bancada Linux. Esta aprovação foi comunicada pelo usuário; os registros individuais não foram fornecidos e não são apresentados como verificações repetidas nesta fase.
- `aero_control_center.py`: abas ambiente 3D e cinco gráficos, rotação/inclinação/zoom por mouse, trilha real simulada distinta da rota planejada, edição/exclusão/reordenação de waypoints, painéis de parâmetros de simulação e de assistência, comandos de emergência, retorno, pouso e manutenção de posição **exclusivamente simulados**. A legenda e o indicador de modo mantêm a origem sintética explícita.
- `aero_scene.py`: projeção/inversão de coordenadas locais e validação do editor de waypoints. Editar a rota invalida o plano anterior para impedir execução de uma versão desatualizada.
- `aero_flight_intelligence.py`: PID adaptativo experimental com ganho reduzido sob baixa confiança, correção saturada e integral limitada; manutenção de posição com rajada e perda visual, retorno à origem, pouso e trava de emergência. `aero_control.py` expõe apenas o simulador; nenhuma conexão física é aberta. A emergência descarta a fila de comandos e zera a força comandada, mas não simula um pouso seguro; a gravidade pode causar queda após a parada. O painel só destrava quando uma nova simulação é configurada.
- A perda visual no controlador é um intervalo **injetado**. Durante esse intervalo, a propagação usa a velocidade ideal do simulador como aproximação inercial; não é desempenho de VO, IMU real ou segurança de voo. A confiança é heurística e não calibrada.
- `aero_media.py`: inferência YOLOX em thread com fila de último quadro e descarte de quadros obsoletos; renderização sintética e codificação MP4 em outra thread com fila limitada e contagem de quadros descartados; resolução/FPS configuráveis e manifesto `.telemetry.json` com um registro por quadro codificado; reprodução local com pausa, busca e sincronização pelos timestamps. O preview da UI segue 320×180, enquanto a gravação sintética é renderizada diretamente na resolução escolhida (padrão 640×360, 24 FPS). O FPS do arquivo é nominal; os timestamps laterais preservam o tempo observado e podem revelar jitter. Vídeos sem manifesto são rotulados sem telemetria; nenhum dispositivo ou URL é aberto.
- `aero_stress.py`: **300 missões** com semente `20261207`, modos variados, rajadas, ruído, deriva, perda de pacotes, latência, falhas injetadas e obstáculos: **265 completas, 13 colisões, 22 falhas de comunicação e 0 outras incompletas**. As 35 falhas são condições injetadas/obstáculos, registradas por categoria; não representam ensaio físico. Relatório local ignorado em `resultados/control-center/phase3-stress.json`. Comando: `./.aero-venv/bin/python aero_stress.py --count 300 --seed 20261207`.
- O TUM Freiburg1 XYZ com ground truth oficial foi avaliado em `VO_EVALUATION.md`: stride 10, **71/80 pares VO válidos**, erro angular de rotação mediano/P90 **1,497°/6,705°**, erro de direção mediano/P90 **12,257°/113,363°** em 70 pares. Stride 5: 121/160 válidos, rotação 1,289°/3,198°, direção 16,273°/113,663° em 118 pares. A cauda grande impede uso sem verificação adicional. Sem escala métrica, ATE ou posição absoluta. Dados e relatórios ficam em `resultados/datasets/tum-freiburg1-xyz/` ignorado.
- Open Images V7, 20 imagens/25 caixas de person, car, dog, cat, licenças verificadas conforme `DETECTION_EVALUATION.md`: **TP 17, FP 24, FN 8, precisão micro 0,415, recall micro 0,680**, inferência CPU **3,50 FPS**, latência mediana **283,9 ms**, p95 **298,2 ms**. É uma amostra pequena escolhida, não estimativa geral nem avaliação de vídeo aéreo. Imagens e relatório local ignorados.
- `DISPLAY=:1 ./.aero-venv/bin/python -m unittest discover -q`: **63 testes passaram**, incluindo integração Tk, transporte, controles, mídia, VO, detector, segurança e testes anteriores. O cenário GUI automatizado abriu, planejou e executou missão local, editou waypoints, gravou/reproduziu vídeo, reconfigurou o simulador e acionou a trava simulada.
- Screenshots X11 reais: `resultados/control-center/phase3-control-center.png` e `phase3-graphs.png`, ambos 1540×970, ignorados pelo Git. Uma sessão de UI de ~8 s com detector local, missão waypoint e gráficos mediu **CPU média do processo 59,0% de um núcleo** e **RSS máximo mostrado 242 MB**; esses valores são desta bancada e variam com carga/modelo. A UI envia no máximo um quadro a cada 0,5 s ao worker; inferência não ocupa o thread Tk. A medição não é benchmark de fluidez ou de hardware embarcado.
- A janela mínima **1220×780** foi verificada: controles de mídia visíveis e coluna direita rolável para alcançar os comandos; screenshot real `resultados/control-center/phase3-minimum-window.png` (ignorado). O benchmark reproduzível `DISPLAY=:1 ./.aero-venv/bin/python aero_ui_benchmark.py --duration 6 --fps 30 --width 1280 --height 720` produziu MP4 decodificável com **152 quadros em 6,011 s**, **25,289 FPS observados**, intervalo mediano **41,587 ms**, P95 **43,074 ms**, **0 descartes**, CPU média **86,2% de um núcleo** e RSS amostrado máximo **275,6 MB**. O limite de alto consumo de memória do processo marcou **823,3 MB já antes da gravação**; é um pico transitório de inicialização não explicado por este ensaio, distinto do RSS amostrado durante a gravação. Arquivo e JSON em `resultados/control-center/`, ignorados. O FPS codificado nominal foi 30; esta bancada **não sustentou 30 quadros/s reais** nesse ensaio. Não há medição no Windows.
- Não houve voo, atuação de motor, conexão ao drone, alteração de rede, compra ou execução de scripts Windows nesta fase. O protocolo passivo de câmera foi refinado em `PLANO_TESTE_CAMPO.md`.

## Histórico da Fase 02

- Branch `main`; o checkout começou limpo e sincronizado com `origin/main` em `f38ec8e`.
- O histórico disponível até a base tem um commit principal e sem tags. A documentação e os testes existentes foram lidos antes de alterar o projeto.
- `AERO-STUDIO.md` registra experiências Windows anteriores com capturas T6; os arquivos de evidência antigos não estavam disponíveis neste checkout e esses resultados não foram repetidos.
- Bancada Linux com Ethernet, sem adaptador Wi-Fi e sem ligação ao drone. Não houve teste físico nem alteração na configuração de rede do host.
- `AGENTS.md` contém a diretriz permanente de desenvolvimento contínuo solicitada.

## Funcionalidades preservadas (anteriores à Fase 02)

- `aero.py`, `aero_bancada.py`, `aero_dinamica.py`, `inventario_aero.py`: captura/análise receive-only, parsing PCAP/PCAPNG, extração de JPEG, auditoria de eventos e estatísticas.
- `simulador_aero.py`: cenários sintéticos de vídeo/fragments.
- `aero_voo.py`: rota XYZ didática com vento e fusão simples de altitude; não é física validada.
- `aero_recon.py`: triangulação experimental estéreo para pontos e matrizes de projeção informados.
- `studio_visao.py`, `aero_studio.py`, ferramentas PowerShell e `lab-usb`: estabilização OpenCV, detecção ONNX, UI/ingestão existentes e experiências de captura/rede. A rota de vídeo ao vivo é um recurso existente do Studio antigo; o Control Center novo não abre câmera ou socket.

## Fase 02 implementada

- `aero_control_center.py`: cockpit Tkinter multiplataforma com ambiente 3D isométrico, drone, obstáculo e rota, câmeras sintéticas frontal/inferior ou vídeo gravado, telemetria identificada como sintética, confiança, link simulado, bateria, controle manual simulado, gravação, inserção e execução de waypoints, oito modos cinematográficos, histórico, eventos e métricas de processo. A edição/reordenação completa foi adicionada na Fase 03. Não oferece operação física.
- `aero_simulation.py`: estado 6DoF (XYZ/velocidade + roll/pitch/yaw e taxas angulares), inércia diagonal, arrasto linear, vento constante/gusts, ruído gaussiano, deriva randômica, atraso e perda de pacotes, falha de comunicação com corte de comandos, obstáculo e consumo estimado de bateria.
- `aero_mission.py`: hover, waypoint, orbit, reveal, dronie, follow, flyover, panorama; amostragem suave, limite de velocidade e exportação JSON.
- `aero_visual_odometry.py`: calibração/undistortion, fluxo óptico, ORB, correspondência, Essential matrix/RANSAC e recoverPose. Recusa fontes live, rejeita baixa confiança e não afirma escala métrica ou localização absoluta.
- `aero_perception.py`: detecção/rastreamento e enquadramento cinematográfico simulado para dados simulados ou arquivos selecionados; latência/FPS; proíbe fonte live. `studio_visao.py` aceita OpenCV Zoo YOLOX quantizado e backend CPU.
- `aero_control.py`, `aero_transport.py`: eventos, persistência de missões, gravador sintético, runtime local e fronteira de segurança. O adaptador físico sempre falha fechado; simulador não abre sockets.
- `baixar_modelo_objetos.py`: download opt-in e hash-check do modelo gratuito OpenCV Zoo para a pasta ignorada `modelos/`. Pesos não são versionados.
- `diagnosticar_rede_windows.ps1`: inventário somente leitura. `restaurar_rede_windows.ps1`: restauração explícita a partir de snapshot. Nenhum script foi executado nesta máquina Linux.

### Aproximações e limites do simulador

O translacional usa força como entrada no referencial do corpo transformada para o mundo, massa pontual, gravidade fixa, arrasto linear isotrópico e integração explícita semi-implícita. Rotação usa eixos Euler, inércia diagonal e torque sem acoplamento giroscópico. Vento constante e rajadas senoidais são perturbações arbitrárias, não campo atmosférico. Ruído do sensor é gaussiano independente; deriva é passeio aleatório com incremento escalado pela raiz de dt. Latência é fila determinística; perda de pacote é Bernoulli e falha abrupta é um tempo configurado. Obstáculos são esferas sem resposta de contato elaborada. Bateria é um percentual linear heurístico por segundo e esforço; não é modelo eletroquímico. Controlador PID simplificado, solo z=0 e colisão binária também não modelam um multirrotor real. Confiança é um índice heurístico, não probabilidade calibrada.

## Evidências verificadas nesta sessão Linux

- `./.aero-venv/bin/python -m unittest discover -v`: **34 testes passaram**, inclusive testes preexistentes de PCAP, UDP, estatística, estabilização e rota, e casos novos de simulação, visão, integração, transporte fail-closed, rede Windows e modelo CPU.
- `javac`/`java` também executaram `lab-usb/UdpPacketTest.java`: checksum IPv4, endereços/portas sintéticos, payload e validação passaram. `baixar_modelo_objetos.py` revalidou os dois hashes locais sem baixar novamente.
- Oito modos cinematográficos executaram completamente em simulação com rajadas, ruído, deriva, latência, perda e obstáculo; limites de rota/força, perda de confiança, colisão e falha de comunicação são testados. Nada disso é evidência de voo.
- A repetição documentada gerou `resultados/control-center/phase2-simulation-report.json`: 8/8 modos completos sob o perfil acima, sem colisão/falha; 1.849 subpassos no total. O arquivo é local/ignorado pelo Git.
- Dataset TUM RGB-D `freiburg1_xyz`, somente AVI RGB, decodificado: 798/798 quadros, 640×480, 30 FPS. Fluxo óptico mediano de confiança 0,190 em 79 pares amostrados; ORB/RANSAC válido em 75/79. Sem associação temporal ao ground truth, sem comparação de erro, escala métrica ou posição absoluta. Detalhes, hashes e licenças em `DATASETS.md`.
- YOLOX INT8 OpenCV Zoo em CPU no mesmo clipe: 27 inferências, latência mediana 283,49 ms, p95 289,87 ms, 168 detecções somadas. É somente benchmark de processamento; não valida precisão. Inferência em quadro sintético vazio teve zero detecções.
- Screenshot real da UI Linux: `resultados/control-center/control-center-linux.png` (ignorado pelo Git), 1540×970; mostra painéis, eventos e histórico. Uma missão hover acionada pela própria UI completou e registrou eventos de início/fim com fonte SIMULATED. O detector no painel é amostrado a 1 FPS para limitar o custo e mostra FPS/latência.
- Durante uma execução UI de 7 s (incluindo inicialização, carregamento local do modelo e hover), CPU média do processo foi 36,2% de um núcleo e RSS máximo 233,3 MB. Esses são números desta bancada e incluem o aquecimento do processo; não são metas ou dados de hardware embarcado.
- A estação abriu e executou em X11 (`DISPLAY=:1`). O screenshot documenta o estado visual, não voo.
- `test_capturar.ps1`, validação PowerShell e restauração Windows não podem ser executados neste Linux. Sem logs do laptop, não é possível determinar a causa histórica da perda de internet.

## Pendências priorizadas por dependência técnica

1. Avaliar VO em outras sequências com ground truth e calibração adequada; diagnosticar erros de direção acima de 90° e calibrar limiares de rejeição. Escala exige referência externa.
2. Ampliar avaliação do detector com amostra estratificada maior e cenas de perspectiva aérea com direitos verificados; medir rastreamento temporal por identidade, além de caixas isoladas.
3. Validar instalação, rolagem e codec MP4V no Windows real. Executar testes passivos de câmera e ferramentas de rede somente quando o equipamento estiver disponível, conforme protocolo; conservar snapshots antes/depois.
4. Melhorar a cadência de captura/GUI em 1280×720 para aproximar 30 FPS reais e medir jitter em sessões longas; o benchmark observado ficou em 25,289 FPS. Investigar o pico transitório de RSS na inicialização e avaliar política de descarte da fila em missões longas.
5. Validar o controle de posição contra dinâmica mais realista e estimativas visuais reais antes de qualquer discussão de controle físico. A implementação presente continua restrita ao simulador.

A fila depende de evidências e acessos, sem datas artificiais. Cada resultado futuro deve ser registrado com procedimento e arquivo de evidência.
