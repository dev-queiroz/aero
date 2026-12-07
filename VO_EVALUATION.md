# Avaliação quantitativa experimental da odometria monocular

## Fonte e reprodução

Usei a sequência **TUM RGB-D Freiburg1 XYZ**, baixada diretamente da TUM em
`https://cvg.cit.tum.de/rgbd/dataset/freiburg1/rgbd_dataset_freiburg1_xyz.tgz`.
A [página oficial](https://cvg.cit.tum.de/data/datasets/rgbd-dataset) declara
**CC BY 4.0**, salvo indicação específica em um subconjunto, e pede citação de
Sturm et al., *A Benchmark for the Evaluation of RGB-D SLAM Systems*, IROS 2012.
Os dados não são incluídos no Git. A avaliação lê somente os **798 PNGs RGB**,
`rgb.txt` e `groundtruth.txt`; não usa profundidade nem comandos do drone.

Hashes SHA-256 da execução local:

| Arquivo | SHA-256 |
| --- | --- |
| `sequence.tgz` | `a0236d97b8c30cd93b653656d2b6c293ff7c982a4130ef2a1a8beecdb124ef98` |
| `rgb.txt` | `532884d60bef0c9a05e14bf311998883baf59a2fa47009d1021f2c7937bd69a3` |
| `groundtruth.txt` | `aac0319a6ef4e1cdf61e779d2152b95aa7e9f7b1749d6d18717b43ddabffede2` |

Para reproduzir, extraia o arquivo oficial em `resultados/datasets/tum-freiburg1-xyz/`
de forma que `rgb.txt`, `rgb/` e `groundtruth.txt` fiquem diretamente nessa pasta.
Depois execute com o ambiente Python do projeto:

```bash
./.aero-venv/bin/python aero_vo_eval.py \
  --dataset resultados/datasets/tum-freiburg1-xyz \
  --stride 10 --max-gt-offset 0.02 --min-baseline 0.01 \
  --output resultados/datasets/tum-freiburg1-xyz/vo-evaluation-stride10.json
```

O comando alternativo com `--stride 5` e saída
`vo-evaluation-stride5.json` mede a sensibilidade ao intervalo entre quadros.
Os relatórios JSON locais incluem parâmetros, hashes, versão do OpenCV, contagens,
erros agregados e registros de cada par. A semente do RANSAC é 7 e o OpenCV usa
uma thread. Latência depende do computador e da carga durante a execução.

## Método

Cada quadro é associado à pose de ground truth temporalmente mais próxima, com
desvio máximo de **20 ms**. Não há interpolação. Os pares selecionados têm
intervalo de 10 quadros (ou 5 no segundo ensaio), incluindo o último quadro.
O maior desvio observado entre quadro e ground truth foi **7,564 ms**.
O `VisualOdometry` existente aplica ORB, correspondência, matriz essencial por
RANSAC e `recoverPose`; pares rejeitados pelo próprio estimador não entram nas
distribuições de erro. Usamos intrínsecos ROS padrão, `fx=fy=525`, `cx=319.5`,
`cy=239.5`, distorção zero, conforme [recomendação da TUM para as imagens já
registradas](https://cvg.cit.tum.de/data/datasets/rgbd-dataset/file_formats).

O ground truth contém centro óptico e orientação da câmera no sistema global.
Convertemos as duas poses para a transformação relativa da câmera 1 à câmera 2.
Comparações: ângulo da rotação relativa e ângulo entre direções de translação,
em graus. A direção é omitida quando a distância de referência é menor que
**1 cm**. Essa distância é conhecida **apenas pelo ground truth**; não é uma
estimativa do algoritmo. Erro de trajetória absoluta (ATE), posição absoluta,
distância percorrida e erro métrico de translação **não são definidos** para o
estimador monocular atual, pois ele não recupera escala métrica.

## Resultados observados nesta bancada Linux

| Intervalo | Pares associados | VO válido | Rotação mediana / P90 | Direção mediana / P90 | Latência mediana / P90 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10 quadros | 80/80 | 71/80 | 1,497° / 6,705° (71) | 12,257° / 113,363° (70) | 29,209 / 33,768 ms |
| 5 quadros | 160/160 | 121/160 | 1,289° / 3,198° (121) | 16,273° / 113,663° (118) | 28,899 / 31,750 ms |

Os números entre parênteses são as contagens usadas em cada estatística. No
ensaio de 10 quadros, o erro angular de direção chegou a **147,791°**; no de
5 quadros, a **175,480°**. A taxa de pares válidos foi **88,75%** e **75,63%**,
respectivamente. Esses erros grandes impedem tratar a direção calculada como
guia confiável sem verificação adicional. A confiança interna do estimador mede
consistência entre correspondências, não substitui erro contra ground truth.
No ensaio de 10 quadros, **11 de 70** direções avaliadas erraram mais que 90°;
no de 5 quadros, **13 de 118**.

## Limitações

- Uma sequência interior com câmera portátil não representa voo, vento,
  vibração, rolling shutter ou exposição do drone.
- O limiar de 1 cm apenas evita a direção indeterminada de deslocamento quase
  nulo; ele não elimina todas as condições degeneradas nem as cenas planares.
- A associação temporal por vizinho mais próximo introduz erro de até 20 ms.
- Os valores de latência são do algoritmo de VO isolado, sem decodificação PNG,
  renderização da interface ou outras tarefas do sistema.
- A precisão indicada vale somente para pares aceitos na sequência e nos
  parâmetros descritos. A rejeição de pares é informada separadamente.

Próximos experimentos técnicos: medir outras sequências sob a mesma política,
calibrar confiança usando os erros observados, avaliar degenerescência de baixa
paralaxe e adicionar referência de escala somente quando houver fonte válida.
