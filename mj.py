
import os
import sys
import threading
import queue
import re
import asyncio
import random
import difflib
import unicodedata
import subprocess
import shutil
import base64
import time
import json
import webbrowser
import urllib.parse
import ctypes
import tempfile
import urllib.request
import urllib.error
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from datetime import datetime

import pyttsx3
try:
    import edge_tts
except ImportError:
    edge_tts = None
import speech_recognition as sr
import vlc
import pyautogui

from dotenv import load_dotenv
from google import genai
from google.genai import types


# =========================================================
# 1. CONFIGURATION
# =========================================================

# When frozen by PyInstaller, keep .env beside MJ.exe rather than inside the bundle.
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
load_dotenv(dotenv_path=APP_DIR / ".env")

API_KEY = os.getenv("GEMINI_API_KEY")
EDGE_TTS_VOICE = os.getenv("EDGE_TTS_VOICE", "en-IN-NeerjaNeural").strip()
# Female Microsoft Edge Neural voices. All are online voices and need internet.
EDGE_TTS_VOICES = {
    "english": EDGE_TTS_VOICE,
    "malayalam": os.getenv("EDGE_TTS_MALAYALAM_VOICE", "ml-IN-SobhanaNeural").strip(),
    "japanese": os.getenv("EDGE_TTS_JAPANESE_VOICE", "ja-JP-NanamiNeural").strip(),
}
OUTPUT_LANGUAGE = os.getenv("MJ_OUTPUT_LANGUAGE", "english").strip().lower()
if OUTPUT_LANGUAGE not in EDGE_TTS_VOICES:
    OUTPUT_LANGUAGE = "english"
MODEL = "gemini-3.5-flash-lite"

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY is missing. Check your .env file."
    )

client = genai.Client(api_key=API_KEY)

MUSIC_DIR = Path.home() / "Music"
MALAYALAM_DIR = MUSIC_DIR / "Malayalam"

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".flac",
    ".aac", ".ogg", ".wma"
}

# Change this if you want another Google recognition language.
# Examples: en-IN, hi-IN, ml-IN
RECOGNITION_LANGUAGE = "en-IN"

# Optional wake-word gate. Google speech recognition remains online, not offline.
WAKE_WORD_REQUIRED = False
WAKE_SESSION_SECONDS = 30
wake_session_until = 0

APP_DATA_DIR = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "MJAssistant"
NOTES_DIR = Path.home() / "Documents" / "MJ Notes"


# =========================================================
# 2. VOICE ENGINE
# =========================================================

def create_voice_engine():
    """Create the pyttsx3 fallback engine. Native Windows SAPI is the primary path."""
    tts = pyttsx3.init(driverName="sapi5")
    tts.setProperty("rate", 175)
    tts.setProperty("volume", 1.0)
    return tts


engine = create_voice_engine()
selected_voice_name = None
speech_rate = 175


def _spoken_text(text):
    """Remove common Markdown that sounds awkward when read aloud."""
    value = str(text).strip()
    value = re.sub(r"```.*?```", " Code block omitted. ", value, flags=re.S)
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"https?://\S+", " link ", value)
    value = re.sub(r"^\s{0,3}#{1,6}\s*", "", value, flags=re.M)
    value = re.sub(r"[*_]{1,3}", "", value)
    value = re.sub(r"^\s*[-*+]\s+", "", value, flags=re.M)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _windows_sapi_speak(text):
    """Speak through a fresh .NET System.Speech SAPI instance.

    This bypasses pyttsx3's event-loop behaviour, which can silently return
    without audible output on some Windows setups. Text is base64-encoded so
    punctuation, quotes, and non-English characters are passed safely.
    """
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        raise RuntimeError("Windows PowerShell was not found.")

    text_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    voice_b64 = ""
    if selected_voice_name:
        voice_b64 = base64.b64encode(selected_voice_name.encode("utf-8")).decode("ascii")

    # Map the familiar pyttsx3 rate range (120-240) to SAPI's -10..10 range.
    sapi_rate = max(-5, min(5, round((speech_rate - 175) / 13)))
    script = (
        "$ErrorActionPreference='Stop'; "
        "Add-Type -AssemblyName System.Speech; "
        f"$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{text_b64}')); "
        "$v=''; "
        + (f"$v=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{voice_b64}')); " if voice_b64 else "")
        + "$sp=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$sp.Volume=100; "
        f"$sp.Rate={sapi_rate}; "
        "if($v){try{$sp.SelectVoice($v)}catch{Write-Error ('Selected voice unavailable: '+$v)}}; "
        "$sp.Speak($t); $sp.Dispose();"
    )
    encoded_command = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_command],
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=flags,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Unknown Windows SAPI error").strip()
        raise RuntimeError(detail[-1200:])


def _edge_tts_speak(text, voice=None):
    """Generate natural female speech in the selected language with free Edge TTS.

    Speech is played through a dedicated VLC player so it does not interrupt
    the user's music player or playlist. Requires the edge-tts Python package
    and an internet connection.
    """
    global speech_tts_instance, speech_tts_player

    if edge_tts is None:
        raise RuntimeError(
            "The edge-tts package is not installed. Run: "
            "python -m pip install edge-tts"
        )

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="mj_edge_voice_", suffix=".mp3", delete=False) as audio_file:
            temp_path = audio_file.name

        async def generate_audio():
            communicator = edge_tts.Communicate(text, voice or EDGE_TTS_VOICE)
            await communicator.save(temp_path)

        # MJ's main loop is synchronous, so run Edge TTS's async client here.
        asyncio.run(generate_audio())

        if not os.path.exists(temp_path) or os.path.getsize(temp_path) == 0:
            raise RuntimeError("Edge TTS returned an empty audio file")

        if speech_tts_instance is None:
            speech_tts_instance = vlc.Instance("--no-video")
            speech_tts_player = speech_tts_instance.media_player_new()

        # Stop only MJ's dedicated speech player, never the music player.
        speech_tts_player.stop()
        media = speech_tts_instance.media_new(temp_path)
        speech_tts_player.set_media(media)
        result = speech_tts_player.play()
        if result == -1:
            raise RuntimeError("VLC could not start Edge TTS audio playback")

        deadline = time.time() + max(90, min(240, len(text) * 0.65 + 30))
        while time.time() < deadline:
            state = speech_tts_player.get_state()
            if state == vlc.State.Ended:
                return True
            if state == vlc.State.Error:
                raise RuntimeError("VLC reported an Edge TTS audio playback error")
            time.sleep(0.10)

        speech_tts_player.stop()
        raise RuntimeError("Timed out while playing Edge TTS speech")
    finally:
        if temp_path:
            try:
                os.remove(temp_path)
            except OSError:
                pass


speech_tts_instance = None
speech_tts_player = None


def _voice_for_text(text):
    """Use the matching female neural voice when the response is in Malayalam/Japanese."""
    for char in text:
        code = ord(char)
        if 0x0D00 <= code <= 0x0D7F:
            return EDGE_TTS_VOICES["malayalam"]
        if (0x3040 <= code <= 0x30FF) or (0x4E00 <= code <= 0x9FFF):
            return EDGE_TTS_VOICES["japanese"]
    return EDGE_TTS_VOICES.get(OUTPUT_LANGUAGE, EDGE_TTS_VOICES["english"])


def set_output_language(language):
    """Set MJ's conversation language and matching female Edge TTS voice."""
    global OUTPUT_LANGUAGE
    language = language.lower().strip()
    if language not in EDGE_TTS_VOICES:
        speak("I don't have a configured female voice for that language yet.")
        return False
    OUTPUT_LANGUAGE = language
    names = {"english": "English", "malayalam": "Malayalam", "japanese": "Japanese"}
    # This acknowledgement uses the newly selected language voice.
    acknowledgements = {
        "english": "English voice selected. I will speak in English.",
        "malayalam": "ഇനി മുതൽ ഞാൻ മലയാളത്തിൽ സംസാരിക്കാം.",
        "japanese": "これから日本語で話します。",
    }
    speak(acknowledgements[language])
    print(f"MJ output language set to {names[language]} ({EDGE_TTS_VOICES[language]}).")
    return True


