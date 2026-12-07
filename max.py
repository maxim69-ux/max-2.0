import os
import re
import json
import time
import base64
import urllib.parse
import subprocess
import threading
import requests
from datetime import datetime
from rich.console import Console
from rich.panel import Panel
from rich.align import Align
from rich.live import Live
from rich.text import Text
from rich import box

console = Console()
API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = "gemini-3.1-flash-lite"
AUDIO_RAW = "/data/data/com.termux/files/home/max_input.m4a"
SESSION = requests.Session()

APPS = {
    "whatsapp": "com.whatsapp",
    "youtube": "com.google.android.youtube",
    "instagram": "com.instagram.android",
    "chrome": "com.android.chrome",
    "facebook": "com.facebook.katana",
    "spotify": "com.spotify.music",
    "telegram": "org.telegram.messenger",
    "camera": "com.android.camera",
    "settings": "com.android.settings",
    "maps": "com.google.android.apps.maps",
    "gmail": "com.android.gm",
    "play store": "com.android.vending",
}

STATE = {
    "mode": "STANDBY",
    "subtitle": "Say 'Hey Max' to start...",
    "user_text": "",
    "debug": "Ready",
    "active_session": False,
    "last_active": 0,
}

GEMINI_GRADIENT = ["#4285F4", "#6366F1", "#8B5CF6", "#A855F7", "#06B6D4"]

def run_cmd(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)

def speak(text):
    STATE["mode"] = "SPEAKING"
    STATE["subtitle"] = text
    clean = text.replace('"', '').replace("'", "")
    subprocess.run(["termux-tts-speak", "-r", "1.22", clean])
    STATE["mode"] = "LISTENING" if STATE["active_session"] else "STANDBY"

def record_audio(seconds=3):
    subprocess.run(["termux-microphone-record", "-q"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.35)
    if os.path.exists(AUDIO_RAW):
        os.remove(AUDIO_RAW)

    subprocess.run(
        ["termux-microphone-record", "-f", AUDIO_RAW, "-l", str(seconds)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    time.sleep(seconds + 0.4)
    subprocess.run(["termux-microphone-record", "-q"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if not os.path.exists(AUDIO_RAW) or os.path.getsize(AUDIO_RAW) < 400:
        return False

    vol = run_cmd(f'ffmpeg -i "{AUDIO_RAW}" -af volumedetect -f null - 2>&1')
    match = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vol.stdout)
    if match:
        db = float(match.group(1))
        STATE["debug"] = f"Mic: {db} dB"
        if db < -60.0:
            return False
    return True

def ask_gemini_audio(is_standby=False):
    with open(AUDIO_RAW, "rb") as f:
        audio_b64 = base64.b64encode(f.read()).decode("utf-8")

    if is_standby:
        prompt = (
            "Did the user say 'Hey Max', 'Hay Max', 'Hello Max', or 'Max'? "
            "JSON only: {\"wake\": true/false, \"transcript\": \"words\"}"
        )
    else:
        prompt = (
            "You are Max 2.0, an ultra-fast Android voice assistant. Reply very briefly in Hinglish. "
            "JSON only: {\"transcript\": \"...\", \"reply\": \"short reply\", "
            "\"action\": \"none|open_app|call|whatsapp|sms|torch_on|torch_off|battery|youtube|google|time|sleep\", "
            "\"target\": \"app/contact/query\", \"message\": \"text\"}. "
            "Set action='sleep' if user says bye, stop, or chup ho ja."
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={API_KEY}"
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "audio/mp4", "data": audio_b64}}
            ]
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
            "maxOutputTokens": 150
        }
    }
    try:
        t0 = time.time()
        res = SESSION.post(url, json=payload, timeout=10)
        data = res.json()
        if "error" in data:
            STATE["debug"] = f"API Error: {data['error'].get('message', '')[:45]}"
            return None
        txt = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(txt)
        STATE["debug"] = f"{round(time.time() - t0, 1)}s | {parsed.get('action')}->{parsed.get('target')} | {parsed.get('transcript', '')}"
        return parsed
    except Exception as e:
        STATE["debug"] = f"Err: {str(e)[:40]}"
        return None

def find_contact_number(name):
    res = run_cmd("termux-contact-list")
    try:
        contacts = json.loads(res.stdout)
        name_low = name.lower().strip()
        for c in contacts:
            if name_low in c.get("name", "").lower():
                num = re.sub(r"[^\d+]", "", c.get("number", ""))
                if num:
                    return num
    except Exception:
        pass
    return re.sub(r"[^\d+]", "", name)

def execute_action(action, target, message):
    t = (target or "").lower().strip()
    if action == "open_app":
        pkg = APPS.get(t)
        if pkg:
            run_cmd(f"am start --user 0 -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p {pkg} >/dev/null 2>&1 || monkey -p {pkg} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1")
        else:
            run_cmd(f'termux-open-url "https://www.google.com/search?q={urllib.parse.quote(t)}"')
    elif action == "call":
        num = find_contact_number(target)
        if num:
            run_cmd(f"termux-telephony-call {num}")
    elif action == "sms":
        num = find_contact_number(target)
        if num and message:
            subprocess.run(["termux-sms-send", "-n", num, message])
    elif action == "whatsapp":
        num = find_contact_number(target)
        if num and not num.startswith("+") and len(num) == 10:
            num = "91" + num
        encoded = urllib.parse.quote(message or "")
        run_cmd(f'termux-open-url "https://wa.me/{num.replace("+", "")}?text={encoded}"')
    elif action == "torch_on":
        run_cmd("termux-torch on")
    elif action == "torch_off":
        run_cmd("termux-torch off")
    elif action == "battery":
        res = run_cmd("termux-battery-status")
        try:
            b = json.loads(res.stdout)
            speak(f"Battery {b.get('percentage')}% hai.")
            return True
        except Exception:
            pass
    elif action == "youtube":
        run_cmd(f'termux-open-url "https://www.youtube.com/results?search_query={urllib.parse.quote(target or "")}"')
    elif action == "google":
        run_cmd(f'termux-open-url "https://www.google.com/search?q={urllib.parse.quote(target or "")}"')
    elif action == "time":
        speak(f"Abhi {datetime.now().strftime('%I:%M %p')} baje hain.")
        return True
    elif action == "sleep":
        STATE["active_session"] = False
        STATE["mode"] = "STANDBY"
        speak("Theek hai, standby mode on.")
        return True
    return False

