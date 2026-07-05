"""設定 LINE rich menu：一顆「開案」按鈕，點了等同傳「開案」給機器人 → 回自助開案精靈連結。

按鈕用 message action 送出文字「開案」，webhook 現成處理(line_webhook.py: text=='開案')，
故不需改任何後端邏輯。設定 default rich menu 是「對外」動作(每個 LINE 好友都會看到),
故本腳本由人手動執行、不在自動流程裡跑。

用法（在 design-trust-api 目錄）：
    uv run --with pillow python scripts/setup_richmenu.py            # 產生選單圖並設為預設
    uv run --with pillow python scripts/setup_richmenu.py --image my_menu.png   # 用自製圖(2500x843 或 2500x1686)
    uv run python scripts/setup_richmenu.py --list                   # 列出現有 rich menu
    uv run python scripts/setup_richmenu.py --delete <richMenuId>    # 刪除某個
    uv run python scripts/setup_richmenu.py --unset                  # 取消預設(還原無選單)

需要 settings.line_channel_access_token 已設。
"""
import argparse
import io
import os
import sys

import httpx

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])
from app.config import settings  # noqa: E402

API = "https://api.line.me/v2/bot"
DATA_API = "https://api-data.line.me/v2/bot"
W, H = 2500, 843  # compact rich menu
# 預設選單圖(滿版藍大字「開案」,設計版 B);--image 可覆蓋,都沒有才即時生成。
_DEFAULT_IMAGE = os.path.join(os.path.dirname(__file__), "assets", "richmenu_open_case.png")

_FONT_CANDIDATES = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Supplemental/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
]


def _headers(json=True):
    h = {"Authorization": f"Bearer {settings.line_channel_access_token}"}
    if json:
        h["Content-Type"] = "application/json"
    return h


def _require_token():
    if not settings.line_channel_access_token:
        sys.exit("ERROR: settings.line_channel_access_token 未設,無法呼叫 LINE API。")


def _generate_image() -> bytes:
    from PIL import Image, ImageDraw, ImageFont  # lazy: only when generating

    img = Image.new("RGB", (W, H), "#ffffff")
    d = ImageDraw.Draw(img)
    # 按鈕底
    d.rounded_rectangle([120, 150, W - 120, H - 150], radius=48, fill="#2563eb")
    font = None
    for p in _FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(p, 150, index=0)
            break
        except Exception:  # noqa: BLE001
            continue
    label = "＋ 開案"
    if font is None:
        font = ImageFont.load_default()
        label = "+ NEW PROJECT (Kai An)"
        print("⚠ 找不到中文字型,按鈕改用英文;或用 --image 提供自製圖。")
    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text(((W - tw) / 2, (H - th) / 2 - bbox[1]), label, fill="#ffffff", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def cmd_list():
    r = httpx.get(f"{API}/richmenu/list", headers=_headers(False), timeout=15)
    print(r.status_code, r.text)


def cmd_delete(rid):
    r = httpx.delete(f"{API}/richmenu/{rid}", headers=_headers(False), timeout=15)
    print("delete", rid, r.status_code, r.text or "(ok)")


def cmd_unset():
    r = httpx.delete(f"{API}/user/all/richmenu", headers=_headers(False), timeout=15)
    print("unset default", r.status_code, r.text or "(ok)")


def cmd_setup(image_path):
    body = {
        "size": {"width": W, "height": H},
        "selected": True,
        "name": "designtrust-open-case",
        "chatBarText": "開案 / 選單",
        "areas": [
            {
                "bounds": {"x": 0, "y": 0, "width": W, "height": H},
                # message action：點按＝使用者送出「開案」,webhook 現成處理回連結
                "action": {"type": "message", "text": "開案"},
            }
        ],
    }
    r = httpx.post(f"{API}/richmenu", headers=_headers(), json=body, timeout=20)
    if r.status_code != 200:
        sys.exit(f"建立 rich menu 失敗: {r.status_code} {r.text}")
    rid = r.json()["richMenuId"]
    print("richMenuId:", rid)

    # 圖片來源優先序:--image 指定 > repo 內建圖(設計版 B) > 即時生成(最後手段)
    src = image_path or (_DEFAULT_IMAGE if os.path.exists(_DEFAULT_IMAGE) else None)
    if src:
        with open(src, "rb") as f:
            png = f.read()
        ctype = "image/jpeg" if src.lower().endswith((".jpg", ".jpeg")) else "image/png"
        print("menu image:", src)
    else:
        png = _generate_image()
        ctype = "image/png"
        print("menu image: (即時生成)")
    r = httpx.post(f"{DATA_API}/richmenu/{rid}/content", headers={"Authorization": f"Bearer {settings.line_channel_access_token}", "Content-Type": ctype}, content=png, timeout=30)
    if r.status_code != 200:
        sys.exit(f"上傳選單圖失敗: {r.status_code} {r.text}")
    print("image uploaded")

    r = httpx.post(f"{API}/user/all/richmenu/{rid}", headers=_headers(False), timeout=15)
    if r.status_code != 200:
        sys.exit(f"設為預設失敗: {r.status_code} {r.text}")
    print("✅ 已設為預設 rich menu。所有好友的聊天視窗會出現「開案」按鈕。")
    print("   要還原：uv run python scripts/setup_richmenu.py --unset")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="自製選單圖路徑(2500x843 或 2500x1686)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--delete", metavar="RICHMENU_ID")
    ap.add_argument("--unset", action="store_true")
    a = ap.parse_args()
    _require_token()
    if a.list:
        cmd_list()
    elif a.delete:
        cmd_delete(a.delete)
    elif a.unset:
        cmd_unset()
    else:
        cmd_setup(a.image)


if __name__ == "__main__":
    main()
