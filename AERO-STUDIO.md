# AERO Studio

O Studio abre no Windows com `AERO-Studio.cmd`. **Abrir captura** aceita uma pasta `bancada\recepcao` com `quadros.csv` e as pastas de JPEG do AERO. A janela trabalha com o quadro mais recente para evitar acumular atraso. Os indicadores são resolução decodificada, FPS recebido e p95 do intervalo entre quadros. Fotos e MP4 são salvos em `resultados/studio/`.

## Ao vivo

Com o T6 fixo na bancada, quatro hélices removidas, supervisão presencial e WiFi_CAM fechado, execute a partir da pasta do projeto:

```powershell
.\AERO-Studio.cmd -AoVivo -SemHelices
```

O Windows pede elevação para criar regras temporárias. O lançador confirma AX201, SSID, BSSID, IP de origem, rota direta e as regras efetivas antes do envio. Bloqueia TCP e UDP exceto 8080 para o T6 durante o uso. **Iniciar vídeo** envia `Bv` e abre uma janela de até 90 s. A reconexão opcional só tenta uma vez após interrupção de um fluxo já estabelecido. A seleção usa `By` com confirmação pela resolução e intervalo mínimo entre solicitações. O Studio não contém emissor de comandos de voo. **Parar** fecha o receptor e a gravação; desligue fisicamente o T6 se ele continuar transmitindo. As regras temporárias são removidas ao fechar o Studio.

## Lentes, gravação e visão

- **Identificação física:** cubra uma lente por vez sem mover o T6 e observe qual fonte muda. Escolha *Frontal* ou *Inferior* e clique **Identificar lente atual**. O mapeamento é salvo em `studio-lentes.json`, com o nome escolhido pelo operador. As resoluções observadas nesta unidade foram 640×480 e 240×320.
- **Foto / MP4:** a saída usa a imagem exibida, incluindo efeitos selecionados. O MP4 usa MP4V a 20 quadros/s e ajusta a sequência ao tempo dos quadros recebidos. Se a resolução muda ou a recepção sofre uma interrupção longa, o arquivo é fechado. Comece outro MP4 para a fonte seguinte.
- **YOLO local:** YOLOX-Tiny ONNX com OpenCV DNN, classe e confiança. O processamento roda em segundo plano e os IDs são atribuídos pela sobreposição entre detecções sucessivas da mesma classe. IDs podem trocar depois de oclusão ou cruzamento. Nenhum dado de imagem é enviado a serviços externos.
- **Estabilizar:** suavização de movimento em imagem com fluxo óptico e transformação afim, sem atuar no drone. O resultado depende de iluminação e pontos rastreáveis.

## Evidência

O modelo vem da distribuição oficial YOLOX, SHA-256 `427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7`. OpenCV 5.1.0.95 e NumPy 2.5.5 foram instalados no ambiente AERO existente. O Studio foi exercitado com JPEGs reais gravados do T6 em 640×480. A interface processou os quadros, gravou e reabriu MP4 e salvou foto. Detecção e rastreamento foram verificados também em imagens de referência. A primeira sessão ao vivo da interface e o mapeamento físico das lentes seguem sem validação. [YOLOX](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) · [Evidências de validação](resultados/studio-validacao/)

## Control Center: fontes integradas

O Control Center aceita vídeo local, uma pasta extraída pelo caminho PCAP do Studio (`quadros.csv` e JPEGs), uma webcam local escolhida pelo índice, a câmera sintética e, no Windows, o receptor ao vivo do Studio. Replay de PCAP mantém os timestamps relativos e não envia pacotes. Webcam e vídeo T6 usam uma fila de quadro mais recente em worker separado. O processamento é local; vídeo recebido não cria telemetria física.

Para integrar o receptor ao vivo, inicie a sessão supervisionada pelo procedimento acima. No Studio, use **Parar** para fechar o receptor do Studio, mantendo a janela e o launcher da sessão abertos para conservar a guarda ativa. No Control Center, selecione o JSON `sessao-*.json` em `resultados/studio/` e confirme a solicitação. O Control Center reutiliza `Source.live` e `guard_live`: `Bv` inicia o serviço e `By` pode trocar o perfil validado de câmera, ambos em UDP/8080. As regras da sessão bloqueiam UDP/8090 e TCP para o endereço do T6. Não há interface ou adaptador de comando de voo no Control Center. Fechar o Studio encerra a sessão e retira suas regras temporárias; encerre também o receptor do Control Center antes disso.

Esta ponte foi testada por importação, contratos de fila, validação da sessão e recusa no Linux. Não foi testada em Windows, AX201 ou T6 nesta bancada; a validade das regras de sessão ao iniciar uma segunda aplicação não foi confirmada em campo. Não inicie duas recepções simultâneas.

### Android por ADB USB no Linux

O Control Center oferece **Abrir tela WiFi_CAM via Android USB** para um Android explicitamente selecionado por serial ADB. A fonte executa somente `adb exec-out screencap -p`: não toca na tela, não encaminha UDP, não altera rádios/rotas e não envia comandos ao T6. O resultado é uma captura da tela inteira do Android; não é o fluxo bruto da câmera, portanto a resolução, FPS e latência medidos pertencem à captura USB/tela, não ao vídeo da câmera. O rótulo no painel e o manifesto de gravação preservam essa distinção.

Na bancada Linux, com a tela inicial do Android, 4 quadros em 7 s produziram 1080×2400, **0,58 captura/s**, intervalo P95 **1719,5 ms** e ida/volta ADB+PNG mediana/P95 **1701,1/1703,1 ms**. Isso permite apenas inspeção muito lenta de tela; não serve para fluxo óptico ou navegação. O teste ocorreu antes de abrir a visualização WiFi_CAM, então não é uma medição de câmera nem prova de recepção do vídeo do T6. Para o fluxo bruto ao vivo, use o procedimento Windows/AX201 acima; o ADB USB sozinho não cria uma interface de rede Linux para os datagramas UDP do T6.
