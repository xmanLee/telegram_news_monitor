from __future__ import annotations

import asyncio
import logging
import re
import sys

log = logging.getLogger("telegram_improve.facetime")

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


def mask_target(target: str) -> str:
    raw = target.strip()
    if "@" in raw:
        name, _, domain = raw.partition("@")
        return f"{name[:2]}***@{domain}"
    digits = re.sub(r"\D", "", raw)
    if len(digits) <= 4:
        return "****"
    return f"+{digits[:2]}****{digits[-2:]}"


_CONFIRM_SCRIPT = r"""
on run argv
  set needle to item 1 of argv
  tell application "System Events"
    if not (exists process "NotificationCenter") then return "miss"
    tell process "NotificationCenter"
      repeat 25 times
        repeat with w in windows
          set blob to ""
          set callButton to missing value
          try
            set elems to entire contents of w
            repeat with e in elems
              set label to ""
              try
                set label to description of e as text
              end try
              if label is "missing value" then set label to ""
              set blob to blob & label & " "
              try
                if (role of e as text) is "AXButton" and (label is "呼叫" or label is "Call") then set callButton to e
              end try
            end repeat
          end try
          if callButton is not missing value and my digitsOnly(blob) contains needle then
            click callButton
            return "clicked"
          end if
        end repeat
        delay 0.2
      end repeat
    end tell
  end tell
  return "miss"
end run

on digitsOnly(sourceText)
  set kept to ""
  repeat with c in characters of sourceText
    set c to c as text
    if c is in "0123456789" then set kept to kept & c
  end repeat
  return kept
end digitsOnly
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
        confirmed = await _confirm_click_to_call(re.sub(r"\D", "", url))
        if confirmed:
            log.info("已发起 FaceTime 语音呼叫：%s", mask_target(target))
            return True
        log.warning("已打开呼叫确认，但没有自动点到「呼叫」。请在系统提示上再点一次。")
        return False


async def _confirm_click_to_call(digits: str) -> bool:
    process = await asyncio.create_subprocess_exec(
        "osascript",
        "-e",
        _CONFIRM_SCRIPT,
        digits,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    output = stdout.decode().strip()
    if output == "clicked":
        return True
    if stderr.strip():
        log.warning("自动确认呼叫失败：%s", stderr.decode().strip())
    return False
