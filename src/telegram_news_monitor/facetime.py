from __future__ import annotations

import asyncio
import logging
import os
import re
import shlex
import sys
import time
from pathlib import Path

log = logging.getLogger("telegram_news_monitor.facetime")

_PHONE = re.compile(r"^\+?[0-9][0-9 \-]{5,}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def facetime_url(target: str, *, audio: bool = True) -> str:
    raw = target.strip()
    scheme = "facetime-audio" if audio else "facetime"
    if _EMAIL.fullmatch(raw):
        return f"{scheme}://{raw}"
    if _PHONE.fullmatch(raw):
        digits = re.sub(r"\D", "", raw)
        return f"{scheme}://+{digits}"
    raise ValueError("FaceTime 联系人只能是手机号或邮箱，例如 +8613800138000")


def mask_label(target: str) -> str:
    raw = target.strip()
    if len(raw) <= 3:
        return "***"
    return f"{raw[:-3]}***"


_CLICK_APP = Path.home() / "Applications" / "允许通话.app"
_CLICK_BIN = _CLICK_APP / "Contents" / "MacOS" / "允许通话"
_WORKER_DIR = Path.home() / "Library" / "Application Support" / "telegram_news_monitor"
_WORKER_COMMAND = _WORKER_DIR / "facetime-worker.command"
_QUEUE = _WORKER_DIR / "queue"
_worker_lock = asyncio.Lock()


def call_failure_reason(output: str) -> str:
    if output == "untrusted":
        return (
            "还不能自动点「直接以呼叫」。"
            "请到系统设置的辅助功能里打开「终端」的开关。"
        )
    return "呼叫没有接通。屏幕上的「直接以呼叫」没有被点到，通话没有开始。"


def mask_target(target: str) -> str:
    raw = target.strip()
    if "@" in raw:
        name, _, domain = raw.partition("@")
        return f"{name[:2]}***@{domain}"
    digits = re.sub(r"\D", "", raw)
    if len(digits) <= 4:
        return "****"
    return f"+{digits[:2]}****{digits[-2:]}"


_PRESS_SWIFT = r"""
import AppKit
import ApplicationServices
import Foundation

let digits = ProcessInfo.processInfo.environment["FACETIME_DIGITS"] ?? ""

if CommandLine.arguments.contains("check") {
  let trusted = AXIsProcessTrusted()
  print(trusted ? "trusted" : "untrusted")
  exit(trusted ? 0 : 2)
}

if CommandLine.arguments.contains("locate") {
  if let banner = facetimeBanner(), let rect = frame(of: banner) {
    let point = callPoint(in: rect)
    print("banner \(Int(rect.minX)) \(Int(rect.minY)) \(Int(rect.width)) \(Int(rect.height))")
    print("point \(Int(point.x)) \(Int(point.y))")
    exit(0)
  }
  print("no-banner")
  exit(1)
}

if CommandLine.arguments.contains("debug") {
  let running = NSWorkspace.shared.runningApplications
  for application in running {
    let ident = application.bundleIdentifier ?? ""
    if ident.contains("aceTime") || ident.contains("otification") || ident.contains("hone") || ident.contains("ontrol") {
      let found = windows(of: application)
      print("APP \(ident) pid=\(application.processIdentifier) windows=\(found.count)")
      for window in found {
        print("  WIN \(blob(window))")
        func walk(_ el: AXUIElement, _ depth: Int) {
          if depth > 6 { return }
          let role = text(el, kAXRoleAttribute)
          let label = blob(el)
          if role == "AXButton" || label.contains("呼叫") || label.contains("Call") || label.contains("点此") {
            print(String(repeating: " ", count: depth) + " \(role) \(label)")
          }
          for child in kids(el) { walk(child, depth + 1) }
        }
        walk(window, 2)
      }
    }
  }
  exit(0)
}

func kids(_ el: AXUIElement) -> [AXUIElement] {
  var value: CFTypeRef?
  if AXUIElementCopyAttributeValue(el, kAXChildrenAttribute as CFString, &value) != .success { return [] }
  return value as? [AXUIElement] ?? []
}

func text(_ el: AXUIElement, _ attr: String) -> String {
  var value: CFTypeRef?
  if AXUIElementCopyAttributeValue(el, attr as CFString, &value) != .success { return "" }
  return value as? String ?? ""
}

func blob(_ el: AXUIElement) -> String {
  text(el, kAXDescriptionAttribute) + " " + text(el, kAXTitleAttribute)
}

func onlyDigits(_ source: String) -> String {
  source.filter(\.isNumber)
}

func apps(_ ids: [String]) -> [NSRunningApplication] {
  NSWorkspace.shared.runningApplications.filter { ids.contains($0.bundleIdentifier ?? "") }
}

func windows(of application: NSRunningApplication) -> [AXUIElement] {
  let element = AXUIElementCreateApplication(application.processIdentifier)
  var value: CFTypeRef?
  if AXUIElementCopyAttributeValue(element, kAXWindowsAttribute as CFString, &value) != .success { return [] }
  return value as? [AXUIElement] ?? []
}

func connected(_ el: AXUIElement) -> Bool {
  let label = blob(el)
  let hints = ["FaceTime 音频", "FaceTime Audio", "正在呼叫", "正在响铃", "结束通话", "挂断", "End Call", "静音", "Mute"]
  if hints.contains(where: { label.contains($0) }) { return true }
  for child in kids(el) where connected(child) { return true }
  return false
}

func hasEnd(_ el: AXUIElement, _ depth: Int) -> Bool {
  if depth > 8 { return false }
  let label = blob(el)
  if text(el, kAXRoleAttribute) == "AXButton" && (label.contains("结束") || label.contains("End")) { return true }
  for child in kids(el) where hasEnd(child, depth + 1) { return true }
  return false
}

func asksToClick(_ el: AXUIElement, _ depth: Int) -> Bool {
  if depth > 12 { return false }
  let label = blob(el)
  if label.contains("点按以呼叫") || label.contains("点此以呼叫") || label.contains("直接以呼叫") || label.contains("直接呼叫") || label.lowercased().contains("click to call") { return true }
  for child in kids(el) where asksToClick(child, depth + 1) { return true }
  return false
}

func liveCall(_ el: AXUIElement, _ depth: Int) -> Bool {
  if depth > 14 { return false }
  let ident = text(el, kAXIdentifierAttribute)
  let label = blob(el)
  if ident == "FACETIME_NOTIFICATION" || label.contains("FaceTime通知") {
    if asksToClick(el, 0) { return false }
    if hasEnd(el, 0) { return true }
  }
  if label.contains("正在呼叫") || label.contains("正在响铃") || label.contains("结束通话") { return true }
  for child in kids(el) where liveCall(child, depth + 1) { return true }
  return false
}

func callIsUp() -> Bool {
  for application in apps(["com.apple.notificationcenterui", "com.apple.FaceTime", "com.apple.mobilephone"]) {
    if liveCall(AXUIElementCreateApplication(application.processIdentifier), 0) { return true }
  }
  return false
}

func bannerButton(in el: AXUIElement) -> AXUIElement? {
  if text(el, kAXIdentifierAttribute) == "FACETIME_NOTIFICATION" {
    return pressableCall(in: el)
  }
  for child in kids(el) {
    if let found = bannerButton(in: child) { return found }
  }
  return nil
}

func isCallLabel(_ label: String) -> Bool {
  let folded = label.lowercased()
  if label.contains("视频") || folded.contains("video") { return false }
  if label.contains("关闭") || folded.contains("close") || label.contains("取消") || folded.contains("cancel") { return false }
  if label.contains("拒绝") || folded.contains("decline") { return false }
  if label == "呼叫" || label == "Call" { return true }
  if label.contains("点此以呼叫") || label.contains("直接以呼叫") || label.contains("直接呼叫") || folded.contains("click to call") { return true }
  if label.contains("呼叫") || folded.contains("call") { return true }
  return false
}

func pressableCall(in el: AXUIElement) -> AXUIElement? {
  let role = text(el, kAXRoleAttribute)
  let label = text(el, kAXDescriptionAttribute) + " " + text(el, kAXTitleAttribute)
  if role == "AXButton" && isCallLabel(label) { return el }
  for child in kids(el) {
    if let found = pressableCall(in: child) { return found }
  }
  return nil
}

func audioCallAction(in el: AXUIElement) -> (AXUIElement, String)? {
  if text(el, kAXRoleAttribute) == "AXButton" {
    let label = blob(el)
    let video = label.contains("视频") || label.contains("Video")
    if !video {
      var actions: CFArray?
      if AXUIElementCopyActionNames(el, &actions) == .success {
        for name in actions as? [String] ?? [] where name.hasPrefix("Name:Call") {
          let numbers = onlyDigits(label)
          if digits.count >= 4 && numbers.contains(String(digits.suffix(8))) { return (el, name) }
          if numbers.count < 6 { return (el, name) }
        }
      }
    }
  }
  for child in kids(el) {
    if let found = audioCallAction(in: child) { return found }
  }
  return nil
}

let bannerAppIDs = [
  "com.apple.notificationcenterui",
  "com.apple.UserNotificationCenter",
  "com.apple.facetime.NotificationService",
  "com.apple.facetime.NotificationViewBridgeService",
  "com.apple.FaceTime.FaceTimeNotificationExtension",
]

func bannerElement(in el: AXUIElement) -> AXUIElement? {
  if text(el, kAXIdentifierAttribute) == "FACETIME_NOTIFICATION" { return el }
  for child in kids(el) {
    if let found = bannerElement(in: child) { return found }
  }
  return nil
}

func frame(of el: AXUIElement) -> CGRect? {
  var positionValue: CFTypeRef?
  var sizeValue: CFTypeRef?
  guard AXUIElementCopyAttributeValue(el, kAXPositionAttribute as CFString, &positionValue) == .success,
        AXUIElementCopyAttributeValue(el, kAXSizeAttribute as CFString, &sizeValue) == .success,
        let positionValue, let sizeValue,
        CFGetTypeID(positionValue) == AXValueGetTypeID(),
        CFGetTypeID(sizeValue) == AXValueGetTypeID() else { return nil }
  var position = CGPoint.zero
  var size = CGSize.zero
  guard AXValueGetValue(positionValue as! AXValue, .cgPoint, &position),
        AXValueGetValue(sizeValue as! AXValue, .cgSize, &size),
        size.width >= 160, size.height >= 48 else { return nil }
  return CGRect(origin: position, size: size)
}

func callPoint(in rect: CGRect) -> CGPoint {
  // The green phone button sits on the right of the banner, above the close mark.
  CGPoint(x: rect.maxX - rect.width * 0.13, y: rect.minY + rect.height * 0.38)
}

func facetimeBanner() -> AXUIElement? {
  for application in apps(["com.apple.notificationcenterui"]) {
    if let banner = bannerElement(in: AXUIElementCreateApplication(application.processIdentifier)) {
      return banner
    }
  }
  return nil
}

func click(_ point: CGPoint) {
  let source = CGEventSource(stateID: .hidSystemState)
  let moved = CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)
  let down = CGEvent(mouseEventSource: source, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left)
  let up = CGEvent(mouseEventSource: source, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left)
  moved?.post(tap: .cghidEventTap)
  down?.post(tap: .cghidEventTap)
  up?.post(tap: .cghidEventTap)
}

func pressBanner() -> Bool {
  for application in apps(bannerAppIDs) {
    let root = AXUIElementCreateApplication(application.processIdentifier)
    let button = bannerButton(in: root) ?? pressableCall(in: root)
    if let button, AXUIElementPerformAction(button, kAXPressAction as CFString) == .success {
      return true
    }
  }
  // macOS 27 exposes the banner without a named button, so press the phone control by position.
  if let banner = facetimeBanner(), let rect = frame(of: banner) {
    click(callPoint(in: rect))
    return true
  }
  return false
}

func pressContactAudio() -> Bool {
  for application in apps(["com.apple.FaceTime", "com.apple.mobilephone"]) {
    application.activate(options: [])
    for window in windows(of: application) {
      if let (button, action) = audioCallAction(in: window),
         AXUIElementPerformAction(button, action as CFString) == .success {
        return true
      }
    }
  }
  return false
}

if !AXIsProcessTrusted() {
  print("untrusted")
  exit(2)
}

let deadline = Date().addingTimeInterval(14)
var pressedBanner = false
var pressedContact = false
var bannerAt = Date.distantFuture
while Date() < deadline {
  if !pressedBanner && pressBanner() {
    pressedBanner = true
    bannerAt = Date()
    Thread.sleep(forTimeInterval: 1.2)
    continue
  }
  if callIsUp() {
    print("connected")
    exit(0)
  }
  if pressedBanner && !pressedContact && Date().timeIntervalSince(bannerAt) > 3 && pressContactAudio() {
    pressedContact = true
    Thread.sleep(forTimeInterval: 1.2)
    continue
  }
  Thread.sleep(forTimeInterval: 0.25)
}
print("miss")
exit(1)
"""


class FaceTimeCaller:
    def __init__(self) -> None:
        self._warned = False
        self.last_error = ""

    async def call(self, target: str, *, audio: bool = True) -> bool:
        if not target.strip():
            if not self._warned:
                log.warning("有消息超过 15 分钟未处理，但还没填写 FACETIME_TARGET，所以不会拨打。")
                self._warned = True
            return False
        url = facetime_url(target, audio=audio)
        if sys.platform != "darwin":
            log.info("应拨打 FaceTime：%s", mask_target(target))
            return True
        if not await _accessibility_ready():
            self.last_error = call_failure_reason("untrusted")
            if not self._warned:
                log.warning("%s", self.last_error)
                self._warned = True
            return False
        await asyncio.create_subprocess_exec(
            "open",
            url,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        digits = re.sub(r"\D", "", url)
        confirmed = await _confirm_click_to_call(digits)
        if confirmed:
            log.info("FaceTime 语音已接通：%s", mask_target(target))
            return True
        self.last_error = call_failure_reason("")
        log.warning("%s", self.last_error)
        return False


def _worker_alive() -> bool:
    try:
        pid = int((_WORKER_DIR / "worker.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


async def _ensure_worker() -> None:
    """Keep one hidden Terminal running the clicker.

    A new .command window per call comes to the front, and closing it while
    the script is still running makes macOS ask to terminate the process.
    """
    async with _worker_lock:
        if _worker_alive():
            return
        _QUEUE.mkdir(parents=True, exist_ok=True)
        queue = shlex.quote(str(_QUEUE))
        pidfile = shlex.quote(str(_WORKER_DIR / "worker.pid"))
        binary = shlex.quote(str(_CLICK_BIN))
        _WORKER_COMMAND.write_text(
            "#!/bin/bash\n"
            f"echo $$ > {pidfile}\n"
            f"mkdir -p {queue}\n"
            "while true; do\n"
            f"  job=$(find {queue} -name '*.job' -print -quit 2>/dev/null || true)\n"
            '  if [ -n "$job" ]; then\n'
            '    out="${job%.job}.out"\n'
            "    args=()\n"
            '    while IFS= read -r line || [ -n "$line" ]; do\n'
            '      args+=("$line")\n'
            '    done < "$job"\n'
            f"    {binary} \"${{args[@]}}\" > \"$out\" 2>>/tmp/facetime-click.err || true\n"
            '    rm -f "$job"\n'
            "  else\n"
            "    sleep 0.2\n"
            "  fi\n"
            "done\n",
            encoding="utf-8",
        )
        _WORKER_COMMAND.chmod(0o755)
        process = await asyncio.create_subprocess_exec(
            "open",
            "-gj",
            str(_WORKER_COMMAND),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await process.wait()
        for _ in range(25):
            if _worker_alive():
                return
            await asyncio.sleep(0.2)


async def _run_click_app(*args: str) -> str:
    if not _CLICK_BIN.exists():
        return "missing"
    await _ensure_worker()
    if not _worker_alive():
        return "timeout"
    job = _QUEUE / f"{time.time_ns()}.job"
    result = job.with_suffix(".out")
    temporary = job.with_suffix(".tmp")
    temporary.write_text("\n".join(args) + ("\n" if args else ""), encoding="utf-8")
    temporary.rename(job)
    deadline = time.monotonic() + 26
    try:
        while time.monotonic() < deadline:
            if result.exists() and result.stat().st_size > 0:
                output = result.read_text(encoding="utf-8").strip()
                if output:
                    return output.splitlines()[-1]
            await asyncio.sleep(0.2)
    finally:
        job.unlink(missing_ok=True)
        result.unlink(missing_ok=True)
    if Path("/tmp/facetime-click.err").exists():
        err = Path("/tmp/facetime-click.err").read_text(encoding="utf-8").strip()
        if err:
            log.warning("允许通话小程序失败：%s", err[:500])
    return "timeout"


async def _accessibility_ready() -> bool:
    return (await _run_click_app("check")) == "trusted"


async def _confirm_click_to_call(digits: str) -> bool:
    output = await _run_click_app()
    log.info("允许通话结果：%s", output or "空")
    return output in {"connected", "pressed"}
