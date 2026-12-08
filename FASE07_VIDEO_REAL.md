# Fase 07 — Estabilização do vídeo real T6

## Captura guiada de objeto e piso (2026-12-08, após a janela longa)

Com o proprietário presente, o T6 parado e sem hélices, a câmera atribuída à face inferior foi apontada ao piso: em 21,0 s chegaram 315 quadros 240×320 (**15,38 FPS**), intervalo mediano 65,86 ms e nenhum JPEG inválido. NanoDet levou mediana de 17,17 ms por inferência amostrada. Sobre ladrilhos escuros e calçados, alternou entre “person”, “bed” e “dog”; o rastreador gerou IDs inconsistentes. Isso é evidência de falso positivo/instabilidade naquela cena, não reconhecimento validado. AprilTag 36h11 não foi detectado nos 8 quadros amostrados.

A face frontal foi capturada por 22,0 s após a troca segura de câmera: 475 quadros 640×480 (**21,52 FPS**), intervalo mediano 45,36 ms, zero JPEG inválido e 8 substituições da fila de quadro mais recente. NanoDet teve 20,27 ms de mediana em 47 inferências amostradas. O enquadramento inicial mostrava telefone parcialmente cortado, suporte, cabo e tecido; os rótulos oscilaram entre “train”, “tvmonitor”, “laptop” e “person”. Após reenquadrar, a captura de 8 s mostrou claramente um caderno. Em 21 s adicionais (384 quadros), NanoDet foi amostrado 64 vezes: apenas **1/64** saídas continha a classe “book” (score 0,363); nas demais houve rótulos ausentes ou incompatíveis (“umbrella”, “bottle”, “person”, “bus”, entre outros). Nenhum track “book” persistiu. AprilTag 36h11: zero IDs em 12 amostras no primeiro enquadramento e em 32 amostras na captura do caderno. Imagens privadas em `resultados/t6-real/2026-12-08-{floor-last,front-last,front-notebook,front-notebook-last}.jpg`.

**Classificação:** vídeo real nas duas câmeras **VALIDADO FISICAMENTE**; NanoDet/AprilTag executados sobre frames T6 **VALIDADO COM DADOS REAIS**, mas reconhecimento/rastreamento do caderno **PARCIALMENTE FUNCIONAL** e reprovado quanto à consistência observável. Nenhum marcador detectado. Nenhum comando de motor/voo foi enviado.

Regressão final desta sessão: 143/144 passaram; uma falha reproduziu isoladamente em teste de visibilidade Tk do botão de replay (`winfo_ismapped()` falso). O estado da cadeia de widgets reportou não mapeado durante o teste X11; permanece pendente investigar a condição do ambiente/display. `git diff --check` passou; a lista ADB reverse ficou vazia após fechar a ponte.

## Captura guiada de objeto e piso (2026-12-08, após a janela longa)

Com o proprietário presente, o T6 parado e sem hélices, a câmera atribuída à face inferior foi apontada ao piso: em 21,0 s chegaram 315 quadros 240×320 (**15,38 FPS**), intervalo mediano 65,86 ms e nenhum JPEG inválido. NanoDet levou mediana de 17,17 ms por inferência amostrada. Sobre ladrilhos escuros e calçados, alternou entre “person”, “bed” e “dog”; o rastreador gerou IDs inconsistentes. Isso é evidência de falso positivo/instabilidade naquela cena, não reconhecimento validado. AprilTag 36h11 não foi detectado nos 8 quadros amostrados.

A face frontal foi capturada por 22,0 s após a troca segura de câmera: 475 quadros 640×480 (**21,52 FPS**), intervalo mediano 45,36 ms, zero JPEG inválido e 8 substituições da fila de quadro mais recente. NanoDet teve 20,27 ms de mediana em 47 inferências amostradas. O enquadramento mostrou telefone parcialmente cortado, suporte, cabo e tecido; os rótulos oscilaram entre “train”, “tvmonitor”, “laptop” e “person”, sem confirmação de objeto. AprilTag 36h11: zero IDs em 12 amostras. Imagens de evidência em `resultados/t6-real/2026-12-08-floor-last.jpg` e `2026-12-08-front-last.jpg` são privadas/ignoradas pelo Git.