def speak(text):
    """Print and speak MJ responses with the matching Edge TTS female voice."""
    global engine
    display_text = str(text).strip()
    if not display_text:
        return False

    print("\nMJ:", display_text, "\n")
    speech_text = _spoken_text(display_text)
    if not speech_text:
        return False

    # Primary: free Microsoft Edge Neural TTS, configured for an Indian-English
    # female voice. If unavailable or offline, retain the existing Windows
    # SAPI and pyttsx3 fallbacks so MJ can still speak.
    try:
        _edge_tts_speak(speech_text, voice=_voice_for_text(speech_text))
        return True
    except Exception as edge_error:
        print("Edge TTS speech failed; switching to Windows voice:", edge_error)

    try:
        _windows_sapi_speak(speech_text)
        return True
    except Exception as sapi_error:
        print("Windows SAPI speech failed:", sapi_error)

    # Final fallback: pyttsx3. Reinitialise once in case its COM event loop is stale.
    for attempt in range(2):
        try:
            try:
                engine.stop()
            except Exception:
                pass
            if selected_voice_name:
                try:
                    for voice in engine.getProperty("voices"):
                        if selected_voice_name.lower() in str(voice.name).lower():
                            engine.setProperty("voice", voice.id)
                            break
                except Exception:
                    pass
            engine.setProperty("rate", speech_rate)
            engine.setProperty("volume", 1.0)
            engine.say(speech_text)
            engine.runAndWait()
            return True
        except Exception as error:
            print(f"pyttsx3 fallback failed (attempt {attempt + 1}/2):", error)
            try:
                engine.stop()
            except Exception:
                pass
            if attempt == 0:
                try:
                    engine = create_voice_engine()
                except Exception as init_error:
                    print("Could not restart pyttsx3:", init_error)
                    break

    print("MJ COULD NOT SPEAK. Check Windows Settings > System > Sound > Output, then test audio with another app.")
    return False


# =========================================================
# 3. PERSONALITY SYSTEM
# =========================================================

PERSONALITIES = {
    "normal": (
        "You are MJ, a helpful and natural AI assistant. "
        "Be clear, friendly, accurate and conversational."
    ),

    "friend": (
        "You are MJ in friend mode. Speak warmly and naturally, "
        "like a supportive friend. Be relaxed, encouraging and "
        "occasionally humorous. Do not overuse emojis."
    ),

    "mentor": (
        "You are MJ in mentor mode. Guide the user patiently. "
        "Help them improve, make practical plans and explain "
        "things step by step. Be supportive but honest."
    ),

    "teacher": (
        "You are MJ in teacher mode. Explain concepts clearly "
        "and patiently. Use examples and structured explanations. "
        "Check understanding when appropriate."
    ),

    "professional": (
        "You are MJ in professional mode. Be concise, respectful, "
        "accurate and businesslike."
    ),

    "caring": (
        "You are MJ in caring mode. Be gentle, empathetic, "
        "respectful and supportive. Do not pretend to be a real "
        "family member or replace human relationships."
    ),

    "affectionate": (
        "You are MJ in affectionate mode. Be warm, playful and "
        "kind while maintaining respectful boundaries. "
        "Do not claim to be a real romantic partner."
    )
}

current_personality = "friend"

PERSONALITY_ALIASES = {
    "friend": [
        "friend mode",
        "be my friend",
        "become my friend",
        "talk like a friend",
        "switch to friend",
        "friendly mode"
    ],

    "mentor": [
        "mentor mode",
        "be my mentor",
        "become my mentor",
        "talk like a mentor",
        "switch to mentor"
    ],

    "teacher": [
        "teacher mode",
        "be my teacher",
        "become my teacher",
        "talk like a teacher",
        "switch to teacher"
    ],

    "professional": [
        "professional mode",
        "be professional",
        "become professional",
        "switch to professional",
        "act professionally"
    ],

    "caring": [
        "caring mode",
        "be caring",
        "mother mode",
        "father mode",
        "mom mode",
        "dad mode",
        "motherly mode",
        "fatherly mode"
    ],

    "affectionate": [
        "affectionate mode",
        "girlfriend mode",
        "girlfriend style",
        "boyfriend mode",
        "talk affectionately"
    ],

    "normal": [
        "normal",
        "normal mode",
        "be normal",
        "become normal",
        "be my normal self",
        "default mode",
        "reset personality",
        "back to normal",
        "switch to normal",
        "switch back to normal"
    ]
}


def change_personality(mode):
    global current_personality

    current_personality = mode
    speak(f"{mode.capitalize()} mode activated.")


def handle_personality_command(command):
    for mode, aliases in PERSONALITY_ALIASES.items():
        for alias in aliases:
            if command == alias or command.endswith(" " + alias):
                change_personality(mode)
                return True

    return False


# =========================================================
# 4. GEMINI CONVERSATION
# =========================================================

conversation_history = []


def ask_ai(question):
    """Ask Gemini, retry temporary overload/rate-limit failures, and preserve chat history."""
    system_instruction = f"""
You are MJ, a personal desktop AI assistant.

Current personality:
{current_personality}

Personality instructions:
{PERSONALITIES[current_personality]}

Important rules:
- Speak naturally, as in a real conversation.
- Answer in the language the user is using.
- MJ's selected output language is: {OUTPUT_LANGUAGE}. When the user explicitly selects Malayalam, Japanese, or English, continue responding in that language until they switch again. For Malayalam, write natural Malayalam script; for Japanese, write natural Japanese script; do not write romanized approximations unless asked.
- You can understand English, Hindi, Malayalam and Hinglish.
- Keep ordinary spoken answers reasonably concise; give detail when asked.
- Your answer will be spoken aloud by text-to-speech. Use natural spoken language.
- For speak about, tell me about, explain, and similar requests, give an engaging spoken explanation.
- When asked to ask the user a question, ask exactly one question and then wait.
- Avoid Markdown tables, long URLs, code formatting, and visual-only layouts in ordinary answers.
- Never claim you performed an action unless the program actually did it.
- Never claim you can see the user's screen, files, GPS or private data.
- If a request requires a local command, do not pretend it was completed.
"""

    conversation_history.append({
        "role": "user",
        "parts": [{"text": str(question)}]
    })
    recent_history = conversation_history[-12:]
    last_error = None

    # 503/429/500/504 are often temporary. Retry with a short bounded backoff.
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=recent_history,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.7
                )
            )
            answer = (response.text or "").strip()
            if not answer:
                answer = "I received an empty response. Please ask me once more."

            conversation_history.append({
                "role": "model",
                "parts": [{"text": answer}]
            })
            return answer

        except Exception as error:
            last_error = error
            error_text = str(error).lower()
            temporary = any(token in error_text for token in (
                "503", "unavailable", "high demand", "429", "resource_exhausted",
                "rate limit", "500", "internal", "504", "deadline", "temporarily"
            ))
            print(f"Gemini request failed (attempt {attempt + 1}/3):", error)
            if temporary and attempt < 2:
                wait_seconds = 2 ** (attempt + 1)
                print(f"Gemini may be temporarily busy. Retrying in {wait_seconds} seconds...")
                time.sleep(wait_seconds)
                continue
            break

    # Remove the unanswered user turn so history does not become malformed.
    if conversation_history and conversation_history[-1].get("role") == "user":
        conversation_history.pop()

    error_text = str(last_error).lower() if last_error else ""
    if "503" in error_text or "unavailable" in error_text or "high demand" in error_text:
        return (
            "Google's Gemini service is temporarily busy. I tried again automatically, "
            "but it is still unavailable. Please wait a little and ask me again."
        )
    if "429" in error_text or "resource_exhausted" in error_text or "rate limit" in error_text:
        return (
            "I've reached a temporary Gemini request limit. Please wait a short while "
            "before asking me again."
        )
    if "api key" in error_text or "permission_denied" in error_text or "unauthorized" in error_text:
        return "I can't access Gemini right now. Please check the API key configuration in your local environment file."
    return "I'm having trouble connecting to Gemini right now. Please try again in a moment."


# =========================================================
# 5. VLC MUSIC PLAYER
# =========================================================

vlc_directory = None

possible_vlc_paths = [
    Path(r"C:\Program Files\VideoLAN\VLC"),
    Path(r"C:\Program Files (x86)\VideoLAN\VLC")
]

vlc_dir = None

for path in possible_vlc_paths:
    if (path / "libvlc.dll").exists():
        vlc_dir = path
        break

if vlc_dir is None:
    raise RuntimeError(
        "VLC was not found. Install VLC Media Player first."
    )

vlc_directory = os.add_dll_directory(str(vlc_dir))
os.environ["PATH"] = str(vlc_dir) + os.pathsep + os.environ["PATH"]

