# Estado do projeto AERO

Atualizado: 2026-12-07
Base desta fase: commit `f38ec8e` (trabalho local derivado diretamente dele).

## Repositório e histórico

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

- `aero_control_center.py`: cockpit Tkinter multiplataforma com ambiente 3D isométrico, drone, obstáculo e rota, câmeras sintéticas frontal/inferior ou vídeo gravado, telemetria identificada como sintética, confiança, link simulado, bateria, controle manual simulado, gravação, edição e execução de waypoints, oito modos cinematográficos, histórico, eventos e métricas de processo. Não oferece operação física.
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

1. Revisar usabilidade da UI sob resolução menor, scroll/escala e documentação de instalação multiplataforma.
2. Capturar sequência visual rotulada e associar timestamps/ground truth para avaliação quantitativa da odometria; escala requer referência externa.
3. Medir detector em conjunto de teste com direitos verificados e anotações apropriadas; avaliação atual não fornece precisão/recall.
4. Executar scripts de diagnóstico/restauração no Windows em cópia de teste com snapshots; confirmar a conectividade antes/depois sem alterar permanentemente DNS/DHCP/gateway/métricas.
5. Executar `PLANO_TESTE_CAMPO.md` para câmera e rede passivas, com hélices removidas em bancada energizada. Não implementar ou habilitar motor físico nesta etapa.

A fila depende de evidências e acessos, sem datas artificiais. Cada resultado futuro deve ser registrado com procedimento e arquivo de evidência.