def render_ui(frame):
    mode = STATE["mode"]
    c1 = GEMINI_GRADIENT[frame % len(GEMINI_GRADIENT)]
    c2 = GEMINI_GRADIENT[(frame + 2) % len(GEMINI_GRADIENT)]

    if mode == "STANDBY":
        border = "#3B82F6"
        spark = "✧"
        waves = ["▁", "▁", "▂", "▁", "▁", "▂", "▁", "▁"]
        badge = "● STANDBY"
        badge_style = "dim #93C5FD"
    elif mode == "LISTENING":
        border = c1
        spark = "✦" if frame % 2 == 0 else "✧"
        waves = ["▂", "▅", "█", "▆", "█", "▃", "▆", "▂"] if frame % 2 == 0 else ["▄", "█", "▃", "▇", "▄", "█", "▅", "▃"]
        badge = "◉ LISTENING"
        badge_style = f"bold {c1}"
    elif mode == "THINKING":
        border = "#A855F7"
        spark = "✦" if frame % 2 == 0 else "✶"
        waves = ["░", "▒", "▓", "█", "█", "▓", "▒", "░"]
        badge = "◈ THINKING"
        badge_style = "bold #C084FC"
    else:  # SPEAKING
        border = "#06B6D4"
        spark = "✦"
        waves = ["▃", "▇", "█", "▅", "█", "▇", "▃", "▅"] if frame % 2 == 0 else ["▅", "▃", "▆", "█", "▆", "▄", "█", "▆"]
        badge = "✦ SPEAKING"
        badge_style = "bold #22D3EE"

    body = Text()
    body.append("\n")
    body.append(f"      {spark}  ", style=f"bold {c1}")
    body.append("M A X  2.0", style=f"bold {c2}")
    body.append(f"  {spark}\n", style=f"bold {c1}")
    body.append("   ─────────────────────────\n\n", style="dim #6366F1")

    # Gemini Live style glowing gradient wave
    for i, w in enumerate(waves):
        col = GEMINI_GRADIENT[(frame + i) % len(GEMINI_GRADIENT)]
        body.append(f" {w} ", style=f"bold {col}")
    body.append("\n\n")

    body.append(f"{badge}\n\n", style=badge_style)

    if STATE["user_text"]:
        body.append("You: ", style="bold #93C5FD")
        body.append(f"{STATE['user_text']}\n", style="white")

    body.append("Max: ", style=f"bold {c2}")
    body.append(f"{STATE['subtitle']}\n\n", style="bold #E2E8F0")
    body.append(f"⚡ {STATE['debug']}", style="dim #94A3B8")

    return Panel(
        Align.center(body, vertical="middle"),
        title="[bold #4285F4]✦[/bold #4285F4] [bold #8B5CF6]Gemini[/bold #8B5CF6] [bold #06B6D4]Live[/bold #06B6D4] • [bold white]Max 2.0[/bold white]",
        subtitle="[dim #94A3B8]Hey Max to wake  •  Ctrl+C to exit[/dim #94A3B8]",
        border_style=border,
        box=box.ROUNDED,
        padding=(1, 4),
    )

def assistant_loop():
    speak("Max 2.0 Gemini mode ready hai.")
    while True:
        try:
            if not STATE["active_session"]:
                STATE["mode"] = "STANDBY"
                STATE["subtitle"] = "Quietly waiting for 'Hey Max'..."
                if not record_audio(seconds=3):
                    continue
                res = ask_gemini_audio(is_standby=True)
                if res:
                    t = res.get("transcript", "").lower()
                    if res.get("wake") or "max" in t:
                        run_cmd("termux-vibrate -d 80")
                        STATE["active_session"] = True
                        STATE["last_active"] = time.time()
                        STATE["user_text"] = res.get("transcript", "Hey Max")
                        speak("Ji boss?")
            else:
                if time.time() - STATE["last_active"] > 120:
                    STATE["active_session"] = False
                    STATE["mode"] = "STANDBY"
                    continue

                STATE["mode"] = "LISTENING"
                STATE["subtitle"] = "Listening..."
                if not record_audio(seconds=7):
                    continue

                STATE["last_active"] = time.time()
                STATE["mode"] = "THINKING"
                STATE["subtitle"] = "Thinking..."
                res = ask_gemini_audio(is_standby=False)
                if not res:
                    continue

                STATE["user_text"] = res.get("transcript", "")
                handled = execute_action(res.get("action", "none"), res.get("target", ""), res.get("message", ""))
                if not handled and res.get("reply"):
                    speak(res.get("reply"))
        except Exception as e:
            STATE["debug"] = f"Err: {str(e)[:40]}"
            time.sleep(0.5)

if __name__ == "__main__":
    if not API_KEY:
        console.print("[bold red]GEMINI_API_KEY set nahi hai![/bold red]")
        exit(1)

    threading.Thread(target=assistant_loop, daemon=True).start()
    frame = 0
    with Live(render_ui(frame), refresh_per_second=6, screen=True) as live:
        while True:
            frame += 1
            live.update(render_ui(frame))
            time.sleep(0.18)