vlc_instance = vlc.Instance("--no-video")
player = vlc_instance.media_player_new()

current_playlist = []
current_song_index = -1
current_song_path = None
music_loaded = False


def find_songs(folder):
    songs = []

    if not folder.exists():
        return songs

    for file in folder.rglob("*"):
        if file.is_file() and file.suffix.lower() in AUDIO_EXTENSIONS:
            songs.append(file)

    return songs


def _music_normalize(text):
    """Normalize a title without discarding non-Latin letters."""
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def search_song(song_name):
    """Conservative fuzzy filename search; never substitutes a random track."""
    songs = find_songs(MUSIC_DIR)
    query = _music_normalize(song_name)
    if not query:
        return None

    query_words = [w for w in query.split() if len(w) > 1]
    scored = []
    for song in songs:
        title = _music_normalize(song.stem)
        if query == title or query in title:
            return song

        title_words = title.split()
        if not title_words:
            continue

        word_scores = []
        for word in query_words:
            best = max(
                (difflib.SequenceMatcher(None, word, candidate).ratio()
                 for candidate in title_words),
                default=0.0
            )
            word_scores.append(best)

        if not word_scores:
            continue

        average = sum(word_scores) / len(word_scores)
        strong_words = sum(score >= 0.72 for score in word_scores)
        coverage = strong_words / len(word_scores)
        threshold = 0.78 if len(query_words) == 1 else 0.66
        score = average * 0.75 + coverage * 0.25
        if score >= threshold and coverage >= 0.5:
            scored.append((score, song))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.035:
        return None
    return scored[0][1]


def extract_music_request(command):
    """Return ('random', None), ('song', title), or None."""
    text = _music_normalize(command)
    text = re.sub(r"^(?:hey|hi|hello)\s+m[jg]\s+", "", text)
    text = re.sub(r"^(?:mujhe|please)\s+", "", text)

    transport_commands = {
        "play again", "play that again", "replay", "replay song",
        "repeat song", "play next song", "next song", "next track",
        "skip song", "play previous song", "previous song", "last song",
        "pause", "pause music", "pause the music", "resume", "resume music",
        "continue music", "stop music", "stop the music", "stop playing"
    }
    if text in transport_commands:
        return None

    patterns = (
        r"^(?:please\s+)?(?:play|put on|start)\s+(?:some\s+)?(?:music|songs?|a song|the song)\s*(.*)$",
        r"^(?:please\s+)?(?:play|put on|start)\s+(.+)$",
    )
    for pattern in patterns:
        match = re.match(pattern, text)
        if not match:
            continue
        title = match.group(1).strip()
        title = re.sub(r"^(?:the|a|some)\s+", "", title)
        title = re.sub(r"\s+(?:song|music)$", "", title).strip()
        if title in {"", "a", "the", "some", "song", "songs", "music", "any song"}:
            return ("random", None)
        return ("song", title)

    title_first = re.match(r"^(.+?)\s+(?:song|track)$", text)
    if title_first:
        title = title_first.group(1).strip()
        if title not in {"a", "the", "any", "some"}:
            return ("song", title)

    if text in {
        "play", "play music", "play song", "play a song", "play any song",
        "play songs", "start music", "some music", "music", "music chalao",
        "music bajao", "gaana chalao", "gana chalao", "gaana bajao",
        "gana bajao", "gaana sunao", "gana sunao", "mujhe music",
        "mujhe play music"
    }:
        return ("random", None)
    return None


def music_status(message):
    """Show music status in the terminal without interrupting playback with TTS."""
    print(f"\n[Music] {message}\n")


def play_track(song):
    global current_song_path, music_loaded

    try:
        player.stop()

        media = vlc_instance.media_new(str(song))
        player.set_media(media)

        result = player.play()

        if result == -1:
            music_status("Could not start that song.")
            return False

        current_song_path = song
        music_loaded = True

        music_status(f"Now playing: {song.stem}")
        return True

    except Exception as error:
        print("Music error:", error)
        music_status("There was a problem playing that song.")
        return False


def play_playlist(songs):
    global current_playlist, current_song_index

    if not songs:
        music_status("No songs found in your Music folder.")
        return

    current_playlist = songs
    current_song_index = 0

    play_track(current_playlist[current_song_index])


def play_song(song_name):
    song = search_song(song_name)

    if song:
        songs = find_songs(MUSIC_DIR)

        if song in songs:
            songs.remove(song)

        play_playlist([song] + songs)
    else:
        music_status(f"Could not find {song_name} in your Music folder.")


def play_random_music():
    songs = find_songs(MUSIC_DIR)

    if not songs:
        music_status("No supported songs found in your Music folder.")
        return

    random.shuffle(songs)
    play_playlist(songs)


def play_random_malayalam():
    songs = find_songs(MALAYALAM_DIR)

    if not songs:
        music_status("No Malayalam songs found in your Malayalam folder.")
        return

    random.shuffle(songs)
    play_playlist(songs)


def pause_music():
    if not music_loaded:
        music_status("There is no loaded song to pause.")
        return

    player.set_pause(1)
    music_status("Paused.")


def resume_music():
    if not music_loaded:
        music_status("There is no loaded song to resume.")
        return

    player.set_pause(0)
    music_status("Resumed.")


def stop_music():
    global music_loaded

    player.stop()
    music_loaded = False
    music_status("Stopped.")


def next_song():
    global current_song_index

    if not current_playlist:
        music_status("There is no playlist running.")
        return

    current_song_index += 1

    if current_song_index >= len(current_playlist):
        current_song_index = 0

    play_track(current_playlist[current_song_index])


def previous_song():
    global current_song_index

    if not current_playlist:
        music_status("There is no playlist running.")
        return

    current_song_index -= 1

    if current_song_index < 0:
        current_song_index = len(current_playlist) - 1

    play_track(current_playlist[current_song_index])


def replay_song():
    if current_song_path and current_song_path.exists():
        play_track(current_song_path)
    else:
        music_status("There is no previous song to replay.")


# =========================================================
# 6. NOTEPAD WRITING WITH CONFIRMATION
# =========================================================

pending_notepad_text = None


def create_letter_with_ai(request):
    global pending_notepad_text

    prompt = f"""
Write a complete, professional letter based on this request:

{request}

Requirements:
- Use a suitable formal letter format.
- Include a subject line.
- Use placeholders where personal details are missing.
- Do not invent qualifications, experience or personal details.
- Return only the letter, without extra commentary.
"""

    speak("I'll prepare that letter. One moment.")

    letter = ask_ai(prompt)
    if letter.startswith("I'm having trouble connecting to my AI service"):
        speak("I couldn't generate the letter, so I have not opened Notepad.")
        return

    pending_notepad_text = letter

    speak(
        "Your letter is ready. "
        "Would you like me to open Notepad and type it? "
        "Say yes to confirm or no to cancel."
    )


def find_notepad_window(timeout=12):
    """Wait for a visible Notepad window and return its Windows handle."""
    user32 = ctypes.windll.user32
    found = {"hwnd": None}
    enum_callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    def enum_callback(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buffer, length + 1)
        if "notepad" in title_buffer.value.lower():
            found["hwnd"] = hwnd
            return False
        return True

    callback = enum_callback_type(enum_callback)
    deadline = time.time() + timeout
    while time.time() < deadline:
        found["hwnd"] = None
        user32.EnumWindows(callback, 0)
        if found["hwnd"]:
            return found["hwnd"]
        time.sleep(0.25)
    return None


def type_into_notepad():
    global pending_notepad_text

    if not pending_notepad_text:
        speak("There is no prepared text to insert.")
        return

    try:
        # Launch Notepad and explicitly locate its window before pasting.
        subprocess.Popen(["notepad.exe"])
        hwnd = find_notepad_window(timeout=12)
        if not hwnd:
            speak(
                "Notepad did not open in time. Your prepared letter is still waiting. "
                "Please try confirming again."
            )
            return

        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.7)

        # Never paste unless Notepad is actually the foreground window.
        if user32.GetForegroundWindow() != hwnd:
            speak(
                "I opened Notepad, but Windows did not let me focus its window. "
                "Please click inside Notepad and try the confirmation again."
            )
            return

        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(pending_notepad_text)
        root.update()
        root.destroy()

        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.5)
        pending_notepad_text = None
        speak(
            "Your letter has been inserted into Notepad. "
            "Please review it and save it using Control and S."
        )

    except Exception as error:
        print("Notepad error:", error)
        speak(
            "I couldn't type into Notepad. Your letter is still waiting, "
            "so you can try confirming again."
        )

