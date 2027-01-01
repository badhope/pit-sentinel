#!/usr/bin/env python3
"""从交互原型重建后端同源前端 web/index.html。

用法：
  python3 tools/build_web.py [原型HTML路径]

默认读取仓库内 prototype/index.html（源交互原型），
将原型中的 `../web/assets/` 贴图/模型与 Three.js 替换为 `web/` 根目录下
本地相对路径，并注入 pitsentinel-backend 标记。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_SRC = BASE / "prototype" / "index.html"
OUT = BASE / "web" / "index.html"

REPLACEMENTS = {
    # 原型里的贴图/模型统一放在 web/assets；构建时改为 web 根目录下的 ./assets/。
    "../web/assets/": "./assets/",
    "https://fastly.jsdelivr.net/npm/cannon-es@0.20.0/dist/cannon-es.js": "./vendor/cannon-es.js",
    "https://fastly.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js": "./vendor/echarts.min.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/build/three.module.js": "./vendor/three.module.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/loaders/GLTFLoader.js": "./vendor/addons/loaders/GLTFLoader.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/environments/RoomEnvironment.js": "./vendor/addons/environments/RoomEnvironment.js",
    "https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/": "./vendor/addons/",
}


INCLUDE_RE = re.compile(r"/\* @include:([^ ]+) \*/")


def render(src_path: Path = DEFAULT_SRC, *, replacements: bool = True, backend_marker: bool = True) -> str:
    """展开 prototype/src 模块并生成单文件 HTML。

    prototype/index.html 是模块化外壳（styles.css / app.js / twin.js 通过 @include 引入）；
    web/index.html 使用本地贴图与 vendor 依赖并注入后端标记；
    静态发布产物只展开模块、保留本地相对资源路径，不注入后端标记。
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