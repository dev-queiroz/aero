# Fase 06 — confiabilidade perceptiva

Base: commit `a9c3c81`. Esta fase limita sugestões visuais a análise passiva/gravada e mantém qualquer movimento relativo em escala desconhecida sem referência externa. Não habilita comandos, motores, rede do host ou operação física.

## Odometria visual e datasets

`aero_vo_methods.py` compara Lucas–Kanade com fluxo forward/backward, ORB, AKAZE e SIFT; essential matrix/recoverPose estima direção relativa, enquanto homografia permanece registro de imagem sem alegação de translação. A estratégia adaptativa tenta LK primeiro e escala para descritores quando suporte/observabilidade são insuficientes. Ela rejeita baixa textura, baixa cobertura, geometrias degeneradas, rotação pura/ambígua e paralaxe insuficiente. Um limiar de paralaxe é normalizado por resolução e intervalo entre quadros, com referência em 640 px e 22 FPS.

O avaliador reamostra os timestamps do TUM antes de formar pares, associa poses de ground truth, e informa erro angular somente para pares com baseline real mínimo. `freiburg1_xyz` é o conjunto de ajuste; `freiburg1_desk` é reservado para avaliação separada. `freiburg1_rpy` é diagnóstico de rotação degenerada e não ajuste de limiar. Resultados de cada método incluem cobertura (aceitação) e erro angular nos aceitos; rejeição não apaga candidatos: erros direcionais candidatos também são registrados. Homografia é pontuada como registro e não participa do erro de direção.

Reproduzir (os dados são baixados pelo proprietário; diretório ignorado):

```sh
PYTHONPATH=/tmp/aero-cv410 .aero-venv/bin/python aero_vo_methods_eval.py \
  --dataset resultados/datasets/tum-freiburg1-xyz --camera-fps 22 --stride 5 \
  --split-role training --output resultados/phase06/vo-train.json
PYTHONPATH=/tmp/aero-cv410 .aero-venv/bin/python aero_vo_methods_eval.py \
  --dataset resultados/datasets/tum-freiburg1-desk --camera-fps 22 --stride 5 \
  --split-role held_out_evaluation --output resultados/phase06/vo-heldout.json
```

OpenCV instalado no ambiente principal não expõe AKAZE; o ambiente isolado `/tmp/aero-cv410` contém OpenCV-contrib 4.10 para incluir AKAZE sem alterar dependências do repositório. A calibração de TUM usada para comparação é aproximada por intrínsecos redimensionados para a imagem e deve ser tratada como limitação do ensaio. Ground truth fornece direção/rotação de referência, não uma medida de sucesso operacional.

## Câmera inferior e mapeamento

`aero_bottom_camera_eval.py --seed 23 --output resultados/phase06/bottom-camera-synthetic.json` projetou uma superfície plana com translação conhecida em 24 cenários: texturas detalhadas/baixa textura, 320×240/640×480, alturas 0,5/1/2 m e iluminação 0,5/1,0. O rastreador aceitou 12/24 (50%); todas as 12 observações sem textura foram recusadas. Nos aceitos o erro de posição mediano/P90 foi 0,0000016/0,0417 m. Em 320×240 P90 foi 0,0000030 m; 640×480 P90 0,0510 m. A altura de 0,5 m ampliou o erro P90 para 0,0528 m (movimento de 4 cm virou ~70 px e bordas/interpolação impactaram o fluxo); 1 m e 2 m ficaram abaixo de 0,000004 m. A fonte é inteiramente sintética, com pinhole nadir, altura/focal fornecidos, sem rotação, rolling shutter, distorção nem ruído de sensor; o “erro em metros” mede apenas fidelidade da transformação gerada. Rotação observável tem teste unitário com fluxo projetado, mas ainda não há métrica experimental de referência para ela ou câmera física.


A função `bottom_camera_displacement` remove fluxo rotacional somente quando uma rotação estimada e coordenada do ponto estão disponíveis. Converte fluxo para distância apenas com altura métrica conhecida; sem isso retorna unidade relativa. Marcadores de dimensão conhecida podem fornecer escala observável quando seus parâmetros forem realmente medidos. O mapa continua em escala arbitrária.

