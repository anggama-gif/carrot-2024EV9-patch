# carrot-2024EV9-patch

KIA 2024 EV9 (MV) 전용 **CarrotPilot (`ajouatom/openpilot`, `carrot-wip`)** 모듈형 패치 저장소입니다.  
당근파일럿 업데이트와 충돌하지 않는 **2중 Git Pull 구조**를 사용합니다.

## 동작 방식 (2중 Git Pull)
1. **당근웹 `[git pull]`**: `ajouatom/openpilot` (`carrot-wip`) 순정 업데이트를 깨끗하게 받아온 직후, `/data/carrot_patch/apply_patch.py`를 자동으로 다시 적용합니다.
2. **당근웹 `[패치 pull]`**: 본 저장소(`/data/carrot_patch`)를 최신으로 받은 뒤 `사전 충돌 검증(--check)` → `패치 적용` → `Python 문법 검증(py_compile)`을 원클릭으로 수행합니다. 오류 발생 시 자동으로 롤백됩니다.

## 최초 1회 설치 (Comma 4 SSH 또는 당근웹 터미널)
```bash
bash <(curl -fsSL https://raw.githubusercontent.com/anggama-gif/carrot-2024EV9-patch/main/install_on_comma.sh)
```

## Tailscale VPN 독립 설치 (코바파일럿 방식, `/data/tailscale` 영구 분리)
```bash
bash <(curl -fsSL https://raw.githubusercontent.com/anggama-gif/carrot-2024EV9-patch/main/setup_tailscale.sh)
```
- 최초 1회 로그인: `/data/tailscale/tailscale_service.sh login`
- 상태/끄기: `/data/tailscale/tailscale_service.sh status` | `stop` (`vpn_off` 유지)
- 당근웹 VPN 접속: `http://<100.x.x.x>:7000` (`git pull`/`패치 pull` 후에도 로그인·IP 유지)

## 버전 이력
- **`v0.1`**: 이중깃풀 기본 뼈대 구축 (`install_on_comma.sh`, `apply_patch.py`, 당근웹 `[패치 pull]` 버튼 및 `[git pull]` 후 자동 재적용 훅).
- **`v0.1.1`**: 백그라운드 `git fetch` 중에도 `[패치 pull]`이 막히지 않도록 `repo_lock` 해제, 웹/Python 전용 패치 시 `prebuilt` 유지(불필요한 재빌드 방지), 실패 토스트에 실제 오류 내용 표시.
- **`v0.2`**: 핸들 조향 탄젠트(`tanh`) 비선형 마찰 보정(`latcontrol_torque.py`, 기본 `25 = 0.25 m/s²`, 고속 직선 P 오차 `-35%` 완화) + 2차 임계감쇠 S-커브 곡률 필터(`controlsd.py`, 모드 `1`, 차선 모드 `≥ 30 km/h`) 추가 (`Golgory/carrot-ioniq5n-patch` v7.9.3 기반, 최신 `carrot-wip` 앵커 대응, 순수 Python 무재빌드).
- **`v0.2.1`**: `controlsd.py` S-커브 앵커 구버전(`parallax.parallaxMode == 2`)·신버전(`uses_steering(parallax)`) 동시 호환.
- **`v0.2.2`**: `controlsd.py` `parallax` 조건문 정규식 매칭으로 `uses_steering` / `parallaxMode == 2` / `parallaxMode in (...)` 등 모든 `carrot-wip` 버전 자동 호환.
- **`v0.3`**: 독립 유저스페이스 Tailscale VPN 설치 스크립트(`setup_tailscale.sh`) 추가 — `/data/openpilot` 바깥(`/data/tailscale/`) 영구 보관, `vpn_off` 수동 끄기 기억, `@reboot` 자동 실행.
- **`v0.3.1`**: 당근웹 `도구` → `Git Commands`에 **`Tailscale VPN ON/OFF + 현재 IP 표시` 버튼** 추가 (VPN 주소로 접속 중일 때 끄기 차단 안전 가드 포함, 순수 Python/JS 무재빌드).

![v0.1 패치 pull & v0.3.1 Tailscale VPN 시안](preview_v031_git_vpn.png)

## v0.4.1 (단독 1개 항목 — `hud_renderer.py`만 변경, 순수 Python / C++ 재빌드 없음)
- **`hud_renderer.py`**: 좌상단 **당근맨 로고(`carrot_wheel_cap.png`) 제거** 및 코바파일럿 스타일 기본 핸들(`icons_mici/wheel.png`, `52×52` 고정) 적용
  - 실제 조향(`preEnabled` 제외) 시에만 초록 `(0, 255, 64)`, `steerRequired` 주황 `(255, 115, 0)`, 비활성 반투명 흰색(`alpha 0.35`), `0.1s` 부드러운 전환
  - `v0.1.1`(`패치 pull`), `v0.2.2`(조향 패치), `v0.3.1`(Tailscale VPN) 그대로 유지
  - 단독 원복: `git -C /data/openpilot checkout -- openpilot/selfdrive/ui/mici/onroad/hud_renderer.py`


![v0.4.1 시안](preview_v041.png)

## v0.4.2 (하단 흰색 곡선 배경 제거 — `hud_renderer.py` 추가)
- **`hud_renderer.py`**: 하단 속도 패널의 흰색 곡선 배경 이미지(`images/speed_bg.png`) + **차간거리 숫자(`2`)** 제거 (속도 숫자는 그대로 유지)
  - `v0.4.1`(당근맨 제거 + 코바 핸들), `v0.3.1`(Tailscale VPN), `v0.2.2`(조향 패치), `v0.1.1`(`패치 pull`) 그대로 유지


![v0.4.2 시안](preview_v042.png)

## v0.4.3 (초록 테두리 기어 박스 제거 — `hud_renderer.py` 추가)
- **`hud_renderer.py`**: 우측 하단 **초록 테두리 기어 박스(`P`/`D`/`R`/`N`)** 제거
  - `v0.4.2`(하단 곡선 + 차간거리 `2` 제거), `v0.4.1`(당근맨 제거 + 코바 핸들), `v0.3.1`(Tailscale VPN), `v0.2.2`(조향 패치), `v0.1.1`(`패치 pull`) 그대로 유지


![v0.4.3 시안](preview_v043.png)

## v0.4.4 (`고속`/주행모드 라벨 제거 — `hud_renderer.py` 추가)
- **`hud_renderer.py`**: 속도 위 **주행모드 라벨(`고속`·`안전`·`일반` 등)** 제거 (`vNAVI`는 그대로 유지)
  - `v0.4.3`(초록 기어 박스), `v0.4.2`(하단 곡선 + 차간거리 `2`), `v0.4.1`(당근맨 제거 + 코바 핸들), `v0.3.1`(Tailscale VPN), `v0.2.2`(조향 패치), `v0.1.1`(`패치 pull`) 그대로 유지


