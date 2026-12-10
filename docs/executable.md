# Desktop Remote Play 0.5 — Windows x64

Extraia o ZIP inteiro. Execute DesktopRemotePlayHost/DesktopRemotePlayHost.exe no PC do jogo e DesktopRemotePlayClient/DesktopRemotePlayClient.exe no notebook, sem argumentos. Mantenha as pastas _internal ao lado dos executáveis. A distribuição onedir evita a extração repetida do runtime em cada processo; não contorna políticas WDAC.

Instale FFmpeg em ambos com Install-FFmpeg.ps1 (ou winget install --id Gyan.FFmpeg --exact). No Host escolha o executável do jogo, IP 0.0.0.0, porta 47990, captura auto, encoder auto ou h264_amf. Inicie e copie IP LAN, fingerprint e PIN. No Client preencha os dados, teste, pareie e jogue. Qualidade: 854x480 SD, 1280x720 HD, 1920x1080 Full HD, 2560x1440 QHD, 3840x2160 4K. FPS e bitrate configuráveis. Host pode limitar a qualidade. Alterações valem na próxima sessão.

Se WGC falhar, auto tenta captura HWND GDI. Para DirectX 12, se GDI mostrar branco, selecione desktop explicitamente e mantenha o jogo em primeiro plano. Captura desktop pode incluir conteúdo sobreposto. Não há garantia de compatibilidade com todos os jogos.

WinError 1455: verifique memória comprometida e arquivo de paginação em sysdm.cpl > Avançado > Desempenho > Avançado > Memória virtual. Prefira gerenciamento automático e espaço livre em disco. O Host mostra RAM e commit disponíveis e desacelera tentativas de captura quando há falta de memória.

LAN: IP local do Host, TCP 47990. Internet: VPN recomendada; IPv4 público direto exige encaminhamento TCP e firewall autorizado; CGNAT pode impedir. Não desative o firewall. WDAC exige autorização do administrador ou assinatura aceita; esta build não é assinada.

Ctrl+Alt+M mouse relativo, Ctrl+Alt+F tela cheia, Ctrl+Alt+S estatísticas, Ctrl+F12 sair. Protocolo 3, áudio PCM estéreo 48 kHz opcional, sem gamepad. Testes CI não substituem teste real com GPU e jogo.

Áudio: marque Transmitir som do sistema no Host e Receber áudio no Client. WASAPI Loopback captura todos os aplicativos reproduzidos no dispositivo padrão, não o microfone. Se trocar de dispositivo de som, reconecte. O áudio PCM usa cerca de 1,54 Mbps adicionais. O volume é configurado antes de jogar. Não há sincronização A/V por timestamps; buffers independentes priorizam baixa latência. A latência real depende da GPU, da rede e do dispositivo de áudio. Em redes congestionadas, o vídeo reinicia em vez de acumular segundos de atraso.
