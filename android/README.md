# Client Android (v0.5.1 preview)

APK nativo Android 10+ (Java/Android SDK, sem Python, sem FFmpeg no telefone). Compatível com Host Windows v0.5 protocolo 3, TLS com fingerprint fixado, PIN, áudio PCM e vídeo H.264 MPEG-TS decodificado diretamente por MediaCodec. O app usa a saída AudioTrack do telefone, sem acesso ao microfone. Analógico virtual direcional WASD, mouse por arrasto na imagem, mira/tiro, salto, E/F/R/ESC/TAB; teclado e gamepad físico com mapeamento para teclado/mouse do Host. Não é XInput virtual; não exige driver no Host. A latência, suporte a 4K e FPS dependem do dispositivo e rede. O bitrate diminui após falhas/reconexões; não há ABR contínuo. A/V não possui relógio de sincronização compartilhado, como no Client Windows.

1. Inicie o Host v0.5 com áudio ativado. Gere um novo PIN.
2. Instale o APK do release Android. Informe IP, porta (47990), fingerprint SHA-256 completo e PIN. Teste e pareie.
3. Para começar: HD, 60 FPS, 8 Mbps, Wi-Fi 5/6 GHz ou Ethernet. Toque JOGAR. Mantenha o jogo em foco no Host.
4. Controle a câmera arrastando na área de vídeo; use os botões. Sair encerra a sessão. Tailscale/IPv4 externo funcionam com as mesmas regras do Host.
5. O APK preview é assinado com chave de debug pelo Gradle. Builds em runners diferentes podem exigir desinstalar a anterior e parear novamente. Não desative Play Protect globalmente.

Build: Gradle 8.9, JDK 17, SDK 35: `cd android && gradle :app:assembleDebug`.
