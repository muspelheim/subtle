"""The desktop shell: a WebView2 window (pywebview), the tray icon, global hotkeys."""

from __future__ import annotations

import threading

FILE_TYPES = ("Audio and video (*.mp4;*.m4a;*.mp3;*.wav;*.webm;*.mkv;*.mov;*.ogg;*.opus;*.flac;*.aac)",
              "All files (*.*)")


def tray_image():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(211, 62, 33, 255))  # --accent
    for x, h in ((18, 14), (27, 26), (36, 34), (45, 20)):  # a little waveform
        d.rounded_rectangle((x, 32 - h // 2, x + 5, 32 + h // 2), radius=2, fill=(255, 255, 255, 255))
    return img


def run(controller, server, hidden: bool = False) -> None:
    import pystray
    import webview

    from .hotkeys import Hotkeys
    from .overlay import Overlay

    settings = controller.settings
    with_tray = bool(settings["tray"])
    window = webview.create_window(
        "Subtle", server.url, width=1200, height=780, min_size=(720, 480),
        background_color="#181a1e", on_top=bool(settings["on_top"]),
        hidden=with_tray and (hidden or bool(settings["start_hidden"])),  # never hidden without a tray
    )
    controller.window = window
    quitting = threading.Event()

    def pick_file():
        chosen = window.create_file_dialog(webview.FileDialog.OPEN, file_types=FILE_TYPES)
        return chosen[0] if chosen else None

    controller.pick_file = pick_file

    def show():
        window.show()
        window.restore()

    def quit_app():
        quitting.set()
        window.destroy()  # -> on_closing

    def on_closing():
        window.hide()  # when quitting, saving the meeting can take seconds: don't show a frozen window
        return not tray or quitting.is_set()  # False keeps running in the tray

    window.events.closing += on_closing

    tray = None
    if with_tray:
        tray = pystray.Icon("Subtle", tray_image(), "Subtle", pystray.Menu(
            pystray.MenuItem("Open Subtle", lambda: show(), default=True),
            pystray.MenuItem(lambda item: "Stop meeting" if controller.status()["recording"] else "Start meeting",
                             lambda: threading.Thread(target=controller.toggle_meeting, daemon=True).start()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda: quit_app()),
        ))
        tray.run_detached()

    controller.show_window = show
    hotkeys = Hotkeys(controller)
    hotkeys.start()
    overlay = Overlay()  # dictation happens in other apps: show it there, not in this window
    overlay.start()
    hotkeys.dictation.on_level = overlay.level
    controller.listeners.append(lambda e: overlay.on_event(e, bool(settings["dictation_overlay"])))
    try:
        webview.start()
    finally:  # closed, or never opened: either way the tray thread must not keep the process alive
        overlay.stop()
        hotkeys.stop()
        if tray:
            tray.stop()
        controller.shutdown()
