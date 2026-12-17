from __future__ import annotations

import asyncio
import logging
import os
import re
import sys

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

func callIsUp() -> Bool {
  let ids = ["com.apple.notificationcenterui", "com.apple.FaceTime", "com.apple.mobilephone"]
  for application in apps(ids) {
    for window in windows(of: application) where connected(window) { return true }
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

func pressableCall(in el: AXUIElement) -> AXUIElement? {
  let role = text(el, kAXRoleAttribute)
  let label = text(el, kAXDescriptionAttribute)
  if role == "AXButton" && (label == "呼叫" || label == "Call") { return el }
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

func pressBanner() -> Bool {
  for application in apps(["com.apple.notificationcenterui"]) {
    for window in windows(of: application) {
      if let button = bannerButton(in: window),
         AXUIElementPerformAction(button, kAXPressAction as CFString) == .success {
        return true
      }
    }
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

let deadline = Date().addingTimeInterval(14)
var pressedBanner = false
var pressedContact = false
var bannerAt = Date.distantFuture
while Date() < deadline {
  if callIsUp() {
    print("connected")
    exit(0)
  }
  if !pressedBanner && pressBanner() {
    pressedBanner = true
    bannerAt = Date()
    Thread.sleep(forTimeInterval: 1.2)
    continue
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
        log.warning("呼叫没有接通。确认条已点过，但通话被取消或界面被藏起来了。")
        return False


async def _confirm_click_to_call(digits: str) -> bool:
    process = await asyncio.create_subprocess_exec(
        "swift",
        "-",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "FACETIME_DIGITS": digits},
    )
    stdout, stderr = await process.communicate(_PRESS_SWIFT.encode())
    output = stdout.decode().strip()
    if output == "connected":
        return True
    if stderr.strip():
        log.warning("自动确认呼叫失败：%s", stderr.decode().strip())
    return False