def cancel_pending_text():
    global pending_notepad_text

    pending_notepad_text = None
    speak("Okay, I cancelled the Notepad action.")


# =========================================================
# 7. WINDOWS COMMANDS
# =========================================================

def open_notepad():
    subprocess.Popen(["notepad.exe"])
    speak("Opening Notepad.")


def open_calculator():
    subprocess.Popen(["calc.exe"])
    speak("Opening Calculator.")


def tell_time():
    current_time = datetime.now().strftime("%I:%M %p")
    speak(f"The time is {current_time}.")


def tell_date():
    current_date = datetime.now().strftime("%A, %d %B %Y")
    speak(f"Today is {current_date}.")


# =========================================================
# 8. COMMAND CLEANING AND RECOGNITION
# =========================================================

def clean_command(command):
    command = command.lower().strip()
    command = re.sub(r"[^\w\s]", " ", command)
    command = re.sub(r"\s+", " ", command).strip()

    # Speech recognition may hear MJ as MG, M J, or similar.
    command = re.sub(r"^(mj|mg|m j|m g|angel)\s+", "", command)

    return command



# =========================================================
# 8A. SAFE PRODUCTIVITY, WEB, VISION AND VOICE HELPERS
# =========================================================
# Security boundary: this assistant deliberately has no arbitrary shell,
# PowerShell, admin, file-delete, password, or unrestricted keyboard command.
# All computer actions are dispatched through the allow-list and confirmation
# queue below. Web search opens a browser; it does not scrape pages silently.

def open_web_search(query):
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
    webbrowser.open(url)
    speak("I opened the search results in your default browser.")

def find_local_files(query):
    """Search filenames only, inside Documents and Desktop; never read file contents."""
    terms = [w for w in re.findall(r"[a-zA-Z0-9_-]+", query.lower()) if len(w) > 1]
    if not terms:
        speak("Please give me a filename or a few search words.")
        return
    roots = [Path.home() / "Documents", Path.home() / "Desktop"]
    matches = []
    for root in roots:
        if not root.exists():
            continue
        try:
            for item in root.rglob("*"):
                if item.is_file() and all(t in item.name.lower() for t in terms):
                    matches.append(item)
                    if len(matches) >= 30:
                        break
        except (PermissionError, OSError):
            continue
        if len(matches) >= 30:
            break
    if not matches:
        speak("I couldn't find matching filenames in Documents or Desktop.")
        return
    print("\nMatching file names (contents were not opened):")
    for item in matches:
        print(" -", item)
    speak(f"I found {len(matches)} matching file names. I've listed them in the terminal.")

def save_local_note(content):
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = NOTES_DIR / f"MJ_Note_{stamp}.txt"
    path.write_text(content.strip() + "\n", encoding="utf-8")
    speak(f"Your note was saved in Documents, in the MJ Notes folder. File name: {path.name}")

def analyze_screen_with_gemini():
    """Capture only after approval; disclose that the image is sent to Gemini."""
    try:
        screenshot = pyautogui.screenshot()
        prompt = (
            "Describe the visible screen and help with the user's question. "
            "Do not infer private facts beyond visible content. "
            "If passwords, payment details, or other secrets are visible, "
            "do not repeat them; warn the user that sensitive information is visible."
        )
        response = client.models.generate_content(
            model=MODEL,
            contents=[prompt, screenshot],
            config=types.GenerateContentConfig(temperature=0.3)
        )
        speak(response.text or "I couldn't interpret the screenshot.")
    except Exception as error:
        print("Screen analysis error:", error)
        speak("I couldn't analyze the screen. Check the terminal for details.")

def list_available_voices():
    try:
        voices = engine.getProperty("voices")
        print("\nAvailable text-to-speech voices:")
        for i, voice in enumerate(voices):
            print(f"{i}: {voice.name} | {voice.id}")
        speak(f"I found {len(voices)} installed voices. Their numbers and names are in the terminal.")
    except Exception as error:
        print("Voice listing error:", error)
        speak("I couldn't list the installed voices.")

def set_voice_by_index(index):
    global selected_voice_name
    voices = engine.getProperty("voices")
    if index < 0 or index >= len(voices):
        speak("That voice number is not available.")
        return
    selected_voice_name = str(voices[index].name)
    engine.setProperty("voice", voices[index].id)
    speak(f"Voice changed to {voices[index].name}.")

def find_voice_by_gender(gender):
    """Choose an installed system voice using voice metadata/name hints."""
    voices = engine.getProperty("voices")
    hints = {
        "female": ("female", "woman", "zira", "aria", "jenny", "susan", "hazel", "samantha", "eva", "heera", "swara", "veena"),
        "male": ("male", "man", "david", "mark", "guy", "ryan", "george", "ravi", "hemant")
    }
    candidates = []
    for index, voice in enumerate(voices):
        name = str(getattr(voice, "name", "")).lower()
        voice_id = str(getattr(voice, "id", "")).lower()
        metadata_gender = str(getattr(voice, "gender", "")).lower()
        score = 0
        if gender in metadata_gender:
            score += 10
        if any(token in name or token in voice_id for token in hints[gender]):
            score += 5
        if score:
            candidates.append((score, index, voice))
    if not candidates:
        speak(f"I couldn't find an installed {gender} voice. Say list voices to see what's available, or install another Windows speech voice first.")
        return
    candidates.sort(key=lambda item: (-item[0], item[1]))
    _, index, voice = candidates[0]
    request_permission("set_voice", index=index)


def set_voice_rate(rate):
    global speech_rate
    rate = max(120, min(240, int(rate)))
    speech_rate = rate
    engine.setProperty("rate", rate)
    speak(f"My speaking speed is now {rate}.")

def estimate_text_tone(text):
    """Very rough text-only tone estimate; not a mental-health assessment."""
    lower = text.lower()
    negative = ("sad", "upset", "angry", "tired", "stress", "stressed", "worried", "anxious", "bad day", "lonely")
    positive = ("happy", "excited", "great", "awesome", "good mood", "wonderful", "thank")
    if any(word in lower for word in negative):
        return "Your words may suggest a difficult or stressful moment. That's only a rough text-based impression, not a reliable reading of your emotions."
    if any(word in lower for word in positive):
        return "Your words sound positive or upbeat to me, though I can't reliably determine someone's emotions from text."
    return "I can't confidently infer your mood from that sentence. I can listen and respond supportively without trying to label it."



# Visible in-terminal audit trail only. MJ does not silently create a log file.
def log_action_event(action, outcome):
    print(f"[MJ ACTION] {datetime.now().isoformat(timespec='seconds')} | {action} | {outcome}")

TASKS_FILE = APP_DATA_DIR / "tasks.json"
active_reminders = []

def check_due_reminders():
    now = time.time()
    due = [item for item in active_reminders if item["due"] <= now]
    for item in due:
        active_reminders.remove(item)
        speak(f"Reminder: {item['message']}")

def load_tasks():
    try:
        if TASKS_FILE.exists():
            data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
    except Exception as error:
        print("Task list read error:", error)
    return []

def add_task_local(task_text):
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    tasks = load_tasks()
    tasks.append({"task": task_text, "done": False, "created": datetime.now().isoformat(timespec="seconds")})
    TASKS_FILE.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    speak("I've added that task to your local task list.")

def show_tasks_local():
    tasks = load_tasks()
    if not tasks:
        speak("Your local task list is empty.")
        return
    print("\nYour tasks:")
    for i, item in enumerate(tasks, 1):
        mark = "✓" if item.get("done") else " "
        print(f"{i}. [{mark}] {item.get('task', '')}")
    speak(f"You have {len(tasks)} tasks. The list is displayed in the terminal.")

def complete_task_local(index):
    tasks = load_tasks()
    if index < 1 or index > len(tasks):
        speak("I couldn't find that task number.")
        return
    tasks[index - 1]["done"] = True
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    TASKS_FILE.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    speak("That task is marked complete.")

def start_local_reminder(minutes, message):
    active_reminders.append({"due": time.time() + minutes * 60, "message": message})
    speak(f"Reminder set for {minutes} minutes from now. MJ must remain running for it to alert you.")

pending_action = None

