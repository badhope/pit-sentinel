#!/usr/bin/env python3
"""从交互原型重建后端同源前端 web/index.html。

用法：
  python3 tools/build_web.py [原型HTML路径]

默认读取仓库内 prototype/index.html（源交互原型），
将贴图与 Three.js 替换为本地路径，并注入 pitsentinel-backend 标记。
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_SRC = BASE / "prototype" / "index.html"
OUT = BASE / "web" / "index.html"

REPLACEMENTS = {
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/CqSAbgDz6oAvt0x9gOAcefumnzf": "./assets/soil_texture_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/G6x7b4hV6oIhcXxuXnfcWNXRnpg": "./assets/pit_wall_texture_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/M5aZbKYfOo7ns5xzcQHccombnne": "./assets/site_backdrop_day_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Bbo1b9bmHoFDCvxJpnrcm2QlnCc": "./assets/site_backdrop_night_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/ItWDb4BGSo5EYXxK5GocNKf4ngb": "./assets/cam01_bg.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/NXipbRX1boJ6UpxvsGRckTthndc": "./assets/cam02_bg.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Wz40bayAHo0HoQxkh2ucUkUsn8K": "./assets/cam03_bg.jpg",
    "https://fastly.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js": "./vendor/echarts.min.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/build/three.module.js": "./vendor/three.module.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/loaders/GLTFLoader.js": "./vendor/addons/loaders/GLTFLoader.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/environments/RoomEnvironment.js": "./vendor/addons/environments/RoomEnvironment.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/": "./vendor/addons/",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Xd5tbEztHotX2RxtevycBCymnzt": "./assets/models/excavator-light.glb",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/P85lbAkQ6oQk7ixKi9wcx5mrnEb": "./assets/models/dump-truck.glb",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/UVAsbOwI2oozBhx5yanc645LnXb": "./assets/models/worker-line.glb",
}


def build(src_path: Path = DEFAULT_SRC) -> Path:
    html = src_path.read_text(encoding="utf-8")
    if '<meta name="pitsentinel-backend"' not in html:
        for charset in ('<meta charset="UTF-8">', '<meta charset="utf-8">'):
            if charset in html:
                html = html.replace(charset, charset + '\n<meta name="pitsentinel-backend" content="1">', 1)
                break
    for remote, local in REPLACEMENTS.items():
        html = html.replace(remote, local)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    src = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_SRC
    out = build(src)
    print(f"built {out} from {src}")