![v0.4.4 시안](preview_v044.png)

## v0.4.5 (`eco`/`bump` 감속 배지 제거 — `hud_renderer.py` 추가)
- **`hud_renderer.py`**: 경로 우측의 **`eco`·`bump`·`vturn` 감속/오버라이드 배지** 제거 (`vNAVI`는 그대로 유지)
  - `v0.4.4`(`고속` 라벨), `v0.4.3`(초록 기어 박스), `v0.4.2`(하단 곡선 + 차간거리 `2`), `v0.4.1`(당근맨 제거 + 코바 핸들), `v0.3.1`(Tailscale VPN), `v0.2.2`(조향 패치), `v0.1.1`(`패치 pull`) 그대로 유지


![v0.4.5 시안](preview_v045.png)

## v0.4.6 (알림 2줄 겹침 수정 + 긴 제목 한 줄 단축 — `alert_renderer.py` 단독)
- **`alert_renderer.py`**:
  - `line_height`: `0.86` → `1.12` (한글 세로 겹침 해소)
  - 제목·부제 간격: `last_line_h -= 4` → `last_line_h += 6`
  - 긴 제목 한 줄 단축: `좌측/우측 차선이 안전한지 확인하세요` → `좌측/우측 차선 확인`, `핸들을 잡아주세요 :` → `핸들을 잡아주세요`
  - 단독 원복: `git -C /data/openpilot checkout -- openpilot/selfdrive/ui/mici/onroad/alert_renderer.py`


![v0.4.6 시안](preview_v046.png)

## v0.4.7 (Comma Four 미니멀 완성 레이아웃 — `hud_renderer.py` · `augmented_road_view.py` · `model_renderer.py`)
- **`hud_renderer.py`**:
  - **초록 코바 핸들 (`wheel.png`)**: **좌측 하단**으로 이동
  - **현재 속도(`69`)** 및 **중앙 초록 설정 속도(`80`)** 숨김
  - **`vNAVI` 하늘색 `(90, 200, 255)` / `NAVI` 주황색 `(255, 145, 0)`** 변경 + **좌측 상단(기존 핸들 위치)**으로 이동
- **`augmented_road_view.py`**: 우측 하단 **`DM EYES?`/`DM FACE?` 아이콘 오버레이만 숨김** (백그라운드 DM 안전 감지·경고 알림 유지)
- **`model_renderer.py`**: 앞차 **주황 사각형 박스(`_draw_lead_indicator`)** 제거
- *(누적 유지: `v0.4.1 ~ v0.4.6`, `v0.3.1` Tailscale VPN, `v0.2.2` 조향 패치, `v0.1.1` `패치 pull`)*


![v0.4.7 시안](preview_v047.png)

## v0.4.8 (도로 경계 코랄색 분리 + 차선 투명도·두께 완화 — `model_renderer.py`)
- **`model_renderer.py`**:
  - **도로 경계 (`roadEdges`, 가드레일·방음벽·연석)**: 흰색 → **차분한 코랄 `(220, 90, 90)`**, 투명도 상한 **`0.50`**, 두께 `0.16` → **`0.09`**
  - **일반 모델 차선 (`laneLines`)**: 투명도 상한 **`0.70` → `0.45`** (야간 눈부심 완화), 두께 내측 `0.16` → **`0.10`** / 외측 `0.12(·0.16)` → **`0.08`**
  - **차량 CAN 차선 마킹 (`left/rightLaneLine`)**: 투명도 **`220` (86%) → `145` (57%)**, 두께 `0.05` → **`0.035`**
- *(누적 유지: `v0.4.1 ~ v0.4.7`, `v0.3.1` Tailscale VPN, `v0.2.2` 조향 패치, `v0.1.1` `패치 pull`)*


![v0.4.8 시안](preview_v048.png)

### v0.4.8.1 변경 사항
- **풀스크린 도로 영상 (`augmented_road_view.py`):** 우측 `60 px` 검은 띠를 제거해 OLED 전체 폭(`536×240`)으로 도로 영상 및 하단 페이드를 확장했습니다.
- **초록 핸들 좌상단 복귀 (`hud_renderer.py`):** 코바 스타일 초록 핸들을 기존 좌상단(`margin_x=18, margin_y=18`)으로 되돌려 좌하단 도로 시야를 비웠습니다.
- **`vNAVI` / `NAVI` 우측 하단 정렬 (`hud_renderer.py`):** DM 숨김 자리(우측 하단)에 배치하고 상단 신호등/신뢰구 중심선(`rect.width - 24`)에 X축 중앙 정렬(`font 16`, 외곽선/그림자 강화)했습니다.


![v0.4.8.1 시안](preview_v0481.png)

### v0.4.8.2 변경 사항
- **내비게이션 솔리드 화살표 아이콘 (`hud_renderer.py`)**: 우측 하단 `vNAVI` / `NAVI` 텍스트를 `38×38 px` 솔리드 GPS 화살표 아이콘(어두운 그림자·외곽선 포함)으로 교체해 주간 도로 영상 위 시인성을 높이고, 상단 신호등(`rect.width - 24`)과 가로 중앙 정렬을 유지했습니다. (`vNAVI` 활성 시 하늘색, 순정 `NAVI` 활성 시 주황색, 비활성 시 숨김)


![v0.4.8.2 일반 주행 화면 시안](preview_driving_v049.png)

### v0.4.9 변경 사항
- **온로드 0.6초 롱프레스 시계 모드 (`augmented_road_view.py`)**: 주행 화면을 `0.6초` 이상 길게 누르면 **일반 주행 모드 ↔ 시계 모드**가 즉시 전환됩니다(짧은 탭 홈 이동 및 좌우 스와이프와 간섭 없음).
- **OLED 번인 방지 및 상태 유지**: 순수 검정(`#000000`) 배경 위에 고정폭 디지털 시계(`HH:MM:SS` + `YYYY.MM.DD DAY`)를 표시하고 10분마다 중앙 안전 영역 안에서 위치를 미세 이동합니다. 마지막 모드는 `/data/ev9_clock_mode`에 저장되어 재부팅 후에도 유지됩니다.
- **핵심 아이콘 유지 & 경고 우선**: 시계 모드에서도 좌상단 초록 핸들·우상단 신호등/신뢰구·우하단 내비 화살표 아이콘을 유지하며, 주행 경고(Alert) 발생 시 시계를 자동 숨김 처리해 경고를 최우선으로 표시합니다.

![v0.4.9 시계 모드 시안](preview_clock_v049.png)

