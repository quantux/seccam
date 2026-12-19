# Security Camera

Sistema de gravação e monitoramento de câmeras RTSP com server web para visualização ao vivo e playback, além de upload automático para o YouTube.

## Funcionalidades

- Gravação simultânea de múltiplas câmeras RTSP via ffmpeg
- Player HLS ao vivo no navegador (http://localhost:8000)
- Grade multicam com todas as câmeras ao vivo direto do mediamtx (`/multicam.html`)
- Playback com timeline para navegar por data/hora
- Upload automático para YouTube em horários configuráveis
- Limpeza automática de vídeos antigos (retenção configurável)
- API REST (FastAPI)

## Estrutura

```
.
├── app/                      # Código fonte
│   ├── api/                  # API REST (FastAPI)
│   ├── frontend/             # Interface web
│   ├── hls/                  # Gerenciamento de segmentos HLS
│   ├── recorder/             # Gravação via ffmpeg
│   ├── storage/              # Gerenciamento de arquivos
│   ├── detector/             # Detecção de pessoas (NanoDet/ONNX) + ntfy
│   ├── uploader/             # Upload para YouTube (Google OAuth2)
│   ├── cleaner.py            # Limpeza de vídeos antigos
│   ├── config.py             # Configurações
│   └── main.py               # Entrypoint
├── configs/                  # Configurações (volume montado)
│   ├── cameras.json          # Câmeras RTSP
│   ├── secrets/              # Credenciais Google OAuth2
│   └── logs/                 # Logs
├── videos/                   # Gravações (volume montado)
├── docker-compose.yml
├── Dockerfile
└── .gitignore
```

## Quick start

```bash
# 1. Configure as câmeras
cp configs/cameras.example.json configs/cameras.json
# Edite com as URLs RTSP das suas câmeras

# 2. (Opcional) Configure upload para YouTube
# Coloque client_secrets.json em configs/secrets/
# E execute o fluxo OAuth2:
# docker compose run --rm security_camera python uploader/oauth2_flow.py /configs/secrets/client_secrets.json

# 3. Build e execute
docker compose up -d
```

Acesse `http://localhost:8000` para ver as câmeras ao vivo.

## Multicam viewer

Acesse `http://<host>:8000/multicam.html` para ver todas as câmeras ao mesmo
tempo, estilo multicam viewer. A página lê **direto do mediamtx**: o host e o
path de cada stream são derivados da `rtsp_url` do `cameras.json`, trocando a
porta RTSP pelas portas HTTP do **WebRTC/WHEP** (padrão `8889`, baixa latência,
~0,3–0,5s) e do **HLS** (padrão `8888`, usado como fallback).

Recursos:

- **Baixa latência via WebRTC (WHEP)**, com fallback automático para HLS se o
  navegador não suportar WebRTC.
- Grade que preenche 100% da tela, com layout fluido que se adapta ao espaço e
  à orientação: em paisagem as câmeras ficam lado a lado e, quando a tela é
  mais alta que larga (tablet em pé), elas são empilhadas. A troca para
  empilhado tem uma folga (só usa lado a lado com largura ≥ 1,2× a altura),
  então janelas quase quadradas já empilham. O número de linhas/colunas é
  escolhido para preservar o máximo da imagem de cada câmera; sobras viram uma
  última linha mais larga (ex.: 5 câmeras = 2×2 + 1 ocupando toda a largura).
  Vale também para redimensionamento de janela e rotação do dispositivo.
- **Controles auto-ocultáveis**: botões de som, tela cheia e menu somem após
  ~3s sem atividade do mouse/toque e reaparecem ao mover ou tocar na tela.
- Vídeos aparecem inteiros (`object-fit: contain`), com barras pretas quando a
  célula não é 16:9.
- Botão **☰** para escolher quais câmeras aparecem (a seleção fica salva no
  navegador).
- **Arrastar e soltar** um vídeo sobre o outro para reordenar as posições.
- **Zoom por câmera**: pinça (toque) ou roda do mouse amplia o vídeo; quando
  ampliado, arrastar navega pela imagem. Duplo toque/clique volta ao normal.
- Duplo toque/clique (ou botão ⛶ de cada vídeo) para tela cheia de uma câmera,
  e botão **⛶** no topo para tela cheia da grade inteira.
- Reconexão automática com backoff se uma câmera cair.

> O navegador acessa o mediamtx diretamente, então as portas do mediamtx
> (WebRTC `8889` TCP + ICE `8189` UDP, e HLS `8888`) precisam estar acessíveis
> ao cliente (a mesma máquina do mediamtx, geralmente). O mediamtx já responde
> com os cabeçalhos CORS necessários.

### Controles PTZ (pan/tilt)

Algumas câmeras Tapo permitem pan/tilt (ex.: C200/C500). O multicam mostra um
botão 🕹 nos tiles das câmeras habilitadas; ele abre um painel com os presets
do app Tapo e um D-pad (segure para mover em passos).

A lista de câmeras com PTZ fica em `configs/ptz.json` (veja
`ptz.example.json`). IP e credenciais são lidos do `watchdog.json`; nenhuma
senha vai para o navegador.

```json
{
  "cameras": [
    {
      "name": "camera_3",
      "label": "Entrada 1",
      "enabled": true,
      "step_degrees": 5,
      "max_step_degrees": 15,
      "invert_x": false,
      "invert_y": false,
      "auth": "auto",
      "transport": "auto"
    }
  ]
}
```

| Campo | Padrão | Descrição |
|-------|--------|-----------|
| `name` | — | Nome da câmera no `cameras.json`/watchdog |
| `label` | = `name` | Nome exibido no painel |
| `enabled` | `true` | Liga/desliga o PTZ dessa câmera |
| `step_degrees` | `5` | Passo de cada comando do D-pad |
| `max_step_degrees` | `15` | Limite para o parâmetro `amount` da API |
| `invert_x` / `invert_y` | `false` | Inverte o sentido se a câmera andar ao contrário |
| `auth` | `auto` | `auto`, `local` (Camera Account) ou `cloud` (admin + senha TP-Link) |
| `transport` | `auto` | `auto`, `pytapo`, `tpap` ou `klap` (força o protocolo de login) |

> Em firmwares novos com **Third-Party Compatibility**, o controle costuma
> exigir `auth: cloud` (`admin` + senha da conta TP-Link); a conta local
> continua valendo para o RTSP. Se a conta local falhar, tente `cloud` antes
> de partir para `transport`/downgrade.

API: `GET /api/ptz` (lista), `GET /api/ptz/<cam>/presets?refresh=1`,
`POST /api/ptz/<cam>/move` com `{"direction":"left","amount":5}` e
`POST /api/ptz/<cam>/preset` com `{"id":"1"}`.

> O pytapo é bloqueante e o Tapo tem rate-limit: as sessões são reaproveitadas,
> os comandos são serializados por câmera e um `Temporary Suspension` entra em
> cooldown de 30 min. Não faça rajadas de login/comandos.

### Configuração

O host de cada stream vem da própria `rtsp_url`. Para sobrescrever ou ajustar as
portas, use as variáveis de ambiente:

| Variável                  | Padrão | Descrição                                |
|---------------------------|--------|------------------------------------------|
| `MEDIAMTX_WEBRTC_PORT`    | `8889` | Porta HTTP do WebRTC/WHEP no mediamtx    |
| `MEDIAMTX_WEBRTC_SCHEME`  | =HLS   | Esquema do WebRTC (`http` ou `https`)    |
| `MEDIAMTX_HLS_PORT`       | `8888` | Porta HTTP do HLS no mediamtx (fallback) |
| `MEDIAMTX_HLS_SCHEME`     | `http` | Esquema da URL HLS (`http` ou `https`)   |
| `MEDIAMTX_HOST`           | —      | Sobrescreve o host extraído da `rtsp_url`|

## Configuração

### Câmeras (`configs/cameras.json`)

```json
{
  "cameras": [
    {
      "name": "camera_1",
      "rtsp_url": "rtsp://usuario:senha@192.168.1.100:8554/camera_1"
    }
  ]
}
```

### Variáveis de ambiente

| Variável       | Padrão | Descrição                            |
|----------------|--------|--------------------------------------|
| `SEGMENT_TIME` | `60`   | Duração de cada segmento (segundos)  |
| `DAYS_TO_KEEP` | `3`    | Dias de retenção dos vídeos          |
| `RETRY_DELAY`  | `10`   | Delay antes de reiniciar gravação    |
| `ENABLE_DETECTOR` | `1` | Liga/desliga a detecção de pessoas   |
| `SECCAM_HWACCEL` | `auto` | Decoder H.264: `auto`, `off` ou `h264_v4l2m2m` |

### Volumes

| Caminho      | Descrição                        |
|--------------|----------------------------------|
| `./configs`  | Configurações, credenciais, logs |
| `./videos`   | Gravações de vídeo               |

## Upload YouTube

O upload automático ocorre duas vezes ao dia (07:00 e 19:00 por padrão, configurável em `app/config.py`).

Para configurar:
1. Crie um projeto no [Google Cloud Console](https://console.cloud.google.com/)
2. Habilite a API YouTube Data v3
3. Crie credenciais OAuth 2.0 e baixe como `client_secrets.json`
4. Coloque o arquivo em `configs/secrets/client_secrets.json`
5. Execute o fluxo de autenticação (veja Quick start passo 2)

## Detecção de pessoas (roi + ntfy)

Detecta uma pessoa que **permaneça** na área das portas e envia um snapshot por
ntfy. Se a pessoa apenas passar, nada é enviado. Uma notificação por evento
(só rearma quando a área fica livre).

- Modelo: NanoDet (ONNX, COCO) via OpenCV DNN — leve, roda em CPU.
- Fonte: **stream2** das câmeras, servida pelo mediamtx (`camera_3_sub`, `camera_4_sub`).
- Fluxo: `frame -> ROI -> gate de movimento -> modelo (person) -> dwell >= N s -> snapshot + ntfy`.
- O movimento só serve para acordar a inferência; a presença de uma pessoa
  **parada** é sustentada pelo modelo.
- No Raspberry Pi o decode H.264 usa hardware (`h264_v4l2m2m`); em x86 cai para software.

### Configuração pela interface

Acesse `http://<host>:8000/detection.html`:

1. Adicione as câmeras com a fonte RTSP do stream2 (ex.: `rtsp://192.168.1.2:8554/camera_3_sub`).
2. Clique em **Carregar frame** e **arraste sobre a imagem** para marcar a área da porta.
3. Preencha o **tópico ntfy** (invente um nome difícil) e clique em **Enviar notificação de teste**.
4. **Salvar configuração** e reinicie o container para aplicar às threads.

Assine o mesmo tópico no app ntfy (Android/iOS/F-Droid) e pronto.

### Arquivo de configuração

Gerado em `configs/detection.json` (veja `detection.example.json`). Principais campos:

| Campo | Padrão | Descrição |
|-------|--------|-----------|
| `dwell_seconds` | `5` | Tempo mínimo parado na ROI para alertar |
| `absence_tolerance_seconds` | `2` | Quanto pode sumir do detector antes de considerar que saiu |
| `probability_threshold` | `0.5` | Confiança mínima do modelo |
| `poll_fps` | `5` | FPS de análise do stream |
| `motion_ratio` | `0.01` | Fração de pixels alterados para considerar movimento |
| `notify.topic` | — | Tópico ntfy (obrigatório para alertar) |

### Hardware acceleration (opcional, Pi)

```bash
# no Raspberry Pi
docker compose -f docker-compose.yml -f docker-compose.pi.yml up -d
```

O override expõe `/dev/video10` e `/dev/vchiq` e liga `SECCAM_HWACCEL=auto`.
Para forçar software, use `SECCAM_HWACCEL=off`.

### Build multi-arch (amd64 + arm64)

```bash
docker buildx build --platform linux/amd64,linux/arm64 -t <usuario>/seccam:latest --push .
```

### Desativar a detecção

`ENABLE_DETECTOR=0` no ambiente do container (ou remova as câmeras do `detection.json`).

## Watchdog das câmeras (reinício automático pela tomada)

Algumas câmeras WiFi não reconectam sozinhas após uma queda de energia e só
voltam se a energia da tomada for reiniciada. O watchdog automatiza isso:

- Monitora continuamente, via mediamtx, se o caminho de cada câmera está no ar.
- Se ficar **offline** além de `offline_threshold_seconds`, desliga e religa a
  **tomada Tapo** daquela câmera (via [python-kasa](https://python-kasa.readthedocs.io/)).
- **Perda de pacotes (2026-12-15; DESLIGADO por padrão em 2026-12-19):** além
  do stream, o watchdog pinga cada câmera (5 pings por checagem) e mantém uma
  janela móvel de 15 min. Se a perda passar de **3%** com pelo menos **3
  amostras com perda** (mínimo de 10 amostras), ele **reinicia a câmera via
  pytapo** — para **todas** as câmeras — e envia notificação no formato
  **`camera_X reiniciada por <motivo>`** (ex.: `camera_3 reiniciada por perda
  de pacotes`). Os reboots por câmera fora/gravação parada e o fallback por
  tomada também usam o formato (`camera_X reiniciada por camera fora`,
  `... (tomada)`). **Padrão `loss_reboot_enabled: false`**: desligado após 35
  reboots sem resolver a `camera_3`; ative com `true` se quiser reativar.
  Status (`loss_pct`, `loss_samples`, `loss_bad_samples`,
  `last_loss_reboot`, `loss_reboots`). Só age com stream online/gravando e
  gates no ar; cooldown de **1 h** por câmera; falha/rate-limit do Tapo
  aguarda `loss_reboot_retry_seconds` / `rate_limit_cooldown_seconds`.
- Só reinicia se **todos** os `gate_ips` (APs/roteadores) estiverem no ar — não
  adianta reiniciar a câmera enquanto o WiFi dela está fora.
- Se não conseguir falar com o mediamtx (`unknown`), não reinicia nada (evita
  reboot em massa quando o problema é a própria rede/mediamtx).

Gerenciado por `configs/watchdog.json` (veja `watchdog.example.json`):

| Campo | Padrão | Descrição |
|-------|--------|-----------|
| `enabled` | `true` | Liga/desliga o watchdog |
| `check_interval_seconds` | `30` | Intervalo entre verificações |
| `offline_threshold_seconds` | `180` | Tempo offline antes de reiniciar |
| `reboot_cooldown_seconds` | `900` | Tempo mínimo entre reinícios da mesma câmera |
| `loss_reboot_enabled` | `false` | Liga/desliga o reboot por perda (desligado em 2026-12-19) |
| `loss_ping_count` | `5` | Pings por câmera por checagem |
| `loss_ping_timeout_seconds` | `1` | Timeout de cada ping |
| `loss_ping_interval_seconds` | `0.2` | Intervalo entre pings |
| `loss_window_seconds` | `900` | Janela móvel de perda |
| `loss_min_samples` | `10` | Amostras mínimas na janela |
| `loss_threshold_pct` | `3.0` | Limite de perda (%) |
| `loss_min_bad_samples` | `3` | Mínimo de amostras com perda |
| `loss_reboot_cooldown_seconds` | `3600` | Cooldown entre reboots por perda |
| `loss_reboot_retry_seconds` | `300` | Espera após falha no reboot |
| `power_off_seconds` | `15` | Tempo com a tomada desligada |
| `gate_ips` | — | IPs dos APs que precisam estar no ar (ex.: Archer C7 e TL-WA850RE) |
| `tapo.username` / `tapo.password` | — | Conta TP-Link (necessária para controlar as Tapo) |
| `cameras[].name` | — | Nome do caminho no mediamtx (ex.: `camera_1`) |
| `cameras[].plug_ip` | — | IP da tomada daquela câmera |

API: `GET /api/watchdog` (config + status), `POST /api/watchdog` (salvar) e
`POST /api/watchdog/reboot/<camera>` (reiniciar agora, para teste).

Desative com `ENABLE_WATCHDOG=0` no ambiente do container.
