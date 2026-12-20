#!/usr/bin/env bash
# Comma 4 최초 1회 설치 스크립트 (SSH 또는 당근웹 터미널에서 실행)
# 설치 후에는 당근웹 [Git Commands] > [git pull] 옆의 [패치 pull] 버튼으로 클릭 한 번에 업데이트됩니다.
set -euo pipefail

PATCH_URL="${CARROT_PATCH_URL:-https://github.com/anggama-gif/carrot-2024EV9-patch.git}"
PATCH_DIR="${CARROT_PATCH_DIR:-/data/carrot_patch}"
OPENPILOT_DIR="${OPENPILOT_DIR:-/data/openpilot}"

if [ -d "$PATCH_DIR/.git" ]; then
  git -C "$PATCH_DIR" fetch origin
  git -C "$PATCH_DIR" reset --hard origin/main
else
  git clone "$PATCH_URL" "$PATCH_DIR"
fi

python3 "$PATCH_DIR/apply_patch.py" --repo "$OPENPILOT_DIR" --revert || true
python3 "$PATCH_DIR/apply_patch.py" --repo "$OPENPILOT_DIR" --check
python3 "$PATCH_DIR/apply_patch.py" --repo "$OPENPILOT_DIR"
echo "설치 완료! 당근웹 [Git Commands]에서 [패치 pull] 버튼을 확인하세요."