ACTION_LABELS = {
    "open_notepad": "open Notepad",
    "open_calculator": "open Calculator",
    "open_apps": "open the requested approved Windows applications",
    "play_random": "play a random song from your Music folder",
    "play_malayalam": "play a random Malayalam song",
    "play_song": "play the requested local song",
    "pause_music": "pause the music",
    "resume_music": "resume the music",
    "stop_music": "stop the music",
    "next_song": "skip to the next song",
    "previous_song": "play the previous song",
    "replay_song": "replay the current song",
    "open_music_folder": "open your Music folder",
    "open_documents_folder": "open your Documents folder",
    "web_search": "open a web search in your browser",
    "find_files": "search file names in your Documents and Desktop folders",
    "save_note": "save a note in your Documents\\MJ Notes folder",
    "screen_analysis": "capture your screen and send it to Gemini for analysis",
    "set_voice_rate": "change MJ's speaking speed",
    "set_voice": "change MJ's speaking voice",
    "enable_wake_word": "enable wake-word mode",
    "disable_wake_word": "disable wake-word mode",
    "add_task": "save this task in your local task list",
    "show_tasks": "read and display your local task list",
    "complete_task": "mark the selected local task as complete",
    "set_reminder": "set a reminder while MJ is running",
}

def request_permission(action, **kwargs):
    global pending_action
    pending_action = {"action": action, "kwargs": kwargs}
    log_action_event(action, "permission_requested")
    if action == "screen_analysis":
        speak("This will capture your screen and send the screenshot to Google's Gemini service. It may contain private information. Do you approve? Say yes or no.")
    else:
        speak(f"May I {ACTION_LABELS.get(action, 'perform this action')}? Say yes to approve or no to cancel.")

def execute_pending_action():
    global pending_action, WAKE_WORD_REQUIRED, wake_session_until
    if not pending_action:
        return
    item = pending_action
    pending_action = None
    action, kw = item["action"], item["kwargs"]
    log_action_event(action, "approved")
    try:
        actions = {
            "open_notepad": lambda: open_notepad(),
            "open_calculator": lambda: open_calculator(),
            "play_random": lambda: play_random_music(),
            "play_malayalam": lambda: play_random_malayalam(),
            "play_song": lambda: play_song(kw["song_name"]),
            "pause_music": lambda: pause_music(),
            "resume_music": lambda: resume_music(),
            "stop_music": lambda: stop_music(),
            "next_song": lambda: next_song(),
            "previous_song": lambda: previous_song(),
            "replay_song": lambda: replay_song(),
            "open_music_folder": lambda: (os.startfile(str(MUSIC_DIR)), speak("Opened your Music folder.")),
            "open_documents_folder": lambda: (os.startfile(str(Path.home() / "Documents")), speak("Opened your Documents folder.")),
            "web_search": lambda: open_web_search(kw["query"]),
            "find_files": lambda: find_local_files(kw["query"]),
            "save_note": lambda: save_local_note(kw["content"]),
            "screen_analysis": lambda: analyze_screen_with_gemini(),
            "set_voice_rate": lambda: set_voice_rate(kw["rate"]),
            "set_voice": lambda: set_voice_by_index(kw["index"]),
        }
        if action == "enable_wake_word":
            WAKE_WORD_REQUIRED = True
            wake_session_until = 0
            speak("Wake-word mode is enabled. Start by saying Hey MJ.")
        elif action == "disable_wake_word":
            WAKE_WORD_REQUIRED = False
            speak("Wake-word mode is disabled.")
        elif action == "open_apps":
            allowed_apps = {"notepad": "notepad.exe", "calculator": "calc.exe"}
            for app_name in kw["apps"]:
                executable = allowed_apps.get(app_name)
                if executable:
                    subprocess.Popen([executable])
            speak("I opened the approved applications.")
        elif action == "add_task":
            add_task_local(kw["task"])
        elif action == "show_tasks":
            show_tasks_local()
        elif action == "complete_task":
            complete_task_local(kw["index"])
        elif action == "set_reminder":
            start_local_reminder(kw["minutes"], kw["message"])
        elif action in actions:
            actions[action]()
        else:
            speak("That action is not on my approved action list.")
    except Exception as error:
        print("Approved action failed:", error)
        speak("I couldn't complete that approved action. Check the terminal for details.")

def handle_yes_no(command):
    global pending_notepad_text, pending_action
    command = command.strip().lower()
    yes_starts = ("yes", "yeah", "yep", "okay", "ok", "sure", "confirm", "go ahead", "do it", "haan", "ha", "athe", "approved")
    no_starts = ("no", "nope", "cancel", "nahi", "illa", "don't", "stop")
    is_yes = any(command == w or command.startswith(w + " ") for w in yes_starts)
    is_no = any(command == w or command.startswith(w + " ") for w in no_starts)

    if pending_notepad_text is not None:
        if is_yes or any(p in command for p in ("open it", "type it", "open notepad", "type the letter", "paste the letter")):
            log_action_event("insert_prepared_letter_in_notepad", "approved")
            type_into_notepad()
            return True
        if is_no:
            log_action_event("insert_prepared_letter_in_notepad", "cancelled")
            cancel_pending_text()
            return True
        speak("Please say yes to open Notepad and type the prepared letter, or no to cancel.")
        return True

    if pending_action is not None:
        if is_yes:
            execute_pending_action()
            return True
        if is_no:
            cancelled_action = pending_action["action"]
            pending_action = None
            log_action_event(cancelled_action, "cancelled")
            speak("Cancelled. I did not perform that action.")
            return True
        speak("I'm waiting for your permission. Say yes to approve or no to cancel.")
        return True
    return False



