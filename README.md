# Desktop Remote Play

> **v0.2 preview (protocol 2):** update Host and Client together; existing paired credentials are retained. Double-click either EXE to open its launcher, or use the CLI. Playback automatically reconnects on transient failures and keeps its window open. Default 720p60/10 Mbps; choose --size, --fps and --mbps in play. Ctrl+Alt+M toggles relative mouse, Ctrl+Alt+F fullscreen, Ctrl+Alt+S overlay, Ctrl+F12 closes playback. Logs are in the host/client data directories. Hardware capture and encoder acceleration are not yet validated. Use Tailscale rather than public exposure.

Transmita a janela de um aplicativo Windows para outro computador na mesma
rede e controle-o com teclado e mouse. **Host** é o PC que executa o
aplicativo; **Client** é o PC que recebe o vídeo e envia os comandos.

> **Pré-release v0.1.6:** os executáveis foram gerados e abriram nos testes
> automatizados em Windows. A transmissão com um aplicativo real ainda não
> foi validada. Consulte as [limitações](docs/limitations.md).

## Requisitos

- Windows 10/11 x64 nos dois PCs, conectados à mesma rede local.
- Uma janela visível do aplicativo no PC host. Para receber comandos, ela
  precisa estar em primeiro plano no host.
- **FFmpeg nos dois PCs**, com `gdigrab` e `libx264`; `ffmpeg.exe` precisa
  estar no `PATH`. Os EXEs incluem Python e as bibliotecas do projeto, mas
  não incluem FFmpeg.

Após instalar FFmpeg, abra um **novo** PowerShell e confira:

```powershell
ffmpeg -version
ffmpeg -hide_banner -devices | Select-String gdigrab
ffmpeg -hide_banner -encoders | Select-String libx264
```

Se os comandos falharem, corrija o `PATH` antes de prosseguir. Ao usar os
EXEs, não é necessário instalar Python.

## 1. Baixe e extraia