### v0.4.9.1 변경 사항
- **우측 상단 신호등/신뢰구 & 우측 하단 내비 아이콘 `18 px` 여백 대칭 (`traffic_light.py` · `confidence_ball.py` · `hud_renderer.py`)**: 화면 모서리에 딱 붙어 있던 우상단 신호등/신뢰구에 좌상단 핸들(`margin 18 px`)과 동일한 상단·우측 `18 px` 여백을 적용하고, 우하단 내비 화살표도 같은 X축 중심(`rect.width - 42`) 및 하단 `18 px` 여백(`rect.height - 42`)으로 대칭 정렬했습니다.
- **신호등·신뢰구·내비 화살표 반투명 적용 (`confidence_ball.py` · `hud_renderer.py`)**: 신호등/신뢰구의 검은 사각 마스킹 링을 제거하고 순정 `rl.draw_circle_gradient` 기반 **약 68% 반투명**으로 전환했으며, 우하단 내비 화살표도 **약 67% 반투명**(`alpha 170`, 외곽 그림자 완화)으로 통일해 도로 영상과 자연스럽게 어우러지게 개선했습니다.

### v0.4.9.2 변경 사항
- **신호등/신뢰구 크래시 핫픽스 (`confidence_ball.py`)**: `v0.4.9.1`에서 사용한 `rl.draw_circle_gradient` 대신 `carrot-wip`에서 검증된 `rl.draw_circle` 2중 레이어 반투명 원(약 68% 투명도, 검은 마스킹 링 제거)으로 교체해 온로드 진입 시 UI 재시작 루프를 해결했습니다.

## v0.5 변경 사항 (EV9 순정 M-CAN HS Read-Only 브리지)

- **독립 Listen-Only M-CAN 브리지 (`ev9_mcan_bridge.py` · `process_config.py`)**:
  - `ad50:60c4` (MKS CANable V2.0 Pro, `carrot-b1-slcan-2`) 장치를 자동 탐지하고, `V\r`(`carrot-b1-slcan-2` 확인) → `C\r → S6\r → M1\r → O\r → Q\r`(`QL` 확인) Fail-Closed 시퀀스로만 엽니다(TX 명령 완전 미포함, Normal 모드 폴백 금지, 종료 시 `C\r → Q\r` `QC` 확인).
  - `v2.2.2` 규격 정정 사항 반영: `0x642` 2중 게이트(`0000 + FFFFFFFF`), `0x4CC`↔`0x63E` 단위 보정 동기화 가드(`scale=0` ≤ 10 m, `scale=1` ≤ 100 m), `0x4CC` 아이콘 매핑(`0x70/0x71/0x72 → 8`, `0x42 → 4`, `0x47 → 9` 직진 방면 안내).
  - 검증된 스냅샷을 `/dev/shm/ev9_mcan_tbt.json`에 원자적으로 발행하며 `pandad`·`can`·`sendcan`·DM 레이어와 완전히 격리됩니다(`canfd_ev4_navi = False` 유지).
- **`carrot_serv.py` 격리 IPC 연동**: `_apply_vehicle_navi_tbt()`에서 외부 내비·Bus 0 TBT가 비활성일 때만 `ql_verified`·`gate_active`·`sync_ok`·TTL(1.5 s)을 모두 통과한 M-CAN TBT를 소비합니다(`VehicleNaviRouteDrive` OFF 시 순수 관측 모드).
- **udev 권한 1회 설정 (`setup_mcan_udev.sh`)**: `comma` 계정이 `/dev/ttyACM0`(`ad50:60c4`)에 접근할 수 있도록 `/etc/udev/rules.d/99-ev9-canable.rules`를 설치합니다.

## v0.5.0.1 변경 사항 (AGNOS 권한 자동 처리)

- **AGNOS devtmpfs 환경 대응 (`ev9_mcan_bridge.py`)**: Comma 4 AGNOS에 `udev`/`mdev`가 없음을 확인해, `ad50:60c4`(`cdc_acm`) 검증 통과 후 `PermissionError` 발생 시 브리지가 직접 `sudo -n chown/chmod 0660`으로 포트 권한을 확보합니다(루트 파일시스템 수정·별도 udev 설정 불필요).

## v0.5.0.2 변경 사항 (Raw 로깅 병행용 일시정지 플래그)

- **안전 일시정지·재개 (`/tmp/ev9_mcan_pause`, `ev9_mcan_bridge.py`)**: `touch /tmp/ev9_mcan_pause` 생성 시 브리지가 즉시 `C\r → Q\r (QC)`로 채널을 닫고 시리얼 포트·`flock`을 반납한 채 대기합니다(`openpilot manager` 재기동 충돌 없이 4차 Raw M-CAN 로거 단독 실행 가능). `rm -f /tmp/ev9_mcan_pause` 삭제 시 0.5초 이내 자동으로 `QL` Listen-Only 재개.

## v0.5.0.3 변경 사항 (신뢰구 숨김 + 브리지 `ECR/CEL`·이중 FPS 보정)

- **모델 신뢰구 숨김 (`confidence_ball.py`)**: 주행 중 상하로 움직이며 초록↔주황↔빨강으로 바뀌던 `ConfidenceBall` 렌더링을 숨겼습니다(`draw_circle_gradient` 헬퍼는 유지되어 우측 상단 신호등 `traffic_light.py`는 그대로 동작).
- **`ECR` 헬스체크 `CEL` 분리 (`ev9_mcan_bridge.py`)**: 4차 44분 실주행 검증을 반영해 누적 로깅 카운터 `CEL(bits 23:16)`에 의한 오탐 중단을 제거하고, 실제 버스 에러(`PSR` `EW/EP/BO`, `ECR & 0xFFFF`: `TEC/REC/RP`)만 중단하도록 분리했습니다(`ir/tec/rec/rp/cel` JSON 진단 노출).
- **이중 FPS 집계 (`ev9_mcan_bridge.py`)**: 전체 SLCAN 라인 기준 `raw_fps`(~2,500+ fps)와 11-bit 8B 표준 프레임 기준 `std8_fps`(~850 fps)를 함께 기록합니다.

## v0.5.0.4 변경 사항 (v2.4 기준 영구 일시정지 + 재탐색 복구 과도기 방어)

- **영구 일시정지 경로 지원 (`ev9_mcan_bridge.py`)**: 재부팅 시 소멸하는 `/tmp/ev9_mcan_pause` 외에 영구 경로 `/data/ev9_mcan_pause`를 OR 조건으로 함께 감시합니다(둘 중 하나라도 존재하면 `paused: true`, `alive: false`, `error: "paused"` 유지).
- **재탐색 복구 과도기(`+129.6~207.3 ms`) 고스트 방어 가드 강화 (`ev9_mcan_bridge.py`)**:
  - `0x4CC=0x02`(0m 재탐색) 또는 비활성 아이콘·`b[1..2] != 0000` 수신 즉시 기존 `0x63E` 캐시 무효화.
  - `0x642` `ON→OFF` 시 구 `0x4CC`/`0x63E` 즉시 삭제, `OFF→ON` 시 `gate_on_ts`를 기록해 **새 `0x63E`가 `gate_on_ts` 이후 도착해 `sync_ok`를 통과하기 전까지 출력 보류**.