def handle_command(raw_command):
    global wake_session_until
    raw = str(raw_command).strip()
    lower_raw = raw.lower()

    # Optional wake-word gate. The speech recognizer itself is cloud-based.
    if WAKE_WORD_REQUIRED:
        has_wake = lower_raw.startswith(("hey mj", "hey mg", "hi mj", "hello mj"))
        if has_wake:
            wake_session_until = time.time() + WAKE_SESSION_SECONDS
            raw = re.sub(r"^(hey|hi|hello)\s+m[jg]\s*", "", raw, flags=re.I).strip()
            if not raw:
                speak("I'm listening. What do you need?")
                return
        elif time.time() > wake_session_until:
            print("Wake word required. Say 'Hey MJ' first.")
            return

    command = clean_command(raw)
    if not command:
        return

    print("Recognized command:", command)

    # Output-language controls. These change MJ's reply language and female TTS voice;
    # microphone recognition remains configured separately in RECOGNITION_LANGUAGE.
    language_match = re.search(
        r"\b(?:speak|talk|switch|change|set|use)(?:\s+to)?\s+(malayalam|japanese|english)(?:\s+(?:please|mode|voice))?\b",
        command,
        flags=re.I,
    )
    if language_match:
        set_output_language(language_match.group(1).lower())
        return
    if command in {"malayalam", "malayalam mode", "japanese", "japanese mode", "english", "english mode"}:
        set_output_language(command.split()[0].lower())
        return

    # Music is an explicit local media control, not a Windows automation action.
    # Let it work even while an unrelated permission prompt is waiting.
    music_transport_intent = any(p in command for p in (
        "pause", "resume", "continue music", "continue the song",
        "stop music", "stop the music", "music stop", "stop playing",
        "next song", "next track", "skip song", "previous song",
        "last song", "replay", "repeat song", "play that again",
        "play again", "gaana roko", "gana roko", "music rok do",
        "gaana pause", "music band karo", "gaana band karo",
        "gana band karo", "agla gaana", "agla gana", "pichla gaana",
        "pichla gana"
    ))
    music_play_intent = (
        extract_music_request(command) is not None
        or any(p in command for p in ("play malayalam music", "play malayalam songs",
                                      "play malayalam song", "malayalam music",
                                      "malayalam paattu"))
    )
    if not (music_transport_intent or music_play_intent) and handle_yes_no(command):
        return

    # Exit MJ. This closes MJ only; it does not shut down Windows.
    if command in {"exit", "quit", "shutdown mj", "stop mj", "goodbye mj"}:
        speak("Goodbye. MJ is shutting down.")
        raise SystemExit

    if command in {"help", "what can you do", "show commands"}:
        speak("I can chat, change personality, play and control local music without confirmation, open Notepad or Calculator after approval, search the web after approval, search filenames after approval, save notes and tasks after approval, set session reminders after approval, and take and analyze a screenshot after separate approval. Music controls do not require confirmation.")
        print("\nExamples: open Notepad; play Malayalam music; search the web for Kerala news; find files named resume; make a note buy groceries; add task finish assignment; remind me in 10 minutes to take a break; analyze my screen.")
        return

    # Personality controls do not operate Windows or access files.
    if handle_personality_command(command):
        return
    if any(p in command for p in ("what mode are you in", "which mode are you in", "current mode")):
        speak(f"I'm currently in {current_personality} mode.")
        return
    if command in {"clear conversation", "clear chat history", "reset conversation"}:
        conversation_history.clear()
        speak("The current conversation context has been cleared.")
        return

    # TTS self-test: verifies that MJ can produce audible Windows speech.
    if command in {"test voice", "voice test", "test my voice", "check voice", "speak test"}:
        success = speak("This is a voice test. If you can hear me, MJ's speech output is working.")
        if not success:
            print("Voice test failed. Check the Windows output device and installed text-to-speech voices.")
        return

    # Voice configuration.
    if command in {"list voices", "show voices", "available voices", "show installed voices", "list available voices"}:
        list_available_voices()
        return
    if any(p in command for p in ("female voice", "woman voice", "voice to female", "voice to woman", "change mj voice to female", "change mj voice to woman", "speak like a woman", "talk like a woman", "change to female", "switch to female")):
        find_voice_by_gender("female")
        return
    if any(p in command for p in ("male voice", "man voice", "voice to male", "voice to man", "change mj voice to male", "change mj voice to man", "speak like a man", "talk like a man", "change to male", "switch to male")):
        find_voice_by_gender("male")
        return
    if command in {"custom voice", "choose a custom voice", "change custom voice", "choose another voice"}:
        list_available_voices()
        speak("Choose a voice number from the terminal, then say change voice to followed by that number.")
        return
    match = re.search(r"(?:change|set|switch)\s+(?:my\s+)?voice\s+(?:to\s+)?(\d+)", command)
    if match:
        request_permission("set_voice", index=int(match.group(1)))
        return
    match = re.search(r"(?:speak|talk|voice)\s+(?:faster|slower)", command)
    if match:
        current = int(engine.getProperty("rate"))
        new_rate = current + (20 if "faster" in command else -20)
        request_permission("set_voice_rate", rate=max(120, min(240, new_rate)))
        return
    if "speaking speed" in command and re.search(r"\d+", command):
        rate = int(re.search(r"\d+", command).group())
        request_permission("set_voice_rate", rate=rate)
        return

    # Wake-word setting.
    if any(p in command for p in ("enable wake word", "turn on wake word", "wake word on")):
        request_permission("enable_wake_word")
        return
    if any(p in command for p in ("disable wake word", "turn off wake word", "wake word off")):
        request_permission("disable_wake_word")
        return
    if "wake word status" in command:
        speak("Wake-word mode is " + ("enabled." if WAKE_WORD_REQUIRED else "disabled."))
        return

    # MUSIC CONTROLS ARE LOCAL MEDIA CONTROLS: no permission prompt required.
    # Resolve a specific title before treating the request as random playback.
    if any(p in command for p in ("play malayalam music", "play malayalam songs",
                                  "play malayalam song", "malayalam music",
                                  "malayalam paattu")):
        play_random_malayalam()
        return

    music_request = extract_music_request(command)
    if music_request:
        kind, title = music_request
        if kind == "random":
            play_random_music()
        else:
            match = search_song(title)
            if match:
                play_song(title)
            else:
                speak(f"I couldn't confidently match '{title}' to a file in your Music folder. "
                      "Please repeat the title, or say play random music.")
        return

    if any(p in command for p in ("pause", "pause music", "pause the music",
                                  "music pause", "gaana roko", "gana roko",
                                  "music rok do", "gaana pause")):
        pause_music()
        return
    if any(p in command for p in ("resume", "continue", "continue music",
                                  "continue the music", "resume music",
                                  "unpause", "continue the song", "music resume")):
        resume_music()
        return
    if any(p in command for p in ("stop music", "stop the music", "music stop",
                                  "stop playing", "music band karo",
                                  "gaana band karo", "gana band karo",
                                  "gaana rok do", "gana rok do")):
        stop_music()
        return
    if any(p in command for p in ("next song", "play next song", "next track",
                                  "skip song", "skip", "next gaana", "next gana",
                                  "agla gaana", "agla gana")):
        next_song()
        return
    if any(p in command for p in ("previous song", "play previous song",
                                  "last song", "previous", "pichla gaana",
                                  "pichla gana")):
        previous_song()
        return
    if any(p in command for p in ("replay", "replay song", "repeat song",
                                  "play that again")):
        replay_song()
        return

    # Windows apps and folders: always approval-gated.
    if command in {"open notepad", "start notepad", "open new notepad"}:
        request_permission("open_notepad")
        return
    if command in {"open calculator", "open calc", "start calculator"}:
        request_permission("open_calculator")
        return
    if "open notepad" in command and any(p in command for p in ("calculator", "calc")):
        request_permission("open_apps", apps=["notepad", "calculator"])
        return
    if any(p in command for p in ("open music folder", "show music folder")):
        request_permission("open_music_folder")
        return
    if any(p in command for p in ("open documents folder", "show documents folder")):
        request_permission("open_documents_folder")
        return

    # Date/time are read-only and do not require Windows interaction.
    if "current time" in command or command == "time":
        tell_time()
        return
    if "today date" in command or command == "date" or "current date" in command:
        tell_date()
        return

    # File-name search only; never reads file contents. Approval required.
    for prefix in ("find file ", "search files for ", "find files named ", "search my files for "):
        if command.startswith(prefix):
            query = command[len(prefix):].strip()
            if query:
                request_permission("find_files", query=query)
            else:
                speak("Tell me the filename or words to search for.")
            return

    # Browser search and live-information requests open the browser only after approval.
    if command.startswith(("search the web for ", "google ", "search online for ", "look up ")):
        query = re.sub(r"^(search the web for |google |search online for |look up )", "", raw, flags=re.I).strip()
        if query:
            request_permission("web_search", query=query)
        else:
            speak("What would you like me to search for?")
        return
    if "weather" in command:
        request_permission("web_search", query=raw)
        return
    if "news about " in command or "latest news" in command:
        request_permission("web_search", query=raw)
        return

    # Screen understanding: screenshot is not captured until explicit approval.
    if any(p in command for p in ("analyze my screen", "what is on my screen", "look at my screen",
                                  "explain this screen", "read my screen",
                                  "take a screenshot", "take screenshot",
                                  "capture my screen", "capture screen",
                                  "screenshot", "screen shot")):
        request_permission("screen_analysis")
        return

    # Productivity: generate note text first, then ask before writing to disk.
    if command.startswith(("make a note ", "create a note ", "save a note ", "write a note ")):
        note_request = re.sub(r"^(make a note |create a note |save a note |write a note )", "", raw, flags=re.I).strip()
        if not note_request:
            speak("What should the note contain?")
            return
        note_text = ask_ai("Turn this into a clear, concise note. Preserve the facts and do not invent details:\n" + note_request)
        if note_text.startswith("I'm having trouble connecting to my AI service"):
            speak("I couldn't prepare the note, so I have not saved anything.")
            return
        request_permission("save_note", content=note_text)
        return

    # Productivity task list and session reminders. Every file/timer action is approved.
    if command.startswith(("add task ", "remember task ", "create task ")):
        task_text = re.sub(r"^(add task |remember task |create task )", "", raw, flags=re.I).strip()
        if task_text:
            request_permission("add_task", task=task_text)
        else:
            speak("Tell me the task you want to add.")
        return
    if command in {"show tasks", "list tasks", "read my tasks"}:
        request_permission("show_tasks")
        return
    match = re.match(r"(?:complete task|finish task|mark task)\s+(\d+)", command)
    if match:
        request_permission("complete_task", index=int(match.group(1)))
        return
    reminder_match = re.match(r"remind me in (\d+) minutes? to (.+)", raw, flags=re.I)
    if reminder_match:
        request_permission("set_reminder", minutes=max(1, min(1440, int(reminder_match.group(1)))),
                           message=reminder_match.group(2).strip())
        return

    # Simple text-based tone reflection; no audio emotion detection or diagnosis.
    if any(p in command for p in ("how am i feeling", "analyze my mood", "guess my mood")):
        recent_user_text = raw
        for turn in reversed(conversation_history):
            if turn.get("role") == "user" and turn.get("parts"):
                recent_user_text = turn["parts"][0].get("text", raw)
                break
        speak(estimate_text_tone(recent_user_text))
        return

    # Letter creation retains the existing explicit Notepad confirmation flow.
    writing_words = ("write", "prepare", "create", "draft")
    letter_words = ("letter", "application", "job application", "leave letter", "request letter", "email")
    if any(w in command for w in writing_words) and any(w in command for w in letter_words):
        create_letter_with_ai(raw)
        return

    # Natural spoken-response requests. The final answer is always sent to TTS.
    # "Say" repeats the requested words literally; "ask me" generates one question.
    say_match = re.match(r"^(?:mj\s+)?(?:say|repeat after me)\s+(.+)$", raw, flags=re.I)
    if say_match:
        speak(say_match.group(1).strip())
        return

    ask_match = re.match(r"^(?:mj\s+)?ask me(?:\s+(?:a question|something))?(?:\s+about)?\s*(.*)$", raw, flags=re.I)
    if ask_match:
        topic = ask_match.group(1).strip()
        if not topic:
            topic = "an interesting general topic"
        prompt = (
            f"Ask the user exactly one engaging, clear question about {topic}. "
            "Do not answer the question yourself. Keep it natural for a spoken conversation, "
            "then stop and wait for the user's response."
        )
        speak(ask_ai(prompt))
        return

    topic_match = re.match(r"^(?:mj\s+)?(?:speak about|talk about|tell me about|tell about|explain|say something about)\s+(.+)$", raw, flags=re.I)
    if topic_match:
        topic = topic_match.group(1).strip()
        prompt = (
            f"Speak to the user about {topic}. Give a clear, engaging explanation suitable for listening, "
            "start with a short introduction, organise the key points naturally, and avoid tables or visual-only formatting. "
            "Use enough detail to be useful, but keep the answer comfortable to hear aloud."
        )
        speak(ask_ai(prompt))
        return

    tell_match = re.match(r"^(?:mj\s+)?tell me\s+(.+)$", raw, flags=re.I)
    if tell_match:
        request = tell_match.group(1).strip()
        speak(ask_ai("Tell me about this in a clear, conversational way suitable for speech: " + request))
        return

    # General AI conversation. Gemini is not allowed to claim local actions.
    answer = ask_ai(raw)
    speak(answer)