Baixe `DesktopRemotePlay-Windows-x64.zip` nos **Assets** do
[release v0.1.6](https://github.com/joelturelatompsen-sys/desktop-remote-play/releases/tag/v0.1.6)
e extraia a pasta nos dois computadores.

| Arquivo | Para que serve |
| --- | --- |
| `DesktopRemotePlayHost.exe` | Configura o aplicativo permitido e inicia o servidor no host. |
| `DesktopRemotePlayClient.exe` | Pareia, mostra o vídeo e envia comandos no cliente. |
| `README-WINDOWS.md` | Guia resumido incluído no pacote. |
| `SHA256SUMS.txt` | Hashes SHA-256 dos dois EXEs. |

Os executáveis não são assinados digitalmente e não há instalador. Em cada
PC, abra a pasta extraída no Explorador de Arquivos, digite `powershell` na
barra de endereço e pressione Enter. Os comandos abaixo começam com `.\`
para executar o arquivo da pasta atual.

## 2. Configure e inicie o host

No PC host, execute `ipconfig` para descobrir o IPv4 da sua conexão Ethernet
ou Wi-Fi. No exemplo usamos `192.168.1.20`. Substitua o caminho abaixo pelo
caminho completo do **aplicativo que deseja transmitir**:

```powershell
.\DesktopRemotePlayHost.exe configure --exe "C:\Apps\MeuAplicativo\MeuAplicativo.exe"
.\DesktopRemotePlayHost.exe serve --bind 192.168.1.20 --pair
```

O primeiro comando autoriza **apenas esse executável**. O segundo inicia o
servidor na porta TCP `47990`. **Deixe o terminal do host aberto.** Ele
mostrará o `SHA-256 fingerprint` do certificado e um PIN temporário de seis
dígitos, válido por cinco minutos e para um único pareamento. Copie os dados
do próprio terminal do host; preserve zeros iniciais do PIN.

### Se o aplicativo usa um launcher

Se o launcher **tem a janela que você quer transmitir**, basta apontar
`--exe` para o launcher. Se ele abre **outro processo com a janela do jogo**,
informe também o `.exe` desse processo:

```powershell
.\DesktopRemotePlayHost.exe configure --exe "C:\Jogos\Launcher\Launcher.exe" --capture-exe "C:\Jogos\Game\Game.exe"
.\DesktopRemotePlayHost.exe serve --bind 192.168.1.20 --pair
```

O host inicia apenas `Launcher.exe`; ele procura a janela de `Game.exe`
(ou usa o jogo se já estiver aberto) e envia os comandos para esse processo.
O caminho de `--capture-exe` precisa existir e ter a extensão `.exe`. Sem
essa opção, o host captura apenas a janela do executável em `--exe`, então
**não acompanha automaticamente um jogo aberto em outro processo**. Se o
launcher exigir clicar em **Jogar** antes de abrir o jogo, faça esse passo
no PC host; nesta versão o cliente só recebe vídeo depois que a janela do
processo configurado aparece, com até 30 segundos de espera.

Quando o Firewall do Windows perguntar, permita acesso apenas em **redes
privadas**. Sem `--bind`, o host escuta em `127.0.0.1` e outro PC não consegue
conectar. Não encaminhe a porta `47990` diretamente para a internet.

### Acesso remoto por IPv6

Se o provedor usa CGNAT no IPv4, o host pode escutar em um endereço IPv6
global do próprio PC. O cliente remoto também precisa de IPv6, e o firewall
IPv6 do modem e do Windows deve permitir conexões TCP de entrada na porta
`47990` para o PC host. Use um endereço global estável do PC (`2804:...`),
não o IPv6 WAN do modem, o temporário ou o endereço local `fe80::`.

No host:

```powershell
.\DesktopRemotePlayHost.exe serve --bind IPV6_GLOBAL_DO_HOST --pair
```

No cliente, em outra rede com IPv6:

```powershell
.\DesktopRemotePlayClient.exe probe --host IPV6_GLOBAL_DO_HOST --fingerprint COLE_AQUI_OS_64_CARACTERES_HEX
.\DesktopRemotePlayClient.exe pair --host IPV6_GLOBAL_DO_HOST --fingerprint COLE_AQUI_OS_64_CARACTERES_HEX --pin PIN_ATUAL
.\DesktopRemotePlayClient.exe play --host IPV6_GLOBAL_DO_HOST
```

Se o prefixo IPv6 mudar, atualize o endereço no host e pareie o cliente
novamente para o novo endereço. O teste local não confirma que o modem aceita
conexões IPv6 de entrada; teste o `probe` a partir de outra rede.

### Se jogos DirectX aparecerem brancos

Alguns jogos não entregam a imagem para `gdigrab` ao capturar uma janela por
HWND. Inicie o Host com `--capture desktop` para capturar a região visível
da tela ocupada pela janela do jogo:

```powershell
.\DesktopRemotePlayHost.exe serve --bind IP_DO_HOST --capture desktop
```

Deixe o jogo visível, preferencialmente em modo janela sem bordas, e não mova
ou redimensione a janela durante a sessão. A região é calculada ao iniciar
a transmissão; outras janelas sobrepostas podem aparecer no vídeo. Se o
próprio FFmpeg não capturar a imagem da área de trabalho, essa opção também
não resolverá e será necessário um capturador por Windows Graphics Capture.

## 3. Pareie o cliente

No **outro PC**, abra o PowerShell na pasta que contém o client EXE e
substitua IP, fingerprint e PIN pelos valores mostrados no host:

Para testar a conexão **sem enviar PIN ou token**, use o novo comando `probe`
antes de parear. Ele confirma que o TCP/TLS chegou ao host e que o
certificado corresponde ao fingerprint informado:

```powershell
.\DesktopRemotePlayClient.exe probe --host 192.168.1.20 --fingerprint COLE_AQUI_OS_64_CARACTERES_HEX
```

Para um cliente **em outra rede**, substitua `--host` pelo IP da VPN do
host. Um IP público só funcionará com encaminhamento de porta no roteador
e firewall configurado; esta versão não foi validada para exposição direta
à internet. `probe` testa acesso e certificado, não testa pareamento ou vídeo.

```powershell
.\DesktopRemotePlayClient.exe pair --host 192.168.1.20 --fingerprint COLE_AQUI_OS_64_CARACTERES_HEX --pin 012345
```

O cliente confere o fingerprint **antes de enviar o PIN**. Compare esse
valor com o terminal do host por um meio confiável. A mensagem
`Paired successfully` confirma que a credencial foi salva localmente. Para
um novo dispositivo, reinicie o servidor com `--pair` e use o novo PIN.

## 4. Assista e controle

Com o host ainda aberto, no cliente execute:

```powershell
.\DesktopRemotePlayClient.exe play --host 192.168.1.20
```

Depois da autenticação, o host procura o aplicativo configurado, inicia-o
se necessário e aguarda até dez segundos por uma janela visível. O cliente
abre uma janela de vídeo redimensionável. A transmissão atual é H.264 em
**1280 × 720, 30 FPS**. Teclado e mouse só controlam o aplicativo quando uma
janela dele está em primeiro plano **no host**; por isso, faça o teste de
controle em dois computadores.

Feche a janela do cliente ou pressione **Ctrl+F12** para desconectar. Isso
não fecha o aplicativo no host. Para parar o servidor, pressione **Ctrl+C**
no terminal do host.

### Conexões seguintes

Não é preciso parear a cada uso. No host, execute:

```powershell
.\DesktopRemotePlayHost.exe serve --bind 192.168.1.20
```

No cliente, execute:

```powershell
.\DesktopRemotePlayClient.exe play --host 192.168.1.20
```

Se você escolher outra porta, use o mesmo valor nos comandos `serve`, `pair`
e `play`, por exemplo `--port 47991`. O cliente associa o pareamento ao IP e
à porta; se mudar o IP do host, pareie novamente.

## Dispositivos autorizados

Em outro PowerShell no host, liste os identificadores e revogue um deles:

```powershell
.\DesktopRemotePlayHost.exe devices
.\DesktopRemotePlayHost.exe revoke HASH_SHA256_EXIBIDO_EM_DEVICES
```

A revogação impede **novas** conexões. Desconecte uma sessão já ativa para
encerrá-la. Os dados do host ficam em `%USERPROFILE%\DesktopRemotePlay`,
incluindo a chave TLS; os do cliente ficam em
`%USERPROFILE%\DesktopRemotePlayClient`, incluindo seu token. Proteja essas
pastas. Se perder a identidade TLS do host, pareie os clientes novamente.

## Problemas comuns

| Sintoma | Verifique |
| --- | --- |
| `ffmpeg was not found in PATH` | Instale FFmpeg nos dois PCs e abra um novo PowerShell. |
| Falha de conexão | IP de `ipconfig`, valor de `--bind`, porta, terminal do host e firewall da rede privada. |
| Timeout usando o IP público | Execute `probe` de outra rede; confira encaminhamento TCP 47990 ao IP local do host e CGNAT. Prefira VPN. |
| Pareamento recusado | Reinicie `serve --pair`; confira o PIN de seis dígitos e o prazo de cinco minutos. |
| `Host fingerprint mismatch` | Compare o SHA-256 com o terminal do host. Não envie o PIN até confirmar. |
| `pair with this host first` | Faça `pair` com o mesmo IP e porta usados em `play`. |
| Janela não aparece | Confira `configure`, use `--capture-exe` se o launcher abrir outro processo e deixe a janela visível no host. |
| Vídeo preto ou sem controle | Algumas janelas não permitem captura; mantenha o aplicativo em primeiro plano no host. |
| `Session already active` | Desconecte o cliente anterior: há uma sessão por vez. |

Ainda não há áudio, gamepads, HDR, codificação por GPU, reconexão automática,
descoberta de servidores ou captura de conteúdo protegido. A latência não
foi medida em uso real. Veja [arquitetura](docs/architecture.md),
[protocolo](docs/protocol.md) e [limitações](docs/limitations.md).

## Executar a partir do código-fonte

Para desenvolver, instale Python 3.12 em cada PC, clone o repositório e rode
o script de instalação **na raiz** do projeto:

```powershell
.\scripts\setup-windows.ps1
```

No host, use os equivalentes em Python:

```powershell
.\.venv\Scripts\python.exe -m host.main configure --exe "C:\Apps\MeuAplicativo\MeuAplicativo.exe"
.\.venv\Scripts\python.exe -m host.main serve --bind 192.168.1.20 --pair
```

No cliente, também na raiz do clone:

```powershell
.\.venv\Scripts\python.exe -m client.main pair --host 192.168.1.20 --fingerprint COLE_AQUI_OS_64_CARACTERES_HEX --pin 012345
.\.venv\Scripts\python.exe -m client.main play --host 192.168.1.20
```

Testes de código: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.
O build dos EXEs está em
[`.github/workflows/release-windows.yml`](.github/workflows/release-windows.yml).
Os testes automáticos de abertura dos EXEs não substituem uma sessão real
de transmissão em PCs Windows.