- **오프라인 리플레이 검증 스크립트 (`replay_run4_v0504.py`)**: 4차 44분 실주행 Raw 로그(`mcan_run4_20261224_172623.log`)로 재탐색 3건·`0x42` 우분기·`0x47` 방면 진행·콜드부팅 및 `0x72→0x03→0x08` 종료 4개 구간을 자동 검증합니다.

## v0.5.0.5 변경 사항 (4~7차 실차 검증 결과 및 진단 라벨 반영)

- **`0x41 → 9` 직진 방면 유지 매핑 추가 (`ev9_mcan_bridge.py`)**: 7차 주행 음성·영상 대조(`14:07:02~34`, `240m→0m`)로 확인된 12시/직진 방면 유지(`0x41`)를 `9`(직진 유지)로 등록했습니다(시계 방향 규칙: `0x41`=12시, `0x42`=1시, `0x43`=3시).
- **미등록 신규 코드 안전 보류 유지**: `0x54`(지하차도 우측 원거리 예고, `1.8km→110m`), `0x2E`(지하차도 근접 분기, `gate=0`, `az=270°/90°`), `0x48`(`120→5m`)는 계속 `turn_info=-1`로 안전 차단합니다.
- **IPC 진단 라벨 필드 추가 (제어 무영향)**: `/dev/shm/ev9_mcan_tbt.json`에 `icon_name` 및 `cam_type_name`을 추가해 `0x4E7` 확정/후보 코드(`0xB0`=`speed_bump`, `0x30`=`fixed_cam_countdown`, `0x40`=`accident_risk`, `0x50`=`zone_edge`, `0x60`=`school_or_signal_cam`, `0x90`=`cam_pass_10m_candidate`)를 가독성 있게 기록합니다.

## v0.5.0.6 변경 사항 (P1 근접 M-CAN 우선 병합 — C-CAN 원거리 선점 버그 수정)

- **근접 M-CAN 회전/분기 우선 병합 (`apply_patch.py` → `carrot_serv.py`)**: 기존 `if turn_info < 0:` 조건은 C-CAN이 1.9 km 앞 먼 회전을 띄우는 순간 M-CAN이 추적 중이던 300 m 근접 우분기(`xTI=4`)를 즉시 덮어쓰는 문제가 있었습니다(20:10 · 23:20 실도로 실증). 이제 `turn_info < 0`인 빈 구간뿐 아니라, M-CAN이 유효한 근접 회전/분기(`turn_info in (1, 2, 3, 4)` 및 `0 < turn_dist_m <= 600 m`)를 보고 있고 C-CAN 거리가 그보다 200 m 이상 멀 때(`turn_dist <= 0 or turn_dist > mcan_dist + 200 m`)는 근접한 M-CAN 안내를 우선 적용합니다.
- **무중단 업그레이드/리버트 지원**: 기존 `v0.5.0.5` 패치가 적용된 `carrot_serv.py`에서 바로 업그레이드 및 `--revert` 원복이 모두 깔끔하게 동작합니다.

## v0.5.0.7 변경 사항 (코바파일럿 기준 콤마 4 미니멀 UI 5건 정리)
- **`hud_renderer.py` 비-코바 노이즈 4건 숨김** (`apply_patch.py`):
  1. 신호등 아래 `vturn`(주황) / `curve`·`ramp`(보라) 감속 표시 제거 (`V0507_HIDE_CURVE_BADGE`).
  2. 인게이지 중 설정속도 변경 시 화면 중앙(`50%, 45%`)에서 날아가는 96pt 초록색 속도 팝업 애니메이션 제거 (`V0507_HIDE_SPEED_ANIM`).
  3. 화면 중앙 우측 보라색 `FORK` / `MERGE` 분기·합류 배지 제거 (`V0507_HIDE_JUNCTION_BADGE`).
  4. 상단 중앙 반투명 2줄 자동 깜빡이/ATC 배지(`indicator_display.draw`) 제거 (`V0507_HIDE_INDICATOR_BADGE`).
- **`augmented_road_view.py` 가장자리 BSD 막대/텍스트 및 VISION 카드 숨김** (`V0507_HIDE_VISION_BSD`):
  - 화면 좌/우 끝 세로 막대 + `BSD` 텍스트 및 `VISION` 상태 카드만 숨김 처리하며, 도로 위 3D BSD 배리어(`model_renderer.py`)와 차로변경 차단 경고(`alert_renderer.py`)는 그대로 유지합니다.
- **무중단 업그레이드/리버트 지원**: `v0.5.0.6` 적용 상태 또는 순정 `carrot-wip` 모두에서 1회 적용 및 `--revert` 100% 원복을 지원합니다. (`ev9_mcan_bridge.py` 변경 없음)

## v0.5.0.8 변경 사항 (코바파일럿 운전대 잡기·개입 경고 UI 이식)
- **`alert_renderer.py` 코바파일럿 경고 레이아웃 이식** (`apply_patch.py`):
  - 좌우 대칭 20px 여백(`ALERT_MARGIN = 20`, `width - 2 * ALERT_MARGIN`)으로 우측 잘림 제거.
  - 코바파일럿 굵은 1줄 타이틀 자동 피팅(82/70/54pt 시작, 한글 가독성 하한 42pt까지 2pt씩 자동 축소) 적용 + 기존 한글 줄간격(`line_height=1.12`) 및 단축 문구 치환 유지.
  - 보조 안내 문구(`alert_text2`)가 `can_draw_second_line` 제한 없이 항상 표시되도록 개선.
  - 오프로드 전환 시 이전 주행 경고 잔상 제거(`add_offroad_transition_callback`).
- **`augmented_road_view.py` 코바파일럿 핸들 주황 경고 연동** (`V0508_KOVA_ALERT_WHEEL`):
  - `DM_ALERTS` / `UNCOLORED_ALERTS`를 분리하여, 운전자 개입 필요(`userPrompt`) 및 즉시 운전대 잡기(`critical`) 경고 전체에서 좌상단 코바 핸들 아이콘이 주황색으로 강조됩니다.
  - 순수 표시/강조 패치로 경고 발동 조건·타이머·사운드는 100% 순정 유지됩니다. (`ev9_mcan_bridge.py` 변경 없음)