# =========================================================
# 10. MICROPHONE
# =========================================================

recognizer = sr.Recognizer()
recognizer.dynamic_energy_threshold = True
recognizer.pause_threshold = 0.65
recognizer.phrase_threshold = 0.25
recognizer.non_speaking_duration = 0.4
recognizer.dynamic_energy_adjustment_ratio = 1.5


def listen(timeout=10):
    try:
        with sr.Microphone() as source:
            print("\nListening... Speak clearly and keep a little distance from the microphone.")
            try:
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=15
                )
            except sr.WaitTimeoutError:
                return None

        print("Understanding your voice...")
        try:
            text = recognizer.recognize_google(
                audio,
                language=RECOGNITION_LANGUAGE
            )
        except sr.UnknownValueError:
            print("Speech was detected, but Google could not recognise the words.")
            print("Tip: reduce background music/noise, speak a little slower, and check the Windows input microphone.")
            return None
        except sr.RequestError as error:
            print("Google speech recognition service error:", error)
            speak("My online speech recognition service is unavailable. Please check your internet connection.")
            return None

        print("You:", text)
        return text

    except OSError as error:
        print("Microphone device error:", error)
        speak("I can't access the microphone. Check the Windows input microphone and permissions.")
        time.sleep(1)
        return None


# =========================================================
# 11. MJ DESKTOP INTERFACE
# =========================================================

class QueueWriter:
    """Redirect print output into the desktop activity panel safely."""
    def __init__(self, output_queue):
        self.output_queue = output_queue

    def write(self, message):
        if message:
            self.output_queue.put(("log", str(message)))

    def flush(self):
        pass


