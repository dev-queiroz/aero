# Protocolo de validação de campo (sem voo nesta fase)

Este roteiro prepara verificações posteriores. Nenhum teste de hardware foi executado nesta bancada. O AERO Control Center não habilita saída de motor; não conecte uma implementação experimental a ESCs ou ao drone.

## Evidências e critérios

1. **Identidade e segurança:** registre modelo/firmware, versão do repositório, ambiente e bateria. Remova hélices para qualquer teste de bancada energizado. Aprovação: motores fisicamente incapazes de girar durante testes de câmera/rede; se isso não puder ser garantido, não energize.
2. **Rede Windows:** rode `diagnosticar_rede_windows.ps1` antes de qualquer captura e guarde a saída. Confirme internet, adaptadores, endereços, rotas e DNS antes/depois. Não rode Aplicar para a sessão de captura; qualquer mudança planejada requer snapshot e restauração explícitos com `restaurar_rede_windows.ps1 -Snapshot <arquivo>`. Aprovação: rota de internet e DNS preservados e snapshot legível.
3. **Vídeo sem controle:** importe arquivo gravado, valide timestamps, resolução, câmeras e gravação local. Para transmissão, valide primeiro o caminho receive-only já documentado em `AERO-STUDIO.md`; registre pacotes e compare a configuração de rede antes/depois. Aprovação: vídeo estável, arquivo reproduzível e ausência de tráfego de controle originado pelo AERO.
4. **Calibração visual:** obtenha tabuleiro/chessboard e capture posições variadas, foco e iluminação; guarde parâmetros intrínsecos, distorção, resolução e reprojeção. Aprovação: calibração reproduzível na resolução usada; descarte estimativas em baixa confiança.
5. **Comparação de pose:** grave sequência estática e movimento manual de câmera sem ligar motores. Compare direção relativa com movimentos conhecidos e registre casos de falha. A saída monocular não deve ser comparada como metros sem escala externa; use fiducial/depth/medida externa para a escala.
6. **Parada segura:** durante ensaios exclusivamente simulados, provoque interrupção, perda de pacotes e ausência do processo. Aprovação: execução simulada para e registra a causa. Não interprete isso como certificação de failsafe físico.

Registre os resultados em `PROJECT_STATE.md` com dados, comando, arquivo de evidência, critério esperado e resultado observado. Não declare teste de voo até que autorização, local e procedimentos adequados existam.

## Sessão seguinte: protocolo passivo das câmeras reais

Este protocolo ainda **não foi executado**. Priorize material já gravado e cabos/portas existentes; nenhuma etapa exige compra, troca de rede do computador ou motor ativo.

1. **Preparação:** anote modelo/firmware, número de série em registro privado, resolução/FPS declarados, commit do AERO e fonte de alimentação. Remova hélices antes de energizar em bancada. Mantenha o Control Center em modo simulado e o caminho de recepção existente em modo somente leitura. Critério: nenhum comando de motor/controle emitido pelo processo AERO; se a desativação física dos motores não estiver garantida, trabalhe somente com arquivos já gravados.
2. **Arquivos de referência:** copie um clipe curto frontal e um inferior já registrados, preservando o original e anotando hash SHA-256, duração, codec, resolução, FPS e timestamps. Não reencode antes da análise. Critério: ambos abrem localmente, possuem quadros decodificáveis e relógios monotônicos, ou a ausência desses campos fica explicitamente registrada.
3. **Recepção passiva opcional:** somente quando o hardware permitir recepção sem associação/controle do drone, capture pacotes com os utilitários receive-only existentes. Guarde PCAP e snapshot de rede antes/depois no Windows; compare DNS, DHCP, gateway, métricas e acesso à internet. Critério: configuração de rede preservada, ausência de tráfego de comando originado pelo AERO e arquivo reproduzível. Se precisar de mudança de rede, interrompa esta etapa e use somente arquivos.
4. **Qualidade óptica:** grave ou selecione trechos com câmera estática, translação manual lenta, rotação manual lenta, textura baixa e variação de iluminação. Anote quadros perdidos, borramento, exposição, rolling shutter visível e campo de visão. Critério: relatório separado por câmera, sem usar o movimento do drone como verdade de terreno.
5. **Calibração:** capture múltiplas posições do tabuleiro na resolução usada, salve imagens brutas e parâmetros intrínsecos/distorção com erro de reprojeção. Rejeite imagens sem cantos confiáveis. Critério: parâmetros e erro reproduzíveis; não aplique calibração de uma resolução à outra sem transformação documentada.
6. **Pipeline offline:** rode estabilização, fluxo óptico, ORB/RANSAC e detecção CPU nos clipes copiados. Registre taxa de aceitação/rejeição, FPS, latência, uso de CPU/RAM e exemplos de falha. Critério: fonte marcada `RECORDED`; baixa confiança causa rejeição da pose; monocular reporta apenas movimento relativo sem metros ou posição absoluta.
7. **Encerramento:** arquive hash, parâmetros, versões, logs e observações esperadas/observadas em `resultados/` e resuma em `PROJECT_STATE.md`. Se houver divergência entre câmeras ou temporização desconhecida, mantenha essa pendência aberta para a sessão seguinte.