`RelocalizationConfirmer` requer confirmação temporal 2-de-3. O mapeador não corrige trajetória no primeiro candidato e mantém observações inválidas fora do mapa. `aero_relocalization_eval.py --seed 31 --trials-per-class 100 --output resultados/phase06/relocalization-synthetic-100.json` avaliou 100 cenas positivas (mesma textura sob pequenas translações e uma mudança de brilho) e 100 negativas independentes, três quadros por tentativa: FPR 0/100 (0%), FNR 0/100 (0%), detecção de candidato 300/300 quadros positivos (100%), mediana/P95 por tentativa 31,4/94,8 ms. É um teste sintético fácil de repetição, não cobre locais visualmente parecidos, occlusão, movimento de objetos nem condições T6; o caso de textura repetida continua explicitamente coberto por teste de ambiguidade e precisa de conjunto rotulado real/sintético mais difícil. Esses percentuais não devem ser projetados para ambientes físicos.

## Detector local

`aero_detection_eval.py` reporta precisão, recall, mAP50, mAP50:95, latência/FPS de inferência e RSS atual/pico, além do modelo/limiar e amostra. O manifesto de 20 imagens da validação Open Images V7 inclui pessoas, carros, cães e gatos (25 caixas); imagens listadas como CC BY 2.0 e anotações CC BY 4.0, com licença por imagem conferida; são somente 25 caixas anotadas. A amostra é pequena e não sustenta generalização. O score nativo é ranking não calibrado, não probabilidade. `TemporalDetectionTracker` usa associação IoU e confirmação 2-de-3 para persistência e tolera uma lacuna; não recalibra score nem mede tracking multiobjeto em ground truth.

Reprodução dos pesos gratuitos (rede necessária apenas se ainda não baixados): `python baixar_modelo_nanodet.py`. O download é explícito, confere tamanho e SHA-256, e grava em `modelos/` ignorado. A interface deixa a IA desligada por padrão; o modelo é carregado sob demanda. Profundidade, detecção e VO não são executados indiscriminadamente em todo quadro pela UI. `AsyncPerception` mantém filas limitadas e prioriza o quadro recente.

## Diagnóstico passivo no Windows

1. Remova as hélices; não conecte nem habilite o canal de motores. Inicie apenas o receptor de vídeo conhecido e explicitamente selecionado.
2. Grave cada fluxo/câmera por separado. O Control Center salva quadros JPEG originais, SHA-256, timestamps de captura quando fornecidos, sequência, mudança de câmera, resolução e lacunas. Ele não registra telemetria física inventada.
3. Imprima o tabuleiro/calibre cada câmera e guarde o perfil por identificador e resolução. Se não for seguro imprimir/calibrar, colete vídeo e adie a estimativa métrica.
4. Com o drone desligado, mova manualmente a bancada/plataforma por distâncias e direções marcadas. Registre referências em CSV: `start_frame,end_frame,dx_camera,dy_camera,dz_camera[,camera_id]`. Sem movimento manual conhecido não compare estimativa com distância.
5. Execute `python aero_visual_diagnostics.py --video <captura> --calibration <calibrations.json> --output <relatorio.json> [--references <referencias.csv>]` no Windows. Revise estimativas aceitas, razões de rejeição, erros angulares e hashes dos quadros. Sugestões são somente visuais e nunca transmitidas.
6. Aprove um perfil apenas após verificar estabilidade de timestamps/IDs de câmera e comparar vários movimentos/repetições. Não interpretar escala monocular como metros sem marcador/altura de referência.

O receptor T6, câmeras físicas, webcam e PowerShell não puderam ser exercitados nesta bancada Linux; isso é bloqueio de acesso físico/plataforma, não evidência de falha ou sucesso no T6.

## Resultados quantitativos

Os valores abaixo são resultados da execução local, não especificações do T6. Dataset/método, número de pares, fração aceita, erro dos aceitos, latência e CPU devem ser lidos em conjunto. Relatórios brutos sob `resultados/phase06/` são locais e ignorados pelo Git.

