# AERO Studio

Visualizador de vídeo para o drone T6 no Windows. Reproduz capturas locais e recebe o fluxo JPEG em UDP 8080. Inclui seleção de câmera, fotografia, gravação MP4 e processamento visual local com OpenCV e YOLOX. [Guia do Studio](AERO-STUDIO.md)

## Instalação no Windows

Use Python 3.12 de 64 bits. No PowerShell, dentro do repositório:

```powershell
py -3.12 -m venv .aero-venv
& .\.aero-venv\Scripts\python.exe -m pip install -r requirements.txt
.\AERO-Studio.cmd
```

Para habilitar o YOLO local:

```powershell
New-Item -ItemType Directory -Force modelos | Out-Null
curl.exe -fLsS https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx -o modelos/yolox_tiny.onnx
curl.exe -fLsS https://raw.githubusercontent.com/pjreddie/darknet/master/data/coco.names -o modelos/coco.names
Get-FileHash modelos/yolox_tiny.onnx,modelos/coco.names
```

O SHA-256 publicado neste projeto para o modelo é `427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7`. O SHA-256 da lista de classes usada é `634a1132eb33f8091d60f2c346ababe8b905ae08387037aed883953b7329af84`.

## Capturas e bancada

Para vídeo ao vivo, copie `aero-rede.example.json` para `aero-rede.local.json` e preencha o SSID e o BSSID da sua unidade. O lançador usa a AX201, com notebook em `192.168.4.100/24` e T6 em `192.168.4.153`. Consulte o [roteiro de bancada](AERO-STUDIO.md#ao-vivo) antes de iniciar.

`capturar.ps1` registra tráfego com PktMon. `aero_bancada.py` extrai JPEGs e audita o canal de controle a partir de PCAP. Capturas, gravações e configurações da unidade ficam locais, fora do Git. A pasta `lab-usb` guarda o código experimental da bancada isolada para Android.

```powershell
& .\.aero-venv\Scripts\python.exe -m unittest -v
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\test_capturar.ps1
```

## Simulação de voo offline

`aero_voo.py` executa uma rota XYZ local com vento como aceleração externa e correção por
realimentação. É um modelo didático de ponto material, não uma previsão de voo real e não
se conecta a motores ou ao drone. Gere uma rota sintética com:

```sh
python aero_voo.py --output resultados/rota-simulada.json
```

O relatório marca `simulation_only`, registra a trajetória em metros e não representa
medições físicas. A validação automatizada roda com `python -m unittest -v`.

`aero_recon.py` oferece triangulação estéreo experimental para correspondências de
pixels e matrizes de projeção já calibradas. Não estima calibração nem encontra pontos;
as coordenadas só são métricas se a calibração incluir uma escala conhecida.
