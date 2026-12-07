# Assistente passivo da bancada Windows

`assistente_bancada_windows.ps1` reúne inventário de rede/câmeras e coleta de evidências. Ele só roda quando invocado pelo operador. Não muda adaptadores, DHCP, IP, gateway, DNS, métricas ou firewall; não abre sockets; não envia comandos ao T6; não aciona motores. O inventário pode conter MACs e endereços locais: mantenha o diretório de evidências privado antes de compartilhar.

## Diagnóstico somente leitura

No PowerShell, a partir da raiz do repositório:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\assistente_bancada_windows.ps1 -Modo Diagnostico
```

O modo chama `diagnosticar_rede_windows.ps1` sem `-ProbeInternet` e salva a saída em `resultados\bancada-windows\<data-hora>`. O diagnóstico consulta a configuração; não a corrige. Se for preciso registrar uma sondagem HTTPS, invoque o diagnóstico existente separadamente e de forma explícita.

## AERO Studio com mídia gravada

```powershell
.\assistente_bancada_windows.ps1 -Modo StudioGravado -Captura 'C:\caminho\para\captura'
```

A captura deve ser uma pasta previamente gravada no formato que o Studio já aceita (incluindo `quadros.csv` e as imagens). O assistente chama `AERO-Studio.cmd -Captura <pasta>`; não passa `-AoVivo`. Esta opção só revisa uma gravação local. O receptor ao vivo existente continua sujeito ao procedimento, supervisão e pré-condições em [AERO-STUDIO.md](AERO-STUDIO.md), e não faz parte deste assistente.

## Coleta de evidências

```powershell
.\assistente_bancada_windows.ps1 -Modo Coletar
```

Além do inventário e do diagnóstico de rede, o operador pode anexar arquivos existentes de screenshot, vídeo, tabuleiro de calibração e logs, e registrar observações. Os arquivos são copiados para a pasta da sessão; os originais não são alterados. O script não captura vídeo, não abre câmera e não calibra imagens. Use a rotina de calibração do AERO disponível na bancada e anexe imagens/parâmetros gerados. O inventário de câmeras é apenas identificação PnP, não prova que uma câmera transmite ou está calibrada.

Para escolher uma pasta de evidências explicitamente, use `-PastaEvidencias 'C:\evidencias\sessao'`. O script recusa diretório já preenchido para preservar evidências anteriores.

## Sequência passiva sugerida

1. Execute `Diagnostico` antes da sessão e guarde o JSON localmente.
2. Compare a conexão com a internet e os adaptadores com o estado esperado; encerre se algo estiver inesperado. Não aplique correções automáticas.
3. Identifique as câmeras sem iniciar transmissão. Para aquisição do T6, siga exclusivamente a seção **Ao vivo** de `AERO-STUDIO.md`, que documenta requisitos e limitações previamente validados. O assistente não inicia nem verifica esse fluxo.
4. Registre resolução, taxa de quadros observada, interrupções e identidade da lente por observação do operador; anexe screenshots e gravação por `Coletar`.
5. Calibre cada câmera separadamente na resolução de uso, guarde imagens do tabuleiro e parâmetros/erro de reprojeção, e anexe as evidências. Não interprete odometria monocular como posição absoluta nem deslocamento em pixels como escala métrica.
6. Ao concluir, rode `Diagnostico` novamente em uma pasta distinta e compare as evidências. Diferenças no inventário devem ser investigadas; não são corrigidas pelo script.

## Limitações e validação

O script foi criado e inspecionado no Linux da bancada; PowerShell, cmdlets PnP/NetAdapter e o lançador do Studio não puderam ser executados aqui. Antes do uso no Windows, valide a sintaxe com `Parser::ParseFile` e confira os arquivos coletados numa sessão sem drone. `StudioGravado` deve ser exercitado com uma gravação já existente. Nenhum resultado de câmera real, rede Windows, calibração ou hardware é afirmado por este assistente.
