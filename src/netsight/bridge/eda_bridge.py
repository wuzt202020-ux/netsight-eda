"""嘉立创EDA专业版（V4.1.60+）本地 CLI 桥接与画布实时高亮/指示标记/截图联动。"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from netsight.models import EvidenceRef

EXE_NAMES = (
    ("lceda-pro.exe", "easyeda-pro.exe")
    if os.name == "nt"
    else ("lceda-pro", "easyeda-pro")
)

LOCATE_AND_CAPTURE_JS = r"""
const args = __CLI__.args || {};
const targetSheetUuid = String(args.sheet_uuid || '');
const targetSheetName = String(args.sheet_name || '').toLowerCase();
const primitiveIds = Array.isArray(args.primitive_ids) ? args.primitive_ids.filter(Boolean) : [];
const markers = Array.isArray(args.markers) ? args.markers : [];
const capturePng = Boolean(args.capture_png);
const clearAfter = Boolean(args.clear_after);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 智能轮询等待工程与图页加载就绪（最长 15s，加载完成即刻推进）
let pages = [];
for (let attempt = 0; attempt < 30; attempt++) {
  try {
    const rawPages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (Array.isArray(rawPages) && rawPages.length) {
      pages = rawPages.map((p) => ({ uuid: p.uuid, name: p.name || p.title || '' }));
      break;
    }
  } catch (e) {}
  try {
    const info = await eda.dmt_Project.getCurrentProjectInfo();
    if (info && Array.isArray(info.data)) {
      const tmp = [];
      for (const brd of info.data) {
        const sch = brd && brd.schematic;
        const plist = sch && (sch.page || sch.pages);
        if (Array.isArray(plist)) {
          for (const p of plist) {
            tmp.push({ uuid: p.uuid, name: p.title || p.name || '' });
          }
        }
      }
      if (tmp.length) {
        pages = tmp;
        break;
      }
    }
  } catch (e) {}
  await sleep(500);
}
if (!pages.length) {
  throw new Error('等待超时：当前工程没有已加载的原理图图页');
}

let page = null;
if (targetSheetUuid) {
  page = pages.find((p) => String(p.uuid) === targetSheetUuid);
}
if (!page && targetSheetName) {
  page = pages.find((p) => String(p.name || '').toLowerCase() === targetSheetName);
}
if (!page) {
  page = pages[0];
}

const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
if (!tabId) {
  throw new Error('打开目标图页失败: ' + page.name);
}
try {
  await eda.dmt_EditorControl.activateDocument(tabId);
} catch (e) {}
await eda.dmt_EditorControl.waitForDocumentReady(page.uuid, 30000);
await sleep(800);

// 清理旧标记与选中
try { await eda.dmt_EditorControl.removeIndicatorMarkers(tabId); } catch (e) {}
try { await eda.sch_SelectControl.clearSelected(); } catch (e) {}

let selectedOk = false;
if (primitiveIds.length) {
  try {
    selectedOk = Boolean(await eda.sch_SelectControl.doSelectPrimitives(primitiveIds));
  } catch (e) {
    selectedOk = false;
  }
}

let markersOk = false;
let zoomedOk = false;
let zoomBounds = null;
if (markers.length) {
  markersOk = Boolean(
    await eda.dmt_EditorControl.generateIndicatorMarkers(
      markers,
      { r: 255, g: 56, b: 56, alpha: 255 },
      4,
      false,
      tabId
    )
  );
  // 计算命中坐标包围盒，使用 zoomToRegion 拉近到清晰的特写视口
  const pts = markers.filter((m) => typeof m.x === 'number' && typeof m.y === 'number');
  if (pts.length) {
    let minX = pts[0].x, maxX = pts[0].x, minY = pts[0].y, maxY = pts[0].y;
    for (const p of pts) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    const spanX = maxX - minX;
    const spanY = maxY - minY;
    const padX = Math.max(190, spanX * 0.25);
    const padY = Math.max(130, spanY * 0.28);
    const left = minX - padX;
    const right = maxX + padX;
    const top = maxY + padY;
    const bottom = minY - padY;
    zoomBounds = { left, right, top, bottom };
    try {
      zoomedOk = Boolean(await eda.dmt_EditorControl.zoomToRegion(left, right, top, bottom, tabId));
    } catch (e) {
      zoomedOk = false;
    }
    if (!zoomedOk) {
      try {
        const cx = (minX + maxX) / 2;
        const cy = (minY + maxY) / 2;
        zoomedOk = Boolean(await eda.dmt_EditorControl.zoomTo(cx, cy, 240, tabId));
      } catch (e) {
        zoomedOk = false;
      }
    }
  }
} else if (selectedOk) {
  zoomedOk = Boolean(await eda.dmt_EditorControl.zoomToSelectedPrimitives(tabId));
} else {
  zoomedOk = Boolean(await eda.dmt_EditorControl.zoomToAllPrimitives(tabId));
}