Avaliação padrão reproduzida em OpenCV 4.10-contrib isolado, CPU, Linux, `cv2.setNumThreads(1)`, limiar de rotação pura 1,05, reamostragem nominal 22 FPS, stride 5; `xyz` fornece 117 pares de ajuste e `desk` 90 pares separados. Uma inspeção diagnóstica adicional com limiar 0 (rotação pura desativada, não configuração operacional) elevou os aceitos de 86/117 para 94/117 no XYZ sem melhorar os erros angulares dos aceitos; os relatórios mantêm esse diagnóstico à parte. Aceitos/pares e P90 direcional (graus; somente aceitos):

| Método + Essential | Ajuste xyz | Avaliação desk | Latência mediana xyz / desk |
|---|---:|---:|---:|
| Lucas–Kanade | 82/117 (70,1%), P90 33,63° | 77/90 (85,6%), P90 33,74° | 34,4 / 37,8 ms |
| ORB | 71/117 (60,7%), P90 122,42° | 79/90 (87,8%), P90 61,03° | 44,8 / 45,5 ms |
| AKAZE | 76/117 (65,0%), P90 36,51° | 76/90 (84,4%), P90 29,97° | 111,1 / 100,2 ms |
| SIFT | 85/117 (72,6%), P90 22,91° | 77/90 (85,6%), P90 22,33° | 214,2 / 194,6 ms |
| Adaptativo (LK-first) | 86/117 (73,5%), P90 38,02° | 79/90 (87,8%), P90 37,03° | 31,4 / 36,3 ms |

P90 anterior na Fase 05 foi 117,17° (76/80 aceitos em `xyz`, pares stride 10 e protocolo anterior); o P90 cai para 38,02° na avaliação ajustada à cadência, mas não é comparação perfeitamente pareada porque mudou intervalo, stride e critério de paralaxe. O conjunto separado mantém P90 37,03° e tem uma estimativa aceita com erro de 101,80°. Métricas dos aceitos omitem erros dos rejeitados por definição, então os JSON também conservam erro direcional candidato quando existe ground truth. P90 de candidatos inclui rejeições com direção estimável: XYZ adaptive e desk adaptive devem ser comparados pelo arquivo de relatório.

SIFT oferece P90 menor nos dois conjuntos, mas 195–214 ms/par (4,7–5,1 pares/s) não acompanha 22 FPS em um núcleo. No ajuste padrão, LK-first aceitou 73,5%, P90 38,02°, 31,4 ms mediana/P95 59,2 ms; na avaliação desk aceitou 87,8%, P90 37,03°, máximo 101,80°, latência mediana/P95 36,3/80,8 ms; a latência de cauda depende de escalonamento eventual a descritores. A política presente prioriza suporte/cobertura e CPU, não minimiza diretamente o erro angular. Assim, o erro direcional extremo foi reduzido, não eliminado; resultados ainda não justificam navegação autônoma.

Essential matrix/RANSAC produziu estimativas direcionais. Homografia registrou os quadros, mas 0 pares foram classificados com translação observável; não se atribui erro angular. `freiburg1_rpy` em 27 pares stride 20 com limiar 1,05 marcou 1 caso rotação-pura/near-rotation, 7 registros homográficos ambíguos e aceitou 10 translações (37,0%); a sequência também tem deslocamento real, logo não mede falso-positivo em rotação pura isolada. Maior corpus permanece pendente. Relatórios JSON locais incluem cada par, intervalos, cobertura, parallax, motivo de rejeição, candidato angular, método e latência.

## Fontes e licenças

- TUM RGB-D: https://cvg.cit.tum.de/data/datasets/rgbd-dataset (subconjunto `freiburg1` com atribuição/licença conforme página do dataset).
- Open Images V7: https://storage.googleapis.com/openimages/web/factsfigures_v7.html e https://storage.googleapis.com/openimages/web/download_v7.html; imagens listadas como CC BY 2.0 e anotações CC BY 4.0, mas Google não garante o status por imagem: conferir licença/atribuição individual.
- NanoDet via OpenCV Zoo: https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_nanodet; licença/model README da pasta do modelo.
