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

## 버전 이력
- **`v0.1.1`**: 백그라운드 `git fetch` 중에도 `[패치 pull]`이 막히지 않도록 `repo_lock` 해제, 웹/Python 전용 패치 시 `prebuilt` 유지(불필요한 재빌드 방지), 실패 토스트에 실제 오류 내용 표시.
- **`v0.1`**: 이중깃풀 기본 뼈대 구축 (`install_on_comma.sh`, `apply_patch.py`, 당근웹 `[패치 pull]` 버튼 및 `[git pull]` 후 자동 재적용 훅).