## v0.5.0.9 변경 사항 (주행별 M-CAN 원본 코드 경량 순환 로깅)
- **`ev9_mcan_bridge.py` 주행별 이벤트 로거(`MCanEventLogger`) 추가**:
  - CANable2 `QL` Listen-Only 세션이 열릴 때(시동 ON)마다 `/data/ev9_mcan_logs/YYYYMMDD_HHMMSS.jsonl` (한국 시각 기준) 파일 1개를 자동 생성하고, 세션 종료 시(시동 OFF) 닫습니다.
  - 매 프레임 덤프가 아닌 **코드·상태 변화 시점(`icon` / `cam` / `gate` / `state`) + 활성 중 5초 heartbeat**만 기록해 초경량으로 유지합니다.
  - 등록·미등록 구분 없이 `0x4CC` 원본 hex(`icon`), 거리(`dist_m`, `raw_4cc_dist_m`, `raw_63e_dist_m`), `0x642` 활성 게이트, `0x63E` 방위각, `0x4E7` 경고 원본 hex(`cam`), 제한속도(`lim`), 단속거리를 모두 한국 시각(`kst`)·UTC(`ts`)와 함께 보존합니다.
  - **디스크 안전 상한**: 최대 **50개 파일 / 총 10 MiB / 단일 파일 2 MiB** 상한으로 오래된 파일부터 자동 정리되며, 모든 I/O는 예외 격리(`try/except`)되어 주행·브리지 통신에 0% 영향입니다.
## v0.5.0.10 변경 사항 (왕복 실도로 검증 반영 — P1 근접 선점 버그 2건 수정 + `0x11` 고속도로 IC 출구 매핑 + 신규 진단 라벨 10종)
- **P1 근접 M-CAN 선점 경계 버그 2건 수정 (`apply_patch.py` → `carrot_serv.py`)**:
  1. **`0.0m` 정점 직전 조기 해제 수정**: `0.0 < _mdist <= 600.0` → `0.0 <= _mdist <= 600.0`으로 보완해, M-CAN이 회전 정점 3~5초 전 `0.0m`에 도달할 때 C-CAN 원거리 회전으로 튀며 깜빡이가 꺼지던 현상을 차단했습니다(`0x4CC` 종료·재탐색은 `turn_info=-1`로 즉시 해제).
  2. **연속 반대 방향 회전 마진 축소**: 우회전 직후 50~150m 뒤에 좌회전이 바로 이어질 때(`turn_info != _mti`) C-CAN 원거리 회전에 덮어쓰이지 않도록 방향 불일치 시 마진을 `200m` → `40m`로 축소했습니다(동일 방향 `turn_info == _mti`일 때는 기존 `200m` 유지).
- **고속도로 우측 IC 출구 `0x11` → `fork right (ti=4)` 매핑 (`ev9_mcan_bridge.py` · `apply_patch.py`)**:
  - 정안·남풍세 왕복 실주행에서 2회 교차 검증된 `0x11` 고속도로 우측 출구 코드를 `ti=4`(우분기)로 연결했습니다.
  - 일반 코드와 달리 `0x11`은 `0x642` 게이트가 꺼진 상태(`gate=0`)로 송출되므로, **Fail-Closed 5중 조건**(`ql_verified=True`, `icon == 0x11`, `b12_valid=True`, `azimuth == 90.0°`, `sync_ok=True`, `0.0 <= dist <= 1500.0m`)을 모두 통과할 때만 예외 허용(`gate_ok=True`)하도록 브리지와 `carrot_serv.py` 양쪽을 대칭 보호했습니다(`gate_active` 원본 값은 로그 정확성을 위해 그대로 유지).
- **왕복 확정 `0x4CC` 진단 라벨 10종 추가 (`ev9_mcan_bridge.py` `ICON_NAMES`, 제어 무영향)**:
  - `0x0D`(`ramp_merge_near`), `0x11`(`highway_ic_exit_right`), `0x2C`(`overpass_branch_near`), `0x30`(`tollgate`), `0x51`(`overpass_right_preview`), `0x58`(`overpass_left_preview`), `0x5B`(`underpass_left_preview`), `0xA1`(`highway_entry_fork`), `0xA4`(`highway_exit_preview`), `0xB2`(`tollgate_long_preview`).

## v0.5.0.11 (2026-12-29)
- **일반도로 분기(`ti=3, 4`) C-CAN 제한속도 30 km/h 고착 과감속 방지 (`carrot_serv.py`)**:
  - `not controlled_access` 및 `0 < fork_speed < 50` 조건에서 M-CAN `/dev/shm/ev9_mcan_tbt.json` 교차 검증.
  - **안전 필터**: `0x4E7` 스쿨존(`0x60`)·고정/이동/구간단속(`0x10`/`0x20`/`0x30`)·경계(`0x50`)·과속방지턱(`0xB0`) 활성 시 보정 차단, 비전 커브 감속(`vturn`) 독립 유지.
  - 보호구역이 아닐 때 M-CAN `0x4E7` 실시간 제한속도가 `fork_speed`보다 높으면 최대 `60 km/h`까지 반영, 미수신 시 `v_ego_kph >= 45`인 간선도로에서만 `min(v_ego_kph * 0.8, 50.0)` 적용.
  - `--revert` 100% 바이트 단위 원복 지원.

## v0.5.0.12 (2026-12-29)
- **고속 일반국도(`caRoad=0`) 분기 상한 속도 캡 `60 km/h` (`apply_patch.py` → `carrot_serv.py`)**:
  - `not controlled_access` 및 분기(`ti=3, 4`)에서 `fork_speed >= 70 km/h`(예: 12/29 `17:34` `nRoadLimitSpeed=90` 유지)일 때 `fork_speed = min(fork_speed, 60.0)` 적용.
  - 기존 `v0.5.0.11`의 `30 km/h` 고착 하한 보정 및 보호구역 차단, 비전 커브 감속(`vturn`), 고속도로 `adaptive` 로직은 그대로 유지.
  - `v0.5.0.11 → v0.5.0.12` 자동 업그레이드 및 `--revert` 100% 바이트 단위 원복 지원.
- **`0x4CC = 0x48` 유턴(U-turn) 실차 확정 매핑 (`ev9_mcan_bridge.py`)**:
  - 2026-12-29 오후 실주행(`17:38`, `17:47`) 2/2 확정 (`gate=1, sync=1, az=0.0°`, C-CAN 생략).
  - `ICON_NAMES[0x48] = "u_turn"` 확정 및 `ICON_TO_TURN_INFO[0x48] = 7` 매핑 (180° 급조향 없이 유턴 지점 앞 정지 감속 접근, 기존 `gate_active + sync_ok + b12_valid` 필수 유지).
- **문서 업데이트 (`README.md`)**: `v0.1` `[패치 pull]` 및 `v0.3.1` `VPN ON (100.102.10.10)` 실사용 시안(`preview_v031_git_vpn.png`) 추가.