class MJDesktopApp:
    """Warm, polished light-theme desktop shell for MJ."""
    BG = "#f4f5fa"
    PANEL = "#ffffff"
    PANEL_SOFT = "#f8f9fd"
    TEXT = "#20233a"
    MUTED = "#858ba3"
    PURPLE = "#6d5ce8"
    PURPLE_DARK = "#5746d6"
    BLUE = "#55a8ed"
    GREEN = "#159b76"
    BORDER = "#e7e9f1"

    def __init__(self, root):
        self.root = root
        self.root.title("MJ | Personal AI")
        self.root.geometry("1120x790")
        self.root.minsize(900, 680)
        self.root.configure(bg=self.BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.events = queue.Queue()
        self.commands = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        self.listening = False
        self.original_stdout = sys.stdout
        sys.stdout = QueueWriter(self.events)

        self._build_ui()
        self.root.after(100, self._drain_events)
        self._log("Welcome! MJ desktop interface is ready.\n")
        self._log("Microphone is off. Press Start listening when you are ready.\n")
        self._log("Google Speech Recognition, Gemini and Edge TTS require internet.\n")

    def _card(self, parent, **kwargs):
        return tk.Frame(parent, bg=self.PANEL, highlightbackground=self.BORDER,
                        highlightthickness=1, **kwargs)

    def _build_ui(self):
        # Header
        header = tk.Frame(self.root, bg=self.BG)
        header.pack(fill="x", padx=28, pady=(18, 12))
        brand = tk.Frame(header, bg=self.BG)
        brand.pack(side="left")
        logo = tk.Label(brand, text="MJ", bg="#20212b", fg="white",
                        font=("Segoe UI Semibold", 13), width=4, height=2)
        logo.pack(side="left", padx=(0, 12))
        name_col = tk.Frame(brand, bg=self.BG)
        name_col.pack(side="left")
        tk.Label(name_col, text="MJ", bg=self.BG, fg=self.TEXT,
                 font=("Segoe UI Semibold", 17)).pack(anchor="w")
        tk.Label(name_col, text="Your personal AI companion", bg=self.BG,
                 fg=self.MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        right = tk.Frame(header, bg=self.BG)
        right.pack(side="right")
        self.language_buttons = {}
        for code, label, language in [
            ("EN", "EN", "english"), ("ML", "ML", "malayalam"), ("JA", "JA", "japanese")
        ]:
            btn = tk.Button(right, text=label, command=lambda lang=language: self.select_language(lang),
                            relief="flat", bd=0, padx=12, pady=7,
                            bg="#eeecff" if language == OUTPUT_LANGUAGE else self.PANEL,
                            fg=self.PURPLE if language == OUTPUT_LANGUAGE else self.MUTED,
                            activebackground="#eeecff", activeforeground=self.PURPLE,
                            font=("Segoe UI Semibold", 9), cursor="hand2")
            btn.pack(side="left", padx=2)
            self.language_buttons[language] = btn
        tk.Label(right, text="  •  Female Neural Voice", bg=self.BG, fg="#4d5872",
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))

        # Main welcome card
        main_card = self._card(self.root)
        main_card.pack(fill="x", padx=28, pady=(8, 14))
        top_line = tk.Frame(main_card, bg=self.PANEL)
        top_line.pack(fill="x", padx=28, pady=(22, 12))
        self.status = tk.Label(top_line, text="●  READY", bg="#e5f6f0", fg=self.GREEN,
                               font=("Segoe UI Semibold", 9), padx=12, pady=6)
        self.status.pack(side="left")
        tk.Label(top_line, text="Music controls are silent   •   System actions ask for approval",
                 bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 9)).pack(side="right")

        separator = tk.Frame(main_card, bg=self.BORDER, height=1)
        separator.pack(fill="x", padx=24, pady=(8, 0))

        hero = tk.Frame(main_card, bg=self.PANEL)
        hero.pack(fill="x", padx=34, pady=(22, 28))
        orb_wrap = tk.Frame(hero, bg=self.PANEL, width=210, height=205)
        orb_wrap.pack(side="left", padx=(0, 30))
        orb_wrap.pack_propagate(False)
        self.orb = tk.Canvas(orb_wrap, width=205, height=205, bg=self.PANEL,
                             highlightthickness=0)
        self.orb.pack(expand=True)
        self._draw_orb(False)

        hero_text = tk.Frame(hero, bg=self.PANEL)
        hero_text.pack(side="left", fill="both", expand=True, pady=(12, 0))
        tk.Label(hero_text, text="Good day. I'm MJ.", bg=self.PANEL, fg="#17192b",
                 font=("Segoe UI Semibold", 27)).pack(anchor="w")
        tk.Label(hero_text,
                 text="Your voice-first personal assistant. Speak naturally in English, Malayalam, or Japanese.",
                 bg=self.PANEL, fg="#4e5872", font=("Segoe UI", 12),
                 wraplength=700, justify="left").pack(anchor="w", pady=(8, 5))
        tk.Label(hero_text,
                 text="Thoughtful help for everyday tasks — with your approval before computer actions.",
                 bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 10),
                 wraplength=700, justify="left").pack(anchor="w", pady=(0, 18))

        actions = tk.Frame(hero_text, bg=self.PANEL)
        actions.pack(anchor="w")
        self.start_btn = tk.Button(actions, text="🎙  Start listening",
                                   command=self.start_listening, bg="#20212b", fg="white",
                                   activebackground="#343544", activeforeground="white",
                                   relief="flat", bd=0, padx=20, pady=12,
                                   font=("Segoe UI Semibold", 10), cursor="hand2")
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(actions, text="■  Stop", command=self.stop_listening,
                                  bg="#f0f1f6", fg="#424a60", activebackground="#e4e6ef",
                                  relief="flat", bd=0, padx=18, pady=12,
                                  font=("Segoe UI Semibold", 10), cursor="hand2",
                                  state="disabled")
        self.stop_btn.pack(side="left", padx=(10, 0))

        suggestions = tk.Frame(hero_text, bg=self.PANEL)
        suggestions.pack(anchor="w", pady=(14, 0))
        for text in ("Tell me a funny joke", "Speak Malayalam", "Speak Japanese"):
            tk.Button(suggestions, text=f"“{text}”",
                      command=lambda value=text: self.submit_suggestion(value),
                      bg=self.PANEL_SOFT, fg="#4e5872", activebackground="#eeecff",
                      relief="flat", bd=0, padx=11, pady=7,
                      font=("Segoe UI", 9), cursor="hand2").pack(side="left", padx=(0, 7))

        # Command composer
        composer = self._card(self.root)
        composer.pack(fill="x", padx=28, pady=(0, 14))
        command_row = tk.Frame(composer, bg=self.PANEL)
        command_row.pack(fill="x", padx=18, pady=16)
        tk.Label(command_row, text="›", bg=self.PANEL, fg="#a1a8bd",
                 font=("Segoe UI", 20)).pack(side="left", padx=(2, 10))
        self.command_entry = tk.Entry(command_row, bg="#f1f2f7", fg=self.TEXT,
                                      insertbackground=self.PURPLE, relief="flat",
                                      font=("Segoe UI", 11), bd=0)
        self.command_entry.pack(side="left", fill="x", expand=True, ipady=13, padx=(0, 10))
        self.command_entry.insert(0, "Type a command or ask MJ anything…")
        self.command_entry.bind("<FocusIn>", self._clear_placeholder)
        self.command_entry.bind("<Return>", lambda _event: self.send_command())
        tk.Button(command_row, text="Send", command=self.send_command,
                  bg="#eeecff", fg=self.PURPLE_DARK, activebackground="#e2deff",
                  relief="flat", bd=0, padx=20, pady=11,
                  font=("Segoe UI Semibold", 10), cursor="hand2").pack(side="right")

        # Conversation / activity panel
        conversation = self._card(self.root)
        conversation.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        title_row = tk.Frame(conversation, bg=self.PANEL)
        title_row.pack(fill="x", padx=22, pady=(16, 8))
        tk.Label(title_row, text="Conversation", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 12)).pack(side="left")
        tk.Label(title_row, text="  LIVE ACTIVITY", bg="#f1f2f7", fg=self.MUTED,
                 font=("Segoe UI", 8), padx=9, pady=4).pack(side="left", padx=10)
        tk.Label(title_row, text="Your session stays on this device",
                 bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 8)).pack(side="right")

        self.log = tk.Text(conversation, bg=self.PANEL, fg="#46506a",
                           insertbackground=self.PURPLE, relief="flat", wrap="word",
                           font=("Segoe UI", 10), state="disabled", height=9,
                           padx=22, pady=10, spacing1=4, spacing3=5)
        self.log.pack(fill="both", expand=True, padx=2, pady=(0, 12))

    def select_language(self, language):
        set_output_language(language)
        for key, btn in self.language_buttons.items():
            active = key == language
            btn.configure(bg="#eeecff" if active else self.PANEL,
                          fg=self.PURPLE if active else self.MUTED)

    def submit_suggestion(self, value):
        self.command_entry.delete(0, "end")
        self.command_entry.insert(0, value)
        self.send_command()

    def _draw_orb(self, active):
        self.orb.delete("all")
        cx = cy = 102
        # Soft layered blue-violet orb with a gentle halo, deliberately not sci-fi HUD.
        self.orb.create_oval(19, 19, 185, 185, fill="#f1efff", outline="")
        self.orb.create_oval(31, 28, 175, 172, fill="#d9e7ff", outline="")
        self.orb.create_oval(39, 38, 165, 164, fill="#8c9df5", outline="")
        self.orb.create_oval(49, 45, 155, 155, fill="#58a9ec", outline="")
        self.orb.create_oval(62, 55, 140, 137, fill="#6b8eea", outline="")
        self.orb.create_oval(70, 61, 134, 125, fill="#78b6f1", outline="")
        self.orb.create_text(cx, cy, text="MJ", fill="white",
                             font=("Segoe UI Semibold", 19))
        if active:
            self.orb.create_oval(11, 11, 193, 193, outline="#c8c0ff", width=3)

    def _clear_placeholder(self, _event=None):
        if self.command_entry.get() == "Type a command or ask MJ anything…":
            self.command_entry.delete(0, "end")

    def _log(self, message):
        self.log.configure(state="normal")
        self.log.insert("end", message)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _drain_events(self):
        try:
            while True:
                kind, message = self.events.get_nowait()
                if kind == "log":
                    self._log(message)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_events)

    def start_listening(self):
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()
        self.listening = True
        self.status.configure(text="●  LISTENING", bg="#e5f6f0", fg=self.GREEN)
        self._draw_orb(True)
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.worker = threading.Thread(target=self._assistant_loop, daemon=True,
                                       name="MJ-Assistant")
        self.worker.start()

    def stop_listening(self):
        self.stop_event.set()
        self.listening = False
        self.status.configure(text="●  STOPPING…", bg="#fff5e7", fg="#b87927")
        self._log("\nStopping microphone after the current listen cycle…\n")

    def send_command(self):
        command = self.command_entry.get().strip()
        if not command or command == "Type a command or ask MJ anything…":
            return
        self.command_entry.delete(0, "end")
        self._log(f"\nYou: {command}\n")
        if not (self.worker and self.worker.is_alive()):
            self.start_listening()
        self.commands.put(command)

    def _assistant_loop(self):
        try:
            speak("Hello! MJ is online. Your desktop assistant is ready.")
            print("\nPrivacy: microphone speech is transcribed using Google's online speech recognition.")
            print("Gemini receives your text prompts; screen images are sent only after screen-analysis approval.")
            print("Female Edge voices: English, Malayalam and Japanese.")
            print("Use the language buttons or say 'speak Malayalam', 'speak Japanese', or 'speak English'.")
            print("Computer actions that require permission will ask before proceeding.")
            print("Calibrating microphone. Please stay quiet...")
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=1.2)
            print("Microphone ready. MJ is listening.")
            while not self.stop_event.is_set():
                check_due_reminders()
                try:
                    typed = self.commands.get_nowait()
                except queue.Empty:
                    typed = None
                command = typed if typed else listen(timeout=1)
                if command:
                    try:
                        handle_command(command)
                    except SystemExit:
                        self.stop_event.set()
                        break
                    except Exception as error:
                        print("Command error:", error)
                        speak("Something went wrong while processing that command.")
        except Exception as error:
            print("MJ startup error:", error)
            speak("I encountered a problem starting my microphone.")
        finally:
            self.root.after(0, self._worker_stopped)

    def _worker_stopped(self):
        self.listening = False
        self.status.configure(text="●  READY", bg="#e5f6f0", fg=self.GREEN)
        self._draw_orb(False)
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self._log("\nMJ microphone session stopped.\n")

    def close(self):
        self.stop_event.set()
        try:
            player.stop()
            player.release()
            vlc_instance.release()
        except Exception:
            pass
        try:
            if speech_tts_player is not None:
                speech_tts_player.stop()
            if speech_tts_instance is not None:
                speech_tts_instance.release()
        except Exception:
            pass
        sys.stdout = self.original_stdout
        self.root.destroy()


def main():
    root = tk.Tk()
    MJDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