**Classificação:** vídeo real nas duas câmeras **VALIDADO FISICAMENTE**; caminho NanoDet/AprilTag executado com frames T6 **VALIDADO COM DADOS REAIS**, mas reconhecimento e rastreamento são **PARCIALMENTE FUNCIONAIS**, sem acurácia validada e com falsos positivos nesta cena. A frontal não incluiu objeto conhecido ou marcador claramente visível; nova captura está pendente após ajuste do enquadramento. Nenhum comando de motor/voo foi enviado.

## Sessão de bancada 2026-12-08

Base: `6309de3`. ADB USB reconheceu o telefone autorizado; a rota Wi-Fi do Android alcançou T6 `192.168.4.153`. Ethernet Linux permaneceu ativa em `enp5s0` (`192.168.0.7/24`). A ponte iniciou e encerrou sessões repetidas; a última encerrou com `Bw` e o mapeamento ADB reverse foi removido. Nenhum comando de motor/voo foi enviado.

- A sessão direta de 20 s recebeu 397 JPEGs válidos 640×480: 19,78 FPS, intervalo mediano/P95 45,29/54,65 ms, 0 JPEG inválido, 0 substituição de fila; maior datagrama 1.480 bytes. Processo coletor: pico RSS 91,3 MB. Essa sessão verificou conexão inicial; as métricas longas abaixo são mais representativas.
- Dez alternâncias consecutivas foram confirmadas pela dimensão oposta: **10/10**, recuperação **0,542–0,900 s**. Um aviso `Corrupt JPEG data: ... extraneous bytes` apareceu uma vez durante a sequência; OpenCV ainda produziu um quadro e o contador de JPEG inválido ficou em zero. A causa não está isolada, portanto o aviso permanece pendente.
- Perfil 640×480 por 60,02 s: **1.327 quadros recebidos (22,09 FPS)**, gap mediano/P95 **45,20/49,95 ms**, 0 JPEG inválido, luminância amostrada 79,18/255 e mediana de 348 pontos ORB. Perfil 240×320 por 60,01 s: **914 quadros (15,21 FPS)**, gap mediano/P95 **65,29/110,8 ms**, 0 JPEG inválido, luminância 42,69 e mediana de 29 pontos ORB. Os perfis ainda não foram associados às lentes por obstrução visual controlada.
- Os dois MP4 foram gravados usando timestamps monotônicos de chegada, preenchimento de intervalos a 20 FPS nominais e decodificação integral após fechar: **1.201 quadros cada, 60,05 s cada**. Isto é gravação temporal normalizada do computador; não é FPS nativo do T6. CPU do coletor: **14,38% de um núcleo** no perfil 640×480 e **3,09%** no 240×320. Pico RSS do processo nas duas janelas: **123,3 MB**. O contador global da fila latest-frame aumentou 11 vezes no ensaio combinado; esse valor não mede perda UDP.
- Nos logs dos dois perfis, 2.255 payloads começaram com SOI; o primeiro byte do cabeçalho avançou sem saltos entre esses inícios, com wrap 8-bit. É um contador candidato de quadro, não uma taxa de perda: a semântica não foi validada contra captura da variante exata nem permite detectar datagramas interiores perdidos. Tampouco há timestamp de captura confiável para latência óptica fim a fim. Os tempos acima são intervalos de chegada no receptor Linux.
- Pesquisa pública achou uma unidade semelhante `WIFI_8K_Wf48702` em `192.168.4.153`, com relato de controle UDP/8090. O SSID observado neste aparelho é `WIFI_8K_Wd85603`; o sufixo é diferente e outro projeto público diverge sobre checksum/flags. Isso não caracteriza o controle desta unidade: não foram enviados nem testados pacotes a UDP/8090. Referências: [relato WiFi_8K reverse-engineered](https://github.com/popolony2k/maritaca-e88-controller/blob/main/CLAUDE.md) e [implementação E88/WiFi_CAM](https://github.com/Myplestory/E88_Wifi_cam_drone_control).
- Control Center foi aberto no X11 1920×1080 e mostrou vídeo T6 por Android USB, com o rótulo “VÍDEO REAL · SEM TELEMETRIA DE VOO”. Screenshot local/ignorado: `resultados/control-center/2026-12-08-control-center-live-t6.png`. Não foi publicado porque contém imagem privada do ambiente. A interface substitui a imagem por “T6 VIDEO SEM SINAL” quando não chega quadro por 2 s.
- Em um quadro real de 640×480: YOLOX retornou 0 caixas (135,42 ms), NanoDet 0 caixas (24,87 ms) e AprilTag 36h11 0 marcadores (1,48 ms). Uma captura física anterior sem objeto anotado produziu duas caixas NanoDet “laptop”, um provável falso positivo. A cena não tinha ground truth de objeto/marcador; não é validação de precisão.
- Evidência privada em `resultados/t6-real/`: JSONs de métricas, JPEGs reais e `*-clocked.mp4`. Medições não incluem os quadros privados em Git.

### Estado de aceitação após a sessão

- **VALIDADO FISICAMENTE:** conexão Android USB→T6 UDP/8080; recepção sustentada de 60 s nos dois perfis de resolução; alternância em dez trocas; reinício de várias sessões; encerramento com `Bw`; gravação MP4 temporalmente normalizada e decodificada.
- **VALIDADO COM DADOS REAIS:** ingestão do quadro no Control Center, desempenho do receptor/gravador e execução de YOLOX, NanoDet e AprilTag em imagens do T6.
- **PARCIALMENTE FUNCIONAL:** percepção; os quadros não tinham objetos conhecidos nem fiducial, e NanoDet emitiu falso positivo em captura anterior.
- **BLOQUEADO:** identificação física das lentes, telemetria interna, latência de captura, perda de datagramas com semântica comprovada e protocolo de controle/motores. Nenhum motor foi acionado.

Data da bancada: 2026-12-07. Base: `ae56d56`. Ensaios somente de vídeo; quatro hélices removidas. O canal de voo permaneceu bloqueado. Ethernet do Linux, firewall e firmware não foram alterados.

## Diagnóstico e correções

- A origem da interrupção após reiniciar o relay foi localizada no Android: `DatagramSocket.send()` tentou realizar bind implícito após a associação do socket à rede Wi-Fi e registrou `SocketException: already bound` ao enviar `Bv`. O auxiliar também podia reutilizar uma `BridgeActivity` antiga ao iniciar outra sessão.
- O socket agora recebe bind local explícito em porta efêmera antes de `Network.bindSocket()`. A nova sessão aplica `am force-stop` somente ao app auxiliar AERO antes de configurar o ADB reverse; não toca no app do fabricante, Wi-Fi global ou rotas do aparelho.
- O Android registra contadores agregados de datagramas/bytes, tamanho máximo e tempo máximo de encaminhamento por janela de 5 s. O Linux conta bytes TCP, datagramas/bytes UDP reconstituídos, quadros JPEG válidos/inválidos e substituições na fila latest-frame. Imagens não são escritas no log.
- O Control Center agora consulta e desenha a câmera em loop Tk leve separado do ciclo de telemetria/cena de 80 ms. A fila continua limitada ao quadro mais recente. A alteração evita que o redesenho do cockpit imponha o limite de 12,5 atualizações/s ao vídeo.

## Resultados físicos observados

- Câmera 240×320 (matriz OpenCV H×W 320×240): **918 quadros em 60,03 s = 15,29 FPS**; P95 entre chegadas 119,7 ms. Sem JPEG inválido e sem acúmulo visível. A cadência é compatível com a referência anterior de aproximadamente 15 FPS, com jitter medido.
- Câmera 640×480 (H×W 480×640): **1.326 quadros em 60,01 s = 22,10 FPS**; P95 entre chegadas 58,6 ms, próxima da referência anterior de aproximadamente 22 FPS.
- Na janela principal, os totais cumulativos de UDP observados no Android e no Linux diferiram por no máximo um datagrama durante a leitura simultânea (9.071 vs. 9.070); esse datagrama estava em trânsito entre snapshots. Nenhum quadro JPEG foi rejeitado. Maior datagrama observado: 1.480 bytes. O máximo medido para encaminhar um datagrama por TCP foi 4 ms. Isso localiza o problema reproduzido no ciclo de bind/reconexão Android, e não numa fila crescente ou fragmentador TCP/Linux.
- **10/10 trocas consecutivas** foram aprovadas somente após receber uma imagem com a dimensão oposta esperada. Recuperação: **0,53–0,83 s**. Um ensaio rápido inicial consumiu quadros ainda na fila e foi descartado como evidência; o ensaio válido drenou a fila e exigiu a resolução-alvo.
- Control Center real: **243 atualizações de quadro**, janela de aproximadamente 13 s; gravação pela própria estação: **133 quadros**, 640×480, média codificada **18,8 FPS** em 7,07 s, arquivo MP4V de 1.939.420 bytes, 133 quadros correspondentes no sidecar e fonte `T6_ANDROID_USB`. Releitura do MP4 decodificou os 133 quadros. A fonte reportou 22,23 FPS e gap P95 54,9 ms nesse ensaio. A janela teve cerca de 10 atualizações/s do ciclo pesado de telemetria; a câmera é renderizada pelo timer separado.
- Gravador de ponte direta adicional: **223 quadros recebidos** em 10 s, MP4 640×480/20 FPS com 223 quadros decodificados e nenhum descarte no worker. Esse arquivo é uma evidência local, não foi incluído no Git.
- Reconexão após encerrar a sessão, relançar o app e reabrir o ADB reverse foi exercitada pela gravação integrada e pelas 10 mudanças. O app termina com `Bw`, fecha sockets e remove o reverse; na sessão seguinte obtém o primeiro quadro novamente.
- A repetição pós-correção das duas janelas longas foi abortada ao o proprietário informar que a bateria estava descarregando. No encerramento não havia serviço AERO ativo nem ADB reverse; o Android já não apresentava rota para `192.168.4.153`. Não foram feitas novas solicitações ao T6 depois desse aviso. As janelas 60 s acima são do primeiro relay instrumentado; a build com bind explícito foi validada depois por 10 alternâncias e pela integração/MP4 do Control Center.

## Visão em imagens reais e limites

As capturas disponíveis não são adequadas para medir qualidade perceptiva: quadro principal analisado tinha luminância média **6,75/255**, desvio padrão 8,10 e **0 keypoints ORB**; dois quadros reais da câmera inferior tinham médias 1,29/0,81, desvios 0,86/0,72 e 0 keypoints ORB. Portanto, NanoDet CPU foi executado no quadro principal apenas como verificação de caminho (31,69 ms, 0 detecções), e não como avaliação de precisão/recall. Lucas–Kanade sobre o par inferior teve 300 pontos propostos, 0 inliers, confiança 0 e estimativa rejeitada. O detector ArUco/AprilTag estava disponível, mas encontrou 0 marcadores porque não havia fiducial visível. Não se infere movimento, escala, altitude, distância ou qualidade física a partir desses quadros. Nova validação perceptiva depende de iluminação adequada, textura visível e marcador físico conhecido no campo de visão.

## Evidências locais ignoradas pelo Git

- `resultados/studio/t6-video-stability.jsonl`: stream por 120 s e contadores de chegada Linux.
- `resultados/studio/t6-camera-switches.jsonl`: solicitações e respostas das trocas.
- `resultados/studio/t6-recording.jsonl` e `t6-real-bridge-recording.mp4`/sidecar: gravação via fonte direta.
- `resultados/studio/control-center-live.jsonl` e `resultados/control-center/replay-1796683039542627952.mp4`/sidecar + diretório `_frames`: execução/MP4 da interface integrada.
- Logs `AERO-VIDEO-BRIDGE` do Android: contadores da janela UDP e encaminhamento.

Os arquivos de mídia não são versionados para evitar publicar imagens físicas do ambiente. O relatório e os códigos de teste estão no Git.

## Limitações e fila

1. Repetir visão computacional com cena bem iluminada e com textura; incluir um ArUco/AprilTag impresso de dimensão medida. As imagens atuais permitem apenas validar rejeição de baixa confiança.
2. Medir registro simultâneo dos timestamps de captura do T6 e recepção fim a fim; o firmware/protocolo observado não forneceu timestamp de captura confiável. As latências reportadas aqui são intervalos de chegada e tempo de encaminhamento, não latência óptica fim a fim.
3. Identificar fisicamente qual resolução corresponde a cada lente; “principal/inferior” segue a atribuição operacional da bancada, baseada na seleção observada, ainda sem validação visual sob boa iluminação.
4. A ponte continua restrita a vídeo; nenhuma conexão ou ensaio de controle de voo foi realizado.