## v0.5.1.0 (2026-12-29)
- **M-CAN 0.2초 거리 갱신 `sync=0` 글리치 홀드 (`ev9_mcan_bridge.py`)**:
  - `0x4CC`/`0x63E` 거리 단차 갱신 순간 발생하는 1프레임(약 `0.2초`) `sync=0` 끊김을 최대 `0.35초`(`SYNC_GLITCH_HOLD_S`) 동안 직전 유효 TBT 값으로 유지(`sync_held=true` 기록).
  - **Fail-Closed 즉시 해제 조건**: `gate=0`, 비활성/재탐색/종료 아이콘(`0x00/0x02/0x03/0x08/0x09`), `b[1..2] != 0000`, 아이콘 변경, 또는 `0.35초` 초과 시 즉시 해제.
- **`0x4CC = 0x51` 라벨 확정 정리 (`ev9_mcan_bridge.py`)**:
  - 2026-12-28 누적 감사(`15:16~15:17` 11건, `800→400m` → `0x2C 400→60m az=90°` 2단계 인계) 결과를 반영해 `ICON_NAMES[0x51]`을 `overpass_right_preview` → `overpass_right_far`로 정리 (`ti=-1` 안전 미매핑 유지).
- **합류차선 확장 시그니처 로그 전용 감지기 추가 (`apply_patch.py` → `carrot_serv.py`, 제어 영향 0%)**:
  - 전체 누적 386세그먼트(6.08시간) 마스터 감사에서 8/8 적중·오탐 0건으로 검증된 확장 합류 시그니처(`strict_3way` / `ext_hwy`: `vehicleNaviLaneCount 1→2+` · 도로등급 `LC` 전환 `2→1/2→0/0→2` · `leftLaneLine == 10` 백색 점선 개방)를 **제어 변수 일체 무변경, 로그 전용**으로 `/data/ev9_mcan_logs/merge_detect_YYYYMMDD.jsonl`에 기록 (5초 쿨다운, 일 1 MiB 상한, 예외 격리).
  - `v0.5.0.12 → v0.5.1.0` 자동 업그레이드 및 `--revert` 100% 바이트 단위 원복 지원.

## v0.5.1.1 (2026-12-30)
- **유턴(`0x48 → ti=7`) P1 근접 선점 누락 수정 (`apply_patch.py` → `carrot_serv.py`)**:
  - 2026-12-30 오전 실주행(`09:19`, `09:25`)에서 M-CAN 유턴 진입 직후 C-CAN 원거리 회전(`136m`, `508m`)에 덮어쓰이던 원인 수정 (`_mti in (1, 2, 3, 4)` → `(1, 2, 3, 4, 7)`).
- **일반도로 분기 비보호구역 하한 `55 km/h` 상향 (`apply_patch.py` → `carrot_serv.py`)**:
  - `not controlled_access`, `ti in (3, 4)`에서 `0x4E7` 보호구역(`0x10/20/30/50/60/B0`)이 아니고 `v_ego >= 50 km/h`일 때, `mcLim=40` 등 낮은 제한속도로 `43 km/h`대 과감속하던 현상을 해소해 하한 `55 km/h` 보장 (`60 km/h` 상한 및 비전 커브 `vturn` 유지).
- **`sync_held_count` 누적 카운터 추가 (`ev9_mcan_bridge.py`)**:
  - 0.2초 거리 갱신 `sync=0` 글리치 방어 누적 횟수를 IPC 스냅샷 및 주행 종료 JSONL(`evt="close"`)에 직접 기록.
- **구 `merge_detect` 정리 & 합류 자동화 백로그 추적**:
  - EV4 전용 `CS.vehicleNaviLaneCount` 기반 미동작 로거 코드를 `carrot_serv.py`에서 깔끔히 제거.
  - 합류 자동화(`0x4A3 LinkClass + 0x161 LL=6`, 현재 누적 **9/20건 · 오탐 0건 · 0.0초 동시 반응**)는 `rlog` 표본 20건·오탐 0건 달성 시 안전 가드와 함께 정식 단계적 반영 예정.

## v0.5.1.2 (2026-12-30)
- **W2 연속 반대방향 회전 깜빡이 잔광 보류 (`blink_source.py` / `blink_policy.py` / `blink_turn_journey.py` + `selfdrived.py`)**:
  - `hyundai_kick.py` 안전 불변식(`self.seen`, `fresh 0.4s`, `not (lb or rb)`) 무수정 유지.
  - 좌/우 깜빡이 잔광(`lamps_dark == False`) 중 `TurnJourney.pending` 조기 승격을 최대 `3.5s` 보류(`waiting_lamp_dark`) 후 소등 첫 프레임 즉시 점등 (운전자 개입·거리 이탈·`atc_type` 변경 시 즉시 폐기).
  - `selfdrived.py L778`: `<=43m` 직결 `"turn left" ↔ "turn right"` 전환 시 `audioTurn` 누락 방지.
- **Bus 0 `0x4DC` (`NEW_MSG_4DC`) 단독 추가 (`carstate.py` + `hyundai_canfd_generated.dbc`)**:
  - 481세그 100% 검증(`3,246/3,246f`) 완료된 GV80 PE 8B 램프 곡률 메시지 단독 구독 (`0x2D3`·`0x380` 미접촉).
- **유턴(`ti=7`) 좌측 포켓·좌깜빡이 + `0x48` 고속도로 루프 가드 (`carrot_serv.py`)**:
  - 일반도로(`not controlled_access`) 유턴 `ti=7`: `43~150m` `atc left`, `0~43m` `turn left` (감속 `stop_speed=1 km/h` 유지).
  - 고속도로/자동차전용도로(`naviMotorway` or `vehicleNaviControlledAccessRoad`)에서 M-CAN `0x48 (ti=7)` 차단.
- **브리지 `hb` 로깅 보강 (`ev9_mcan_bridge.py`)**:
  - 시동 OFF 전원 차단 시 `evt="close"` 미기록 대비, `hb` 및 이벤트 행에 `sync_held_count` 누적치 상시 기록.

## v0.5.2.0 (2026-12-30)

486세그(49개 루트) 전체 리플레이 감사 및 KovaPilot 교차 검증을 통과한 3대 주행 안정화 패치:

- **W6 직각 회전 전 잔여 `dS(gas)` 감속 억제 해소 (`carrot_serv.py` Fix A+B)**:
  - `hda_atc`/`atc`를 감속 중(`desired_speed < v_ego_kph`) 악셀 래치 분기에 편입하여 교차로 원거리 비감속 가속이 영구 래치되던 결함 제거.
  - 교차로 100m 이내(`xTI in (1, 2)`) 악셀 페달 해제 시 잔여 `gas_override_speed` 즉시 리셋.
  - 486세그 기준 잔여 억제 **34/34건(100%) 해소**, 운전자 능동 악셀 개입 **FP 0/126건**.
