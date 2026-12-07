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
