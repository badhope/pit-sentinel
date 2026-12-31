#!/usr/bin/env python3
"""从交互原型重建后端同源前端 web/index.html。

用法：
  python3 tools/build_web.py [原型HTML路径]

默认读取仓库内 prototype/index.html（源交互原型），
将贴图与 Three.js 替换为本地路径，并注入 pitsentinel-backend 标记。
"""
from __future__ import annotations

import re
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
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/QaBub5q8XoQ1ybxDj4echgFQn4f": "./assets/env_day_equirect.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/LoGVbR7lSosV2xx1ntzcP05anmb": "./assets/env_night_equirect.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/IjVabkXjCosXBSxQSn6cZY8pnUc": "./assets/corrugated_metal_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/PJhgbX97pobVaWxOpl8cp4KanWb": "./assets/concrete_pad_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/G3RYbjgMVo77iXxhdHacK497nve": "./assets/soil_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/QdBRbetOcoiIRtxwCt2cO7dQnI9": "./assets/soil_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/SPZKbUeMkoR8zIxCtlochAkFncc": "./assets/wall_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/C5FDbOsEIoaLEIxceQZcUt5Jnhg": "./assets/wall_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/JaGFb3EfjodtpxxTWVscV1e3n7g": "./assets/corrugated_metal_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/HdhYbCdH8owVDEx2bYvcrTfNntd": "./assets/corrugated_metal_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/IjPtb4EaVoFCgox5HdXcyg8xnpb": "./assets/concrete_pad_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/IGO2btahko3KowxzU3bcP3qSnPg": "./assets/concrete_pad_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/NbugbwZL8okvlmxX5ldcEffnnmc": "./assets/gravel_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/DUiyb0ostoC1BSx4r3rck5T3nBg": "./assets/dust_net_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/ASxfbWyppoqZ70xP1Yuc77Kzncf": "./assets/asphalt_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Of61bGr9ioSZlZxFl2dcyuEWnof": "./assets/steel_plate_opt.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/U4bcbZ7FVoQ4bFxAB2xc7eAEnoc": "./assets/gravel_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/JsKBbhYQzopi2QxwpOgc7x5KnCh": "./assets/gravel_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/OS4Nb0dkUooweLxY0HjciyRInog": "./assets/dust_net_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/FdWFb0GXaoBXFUxbA7OcdDdincf": "./assets/dust_net_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/XkSabWW6eoWl8YxM8SecexacnZe": "./assets/asphalt_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/DFbVbBONqo0aaIxKXfIcYgTynbg": "./assets/asphalt_rough.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/UHKSbGdfgoac3sx3qduckrkSnrf": "./assets/steel_plate_normal.jpg",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/AqsBb8Jf5oiEYtxjW1rcvJIMnPf": "./assets/steel_plate_rough.jpg",
    "https://fastly.jsdelivr.net/npm/cannon-es@0.20.0/dist/cannon-es.js": "./vendor/cannon-es.js",
    "https://fastly.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js": "./vendor/echarts.min.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/build/three.module.js": "./vendor/three.module.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/loaders/GLTFLoader.js": "./vendor/addons/loaders/GLTFLoader.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/environments/RoomEnvironment.js": "./vendor/addons/environments/RoomEnvironment.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/": "./vendor/addons/",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Xd5tbEztHotX2RxtevycBCymnzt": "./assets/models/excavator-light.glb",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/P85lbAkQ6oQk7ixKi9wcx5mrnEb": "./assets/models/dump-truck.glb",
    "https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/UVAsbOwI2oozBhx5yanc645LnXb": "./assets/models/worker-line.glb",
}


INCLUDE_RE = re.compile(r"/\* @include:([^ ]+) \*/")


def render(src_path: Path = DEFAULT_SRC, *, replacements: bool = True, backend_marker: bool = True) -> str:
    """展开 prototype/src 模块并生成单文件 HTML。

    prototype/index.html 是模块化外壳（styles.css / app.js / twin.js 通过 @include 引入）；
    web/index.html 使用本地贴图与 vendor 依赖并注入后端标记；
    静态发布产物只展开模块、保留远端字体/贴图 URL，不注入后端标记。
    """
    html = src_path.read_text(encoding="utf-8")
    src_dir = src_path.parent
    def _inc(m: re.Match[str]) -> str:
        rel = m.group(1).strip()
        target = (src_dir / rel).resolve()
        if not target.is_file():
            raise FileNotFoundError(f"include 文件不存在：{rel}")
        return target.read_text(encoding="utf-8")
    html = INCLUDE_RE.sub(_inc, html)
    if backend_marker and '<meta name="pitsentinel-backend"' not in html:
        for charset in ('<meta charset="UTF-8">', '<meta charset="utf-8">'):
            if charset in html:
                html = html.replace(charset, charset + '\n<meta name="pitsentinel-backend" content="1">', 1)
                break
    if replacements:
        for remote, local in REPLACEMENTS.items():
            html = html.replace(remote, local)
    return html


def build(src_path: Path = DEFAULT_SRC) -> Path:
    html = render(src_path, replacements=True, backend_marker=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    return OUT


def build_static(src_path: Path, out_path: Path) -> Path:
    """生成可独立发布的单文件 HTML（模块展开、远端资源保持）。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render(src_path, replacements=False, backend_marker=False), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--static-out" in args:
        out_path = Path(args[args.index("--static-out") + 1]).resolve()
        out = build_static(DEFAULT_SRC, out_path)
        print(f"built static {out}")
    else:
        src = Path(args[0]).resolve() if args else DEFAULT_SRC
        out = build(src)
        print(f"built {out} from {src}")