- **`0x1FA` (`CLUSTER_SPEED_LIMIT`, ISLW) 순수 Bus 0 제한속도 폴백 (`carstate.py`)**:
  - 일반국도·교차로 직후 `0x4A3 == 0` 공백 구간에서 Bus 0 `CLUSTER_SPEED_LIMIT.SPEED_LIMIT_1` (`0 < val < 127`)으로 자동 폴백 (M-CAN 무의존).
  - 486세그 × M-CAN `0x4E7` 교차 검증: 공백 복구율 **97.4%(2,313/2,374초)**, 정밀도 **99.66%**.
- **W7 정류장 이탈 버스 `mProb=0` SCC 팬텀 급정거 차단 (`radar_motion/controller.py` Strict Cut-out Guard G3+)**:
  - `d >= 20.0m` + 코바파일럿 정지차 이중 보호 **`scc.v_lead >= 4.0 m/s`** + 직전 1.5s Bus 1 주리드 이탈(`raw |co_y| >= 1.8m & |co_dp| >= 2.0m`) + 현 물리 지지 `>= 1.75m` + 비전 clear + `not _lane_change_active(model)` 6중 조건 충족 시에만 SCC 가상 리드(`tid=0`) 배제.
  - W7 팬텀 급정거 **17/17f(100%) 차단**, 전체 안전 이벤트 **0/840 무침해** (근거리·정지 선행차 완전 무간섭).
- **제외 유지**: W8(M-CAN 거리 보정 — 5Hz 중앙값 `+4.7m` 정상), W4(`dcurv` 코드 보정 — 비전 정책 출력 한계).

## v0.5.2.1 (2026-12-31)

`v0.5.2.0` 첫 실차 주행(`00000072`, 33세그) 감사 결과 반영 — W7 앞차 이탈 잔상 가드 보완:

- **W7 Strict G3+ 보완 (`radar_motion/controller.py`)**:
  - `_last_front_lead` 추적 창 **`0.5s → 2.0s`** 확장 (`12/31 09:37` 앞차 이탈 `1.00s` 시점 누락 해소).
  - 인접 차로 물리 지지(`fr_supp` `|y_rel| >= 1.50m & |d_path| >= 1.60m`, 자차로 `<1.50m` 트랙 부재, `d >= 20m`, `v_lead >= 4.0 m/s`, `vis_clear`, `not laneChangeActive`) 직접 거부 추가.
  - 누적 **EV9 501세그 전수 안전 검증**: 안전 이벤트 침해 **`0 / 844` (`0 / 28 tid==0`) 100% PASS**. `09:37` 후반 감속 심화 구간(`19/31f`) 및 `09:39` Phase B 잔상(`9/15f`) 차단 (Phase A 실차 급감속 `aT=-3.27` 100% 보존).
- **참고 (실차 검증 통과)**: `0x1FA` ISLW Bus 0 폴백 실차 복구율 `90.4%`·정밀도 `99.55%`, 합류 자동화 누적 **`10/10 TP · 0 FP`**, `0x162` 사이드 셀 EV9 실수신 `99.0~99.8%` 확인.

## v0.5.2.2 (2026-12-31)

`v0.5.2.1` 2~4차 실차 주행(누적 590 유효 EV9 세그먼트) 오프라인 검증 기반 4대 개선:

- **P1 연속 반대 회전 이중 영구 차단 해소 (`desire_helper.py`, `blink_tbt.py`)**:
  - `desire_helper.py`: `atc_type` 방향 전환 직전부터 이미 켜져 있던 잔여 깜빡이(590세그 23건, 16:54 좌회전→우분기 포함)에 대해 `self.atc_active=2` 및 `atc_lamp_conflict` 영구 래치를 방지하고 소등 시까지 일시 억제 (운전자 의도적 반대 취소 5/5건 100% 보존).
  - `blink_tbt.py`: `turnLeft` 잔여 프레임이 우회전/우분기 TBT(`xTI in (2,4)`)를 영구 취소하지 않도록 `desire == 'turnRight'`로 방향 한정.
- **P2 C-CAN `+25~30m` 거리 지연 시 M-CAN 근접 우선 보정 (`carrot_serv.py`)**:
  - **P2(A) 진입 지연 보정**: `vTI == _mti in (1,2,3,4)` & `0 < _mdist <= 60m` & `turn_dist - _mdist >= 15m` 시 M-CAN 정밀 거리 우선 채택 (576세그 18/18 정탐, 오전환 0건, 16:58 해소).
  - **P2(B) 통과 후 잔존 해제 (조향각 안전 가드 필수 포함)**: M-CAN 통과 후 C-CAN이 음수/근접 잔존 시 `|steeringAngleDeg| <= 20°` 직진 복귀 확인 후에만 해제 + `vehicle_navi_tbt_hold = None` 동시 초기화 (회전 중 조기 소등 0/51건, 16:47 4초 잔여 우깜빡이 제거).
- **P4-A 좌회전(`xTI=1`) 전용 상한 `+5 km/h` (`carrot_serv.py`)**:
  - 일반도로 좌회전(`x_turn_info == 1`)만 `min(turn_speed + 5, 35)` 적용 (우회전 `30 km/h` 100% 유지, 좁은 좌회전 24/24건 `vturn <= 35` 방어).
- **P4-B 코너 탈출(`limit_accel_in_turns`) 가속 제한 완화 (`turn_accel.py`, `longitudinal_planner.py`)**:
  - 6중 엄격 코너 탈출 가드(`15°<=|str|<=180°`, `str*sr<0 & |sr|>=8°/s`, `|cf|<0.85*|cc|`, `preview(>=5m)<0.90*|cc|`, `not sat`, `a_lat<=1.80`) 충족 시에만 `safety_ratio=0.85` + 2차 컴포트 테이퍼 해제 (원형 합가속 `2.55 m/s²` 및 3초 프리뷰 유지).
  - 590세그 실효 양가속 1,137프레임 FCW=0 / 급제동=0 / sat=0, `09:26` 진입·정점 & `09:46` 헤어핀 0건 간섭, `15:41` 탈출 `aMax +0.20~+0.61 m/s²` 개선.
- **제외 확정**: P3 (`0x4E7 0xB0` 과속방지턱 — 1,194건 중 `0x641` 거리 0건 0.00%, 주차 중 40분 고착으로 HOLD).


## v0.5.2.3 (2026-12-31)

누적 596세그 오프라인 검증 완료 — Q2 연속 반대방향 회전 락아웃 단축 + Q3 스쿨존 거리 비례 램프 감속:
- **Q2 (`desire_helper.py`)**: 순정내비 연속 반대방향 회전 시 10초 `turn_disable_count` 락아웃으로 조향이 막히던 문제(`15:35` 좌회전 7초 뒤 우회전 6.5초 미조향) 해소.
  - 반대방향 ATC 회전(`turn left`/`turn right`) + 경과 `>= 3.0s` + 조향각 `|steeringAngleDeg| < 45°` 충족 시 락아웃 즉시 해제(해제와 동시에 카운터 초기화로 회전 중 재잠금 방지). 동일 방향은 기존 `10.0s` 락아웃 유지.
  - 596세그 전수 검증: 반대방향 연속 회전 **9/9건 100% 복구 · 오탐(FP) 0건** (`14:44` `-51.0°` 안전 보류 후 `<45°` 해제, 초근접 `14:50`/`15:47` 포함).
