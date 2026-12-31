# Telegram 待处理提醒

监听**你自己的 Telegram 账号**收到的消息。私聊，以及群里点到你的消息，会进入本机收件箱。超过设定时间还没处理，就用 macOS 通知提醒你。

消息只写在这台电脑的 `data/` 目录里，不会转发到别的服务。页面默认只绑定 `127.0.0.1`。

## 准备

1. 用登录 Telegram 的手机号打开 [my.telegram.org](https://my.telegram.org)，创建一个应用，得到 `api_id` 和 `api_hash`。
2. 复制环境变量文件并填入凭证：

```bash
cp .env.example .env
```

3. 安装并启动（需要 Python 3.11+）：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
telegram-news-monitor
```

4. 第一次运行会在页面上要求输入手机号和验证码。登录成功后，会话保存在 `data/telegram.session`。
5. 浏览器打开 <http://127.0.0.1:8787>。也可以双击项目里的「待处理消息」应用，在自己的窗口里打开同一页面。

## 怎么算处理完

- 在页面上点「已处理」。
- 在待处理卡片里填写内容并点「回复」，会用你自己的账号发到那个对话。发出后，这条以及同一对话里更早的待处理消息会标成已处理。
- 你在 Telegram 里发出回复后，更早的待处理消息也会自动标成已处理。
- 「15 分钟后再说」或「1 小时后再说」会暂时停止这条消息的系统通知。

## 监听范围

在 `.env` 里调整：

- `WATCH_PRIVATE`：私聊，默认开启。
- `WATCH_GROUPS`：`mentions`（只收提到你的）、`all` 或 `off`。
- `WATCH_CHANNELS`：频道广播，默认关闭。
- `REMIND_AFTER_SECONDS`：收到后多久第一次提醒，默认 5 分钟。
- `QUIET_HOURS`：例如 `23:00-08:00`，这段时间不发系统通知，也不播放提醒音乐。
- `PRIVATE_MUSIC_AFTER_SECONDS`：私聊未处理超过这个秒数就循环播放音乐。页面「提醒时间」里可以改，保存后立刻生效。
- `FACETIME_TARGET`：任意消息未处理超过页面里设置的 FaceTime 秒数时，用这台 Mac 打语音电话。留空则不拨打。