await sleep(1200);

let imageB64 = '';
let imageMime = '';
let imageSize = 0;
if (capturePng) {
  const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
  if (blob) {
    imageSize = blob.size || 0;
    imageMime = blob.type || 'image/png';
    imageB64 = await new Promise((res) => {
      const fr = new FileReader();
      fr.onload = () => res(String(fr.result || '').split(',')[1] || '');
      fr.readAsDataURL(blob);
    });
  }
}

if (clearAfter) {
  try { await eda.dmt_EditorControl.removeIndicatorMarkers(tabId); } catch (e) {}
  try { await eda.sch_SelectControl.clearSelected(); } catch (e) {}
}

return {
  ok: true,
  tabId,
  sheetUuid: page.uuid,
  sheetName: page.name,
  selectedCount: primitiveIds.length,
  selectedOk,
  markerCount: markers.length,
  markersOk,
  zoomedOk,
  zoomBounds,
  imageMime,
  imageSize,
  imageB64,
};
"""


def resolve_lceda_exe() -> str:
    """自动定位本机嘉立创 EDA 专业版可执行文件路径。"""
    env_bin = os.environ.get("LCEDA_BIN", "").strip()
    if env_bin:
        if Path(env_bin).is_file():
            return env_bin
        raise FileNotFoundError(f"环境变量 LCEDA_BIN 指向不存在的文件: {env_bin}")

    for name in EXE_NAMES:
        found = shutil.which(name)
        if found:
            return found

    candidates: list[Path] = []
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "lceda-pro" / "lceda-pro.exe")
        candidates.extend(
            [
                Path("C:/Program Files/lceda-pro/lceda-pro.exe"),
                Path("C:/Program Files (x86)/lceda-pro/lceda-pro.exe"),
                Path("C:/Program Files/EasyEDA-Pro/easyeda-pro.exe"),
            ]
        )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                Path("/Applications/lceda-pro.app/Contents/MacOS/lceda-pro"),
                Path("/Applications/EasyEDA-Pro.app/Contents/MacOS/easyeda-pro"),
            ]
        )
    else:
        candidates.extend([Path("/opt/lceda-pro/lceda-pro"), Path("/usr/bin/lceda-pro")])

    for c in candidates:
        if c.is_file():
            return str(c)

    raise FileNotFoundError("未找到嘉立创EDA专业版客户端（需 V4.1.60+），请安装或设置 LCEDA_BIN。")


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.pop("NODE_OPTIONS", None)
    return env


def build_indicator_markers(evidences: list[EvidenceRef], radius: float = 34.0) -> list[dict[str, Any]]:
    """从标准 EvidenceRef 列表生成嘉立创 EDA 指示标记对象数组（红圈 + 中心点）。"""
    markers: list[dict[str, Any]] = []
    seen_xy: set[tuple[float, float]] = set()
    for ev in evidences:
        if ev.x is None or ev.y is None:
            continue
        key = (round(float(ev.x), 2), round(float(ev.y), 2))
        if key in seen_xy:
            continue
        seen_xy.add(key)
        markers.append({"type": "circle", "x": float(ev.x), "y": float(ev.y), "r": float(radius)})
        markers.append({"type": "point", "x": float(ev.x), "y": float(ev.y)})
    return markers


class LcedaBridge:
    """嘉立创 EDA 本地桥接客户端：支持探测、会话管理、画布高亮与证据截图。"""

    def __init__(self, executable: str | None = None) -> None:
        self._exe = executable

    @property
    def executable(self) -> str:
        if not self._exe:
            self._exe = resolve_lceda_exe()
        return self._exe

    def call_cli(self, args: list[str], timeout_sec: float = 90.0) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": _clean_env(),
            "timeout": timeout_sec,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([self.executable, *args], **kwargs)
        stdout = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        start = stdout.find("{")
        if start >= 0:
            try:
                obj = json.loads(stdout[start:])
                if isinstance(obj, dict) and "ok" in obj:
                    return obj
            except json.JSONDecodeError:
                pass
        return {"ok": proc.returncode == 0, "value": stdout, "stderr": stderr}

    def doctor(self) -> dict[str, Any]:
        return self.call_cli(["doctor"], timeout_sec=20.0)

    def list_sessions(self) -> list[dict[str, Any]]:
        res = self.call_cli(["session", "list"], timeout_sec=20.0)
        if not res.get("ok") or not isinstance(res.get("value"), list):
            return []
        return [s for s in res["value"] if isinstance(s, dict) and s.get("status") == "alive"]

    def open_project(self, project_path: str | Path | None = None, headless: bool = False) -> dict[str, Any]:
        cmd = ["open"]
        if project_path is not None:
            p = Path(project_path).expanduser().resolve()
            if p.is_dir():
                idx = sorted(p.glob("*.eprj3"))
                if not idx:
                    raise FileNotFoundError(f"目录下未找到 .eprj3 索引文件: {p}")
                p = idx[0]
            cmd.extend(["--path", str(p).replace("\\", "/")])
        if headless:
            cmd.extend(["--headless", "true"])
        return self.call_cli(cmd, timeout_sec=60.0)

    def close_session(self, session_id: str, destroy: bool = True) -> dict[str, Any]:
        cmd = ["session", "close", "--session", session_id]
        if destroy:
            cmd.append("--destroy")
        return self.call_cli(cmd, timeout_sec=20.0)

    def invoke(
        self,
        code: str,
        *,
        session_id: str,
        args: dict[str, Any] | None = None,
        timeout_ms: int = 90000,
    ) -> dict[str, Any]:
        cmd = [
            "invoke",
            "--session",
            session_id,
            "--ext-uuid",
            "eda",
            "--timeout",
            str(timeout_ms),
            "--code",
            code,
        ]
        if args is not None:
            cmd.extend(["--args", json.dumps(args, ensure_ascii=False)])
        return self.call_cli(cmd, timeout_sec=(timeout_ms / 1000.0) + 15.0)

    def locate_and_capture(
        self,
        evidences: list[EvidenceRef],
        *,
        project_path: str | Path | None = None,
        screenshot_path: str | Path | None = None,
        session_id: str | None = None,
        clear_after: bool = False,
        headless: bool = False,
        radius: float = 34.0,
        close_temp_session: bool = False,
    ) -> dict[str, Any]:
        """在嘉立创 EDA 中打开目标图页、高亮选中图元、绘制红圈指示标记并可选保存截图。"""
        if not evidences:
            return {"ok": False, "error": "没有可定位的证据坐标"}

        # 选定首个证据对应的图页，并过滤出该图页上的所有命中证据
        primary = evidences[0]
        sheet_evidences = [
            e
            for e in evidences
            if (primary.sheet_uuid and e.sheet_uuid == primary.sheet_uuid)
            or (primary.sheet_name and e.sheet_name.lower() == primary.sheet_name.lower())
        ] or [primary]

        primitive_ids = list(dict.fromkeys(e.primitive_id for e in sheet_evidences if e.primitive_id))
        markers = build_indicator_markers(sheet_evidences, radius=radius)

        opened_temp_session = False
        sid = session_id
        if not sid:
            if project_path is not None:
                opened = self.open_project(project_path, headless=headless)
                if not opened.get("ok"):
                    return {"ok": False, "error": f"打开工程失败: {opened}"}
                sid = str(opened["value"]["sessionId"])
                opened_temp_session = True
            else:
                sessions = self.list_sessions()
                if len(sessions) == 1:
                    sid = str(sessions[0]["sessionId"])
                else:
                    return {
                        "ok": False,
                        "error": f"需提供 project_path 或 session_id（当前活动会话数: {len(sessions)}）",
                    }

        try:
            res = self.invoke(
                LOCATE_AND_CAPTURE_JS,
                session_id=sid,
                args={
                    "sheet_uuid": primary.sheet_uuid,
                    "sheet_name": primary.sheet_name,
                    "primitive_ids": primitive_ids,
                    "markers": markers,
                    "capture_png": bool(screenshot_path),
                    "clear_after": clear_after,
                },
                timeout_ms=90000,
            )
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error") or res}

            val = res.get("value") or {}
            saved_screenshot = None
            b64 = val.pop("imageB64", "")
            if screenshot_path and b64:
                out_p = Path(screenshot_path).expanduser().resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_bytes(base64.b64decode(b64))
                saved_screenshot = str(out_p)

            return {
                "ok": True,
                "session_id": sid,
                "sheet_name": val.get("sheetName"),
                "sheet_uuid": val.get("sheetUuid"),
                "selected_count": val.get("selectedCount", 0),
                "selected_ok": val.get("selectedOk", False),
                "marker_count": val.get("markerCount", 0),
                "markers_ok": val.get("markersOk", False),
                "zoomed_ok": val.get("zoomedOk", False),
                "zoom_bounds": val.get("zoomBounds"),
                "screenshot_path": saved_screenshot,
                "image_size": val.get("imageSize", 0),
            }
        finally:
            if opened_temp_session and sid and (clear_after or headless or close_temp_session):
                self.close_session(sid, destroy=True)