- **Q3 (`carrot_serv.py`)**: 스쿨존(`CS.schoolZoneActive`) 200m 전방 평탄 `30 km/h` 조기 급감속(`14:46` `-1.37 m/s²` · 26초 서행) 해소.
  - `50.0 < CS.speedLimitDistance <= 250.0` 구간에 `calculate_current_speed(lmD, 30, autoNaviSpeedCtrlEnd, autoNaviSpeedDecelRate)` 거리 비례 램프 감속 적용, 그 외(`<= 50m`, `<= 0m`, `> 250m` 원거리 카메라 혼입) 즉시 `30 km/h` 고정.
  - 596세그 스쿨존 5/5건 단조감소(역점프 0건) · 진입(`<=20m`) 과속 **0/5건**.
- **보류/제외**: Q1 (`SideState` 1.0s 대기 단축 — `edge_available`이 이미 `+0.34s` 개방, 큐 단축 효과 `0.00s` 및 `ExistCounter` 단축 시 FP 1~2건으로 **HOLD**), Q4 (`LongPitch` — GM 전용, EV9 완전 NO-OP으로 **영구 제외**).

## v0.5.2.4 (2026-12-31)

당근웹 `[패치 pull]` 완료 시 재부팅 확인 팝업 및 원클릭 재부팅 추가 (`v0.5.2.3` 주행·제어 로직 동일):
- **`patch_pull.js` (`apply_patch.py`)**: `[패치 pull]` 성공(`ok === true`) 직후 당근파일럿 기본 `git pull`과 동일한 `appConfirm("지금 재부팅할까요?", { title: "재부팅" })` 모달 표시.
  - `[확인]` 클릭 시 `runTool("reboot")` (폴백 `POST /api/tools/start {"action": "reboot"}`) 호출로 Comma 4 즉시 재부팅, `[취소]` 클릭 시 재부팅 없이 닫힘. 패치 실패 시에는 팝업 미표시.

## v0.5.2.5 (2027-01-01)

Comma 4 (`mici`, `536×240` OLED) 전용 **EV9 시퀀셜 웰컴 라이팅 부팅 스피너** 통합 (순수 UI 전용 · 주행/제어/CAN/안전 로직 무변경 · 무재빌드):
- **`apply_patch.py` + `ev9_boot_spinner.gif`**: 당근웹 `[패치 pull]` 한 번으로 `openpilot/system/ui/spinner.py` 패치 및 `openpilot/selfdrive/assets/ev9_boot_spinner.gif` (`536×240`, 90프레임 4.5초 루프, 상단/하단 바 간격 `24px : 24px` 대칭) 자동 배포.
  - 단일 텍스처 스트리밍으로 메모리 점유 `< 1 MB`.
  - GIF 누락 또는 로드 실패·상위 버전 앵커 변경 시 기존 당근맨/Comma 순정 스피너로 **자동 폴백**하며, 나머지 주행/안전 패치는 중단 없이 정상 적용.
  - `--revert` 실행 시 `spinner.py` 원복 및 `ev9_boot_spinner.gif` 자동 삭제.

## v0.5.2.5.1 (2027-01-02)

`v0.5.2.5` EV9 부팅 스피너 실기 폴백 수정:
- **경로 불일치 해소 (`apply_patch.py`)**: `BASEDIR/selfdrive/assets/` 단독 조회 대신 `spinner.py` 상대 경로 + `BASEDIR/openpilot/selfdrive/assets/` + `BASEDIR/selfdrive/assets/` + `/data/carrot_patch/ev9_boot_spinner.gif` 4중 자동 탐색으로 수정.
- **`pyray` `update_texture` 버퍼 호환**: `rl.ffi.from_buffer("unsigned char[]", data)` 폴백 추가.
- **진단 로그**: `/tmp/ev9_boot_spinner.log`에 로드 결과/예외 1줄 기록 (`v0.5.2.5`에서 `v0.5.2.5.1` 자동 업그레이드 지원).

## v0.5.2.5.2 (2027-01-02)

`v0.5.2.5.1` 실기 로그(`/tmp/ev9_boot_spinner.log`) 기반 **`pyray` `const void *` 캐스트 수정**:
- **`_upload_ev9_frame` (`apply_patch.py`)**: `rl.update_texture(self._ev9_tex, rl.ffi.cast("void *", buf))`로 명시적 `void *` 포인터 캐스트 적용 (`TypeError` 해소, `v0.5.2.5` / `v0.5.2.5.1` → `v0.5.2.5.2` 자동 업그레이드 지원).

## v0.5.2.5.3 (2027-01-02)

EV9 부팅 스피너 실차 영상 확인 후 순정 클린 UI & 로딩바 동기화:
- **상단 `no network` / IP 라벨 제거**: EV9 웰컴 라이팅 화면에서 상단 텍스트 완전 제거.
- **하단 진행 문구(`Building compilation...`) 제거**: 정상 로딩 중에는 **블랙 OLED + EV9 실루엣 + 하단 슬림 로딩바**만 표시 (치명적 오류 텍스트 `self._wrapped_lines`만 폴백 보존).
- **로딩바 진행률 동기화**: `0% → 96%` 구간을 EV9 시퀀셜 라이팅 빌드업(`f06 → f54`)에 부드러운 보간(lerp)으로 동기화, `96% → 100%` 완료 직전에는 꺼지지 않고 풀 점등 상태로 미세하게 숨쉬는 글로우 유지.

## v0.5.2.6 (2027-01-02)

`ev9_mcan_bridge.py` **상시 무필터 고압축(`zstd`) M-CAN Raw 로거(`MCanRawZstdLogger`)** 내장 (주행·제어·`QL` 안전 불변식 100% 유지):
- **전 프레임 무필터 상시 기록**: M-CAN TBT 브리지가 정상 동작하는 동시에 `0x680` 등 미지 ID를 포함한 모든 M-CAN SLCAN 프레임을 Unix 타임스탬프와 함께 `/data/ev9_mcan_logs/raw_YYYYMMDD_HHMMSS.log.zst` (`zstd` 미존재 시 `.log.gz` 자동 폴백)로 실시간 압축 저장.
- **저장공간·전원 차단 안전장치**: 10분 단위 파일 분할, 10초 주기 스트림 플러시(시동 급차단 시 데이터 보존), 누적 **250 MiB 롤링 상한** + `/data` 여유 공간 **1 GiB 미만 시 자동 정리**, I/O 오류 발생 시 로거만 비활성화(TBT 브리지·`QL` 감시 무영향).
