
import os
import re
import random
import subprocess
import time
from pathlib import Path
from datetime import datetime

import pyttsx3
import speech_recognition as sr
import vlc
import pyautogui

from dotenv import load_dotenv
from google import genai
from google.genai import types


# =========================================================
# 1. CONFIGURATION
# =========================================================

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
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


# =========================================================
# 2. VOICE ENGINE
# =========================================================

engine = pyttsx3.init()
engine.setProperty("rate", 175)
engine.setProperty("volume", 1.0)


def speak(text):
    """Speak text and also display it."""
    text = str(text).strip()

    if not text:
        return

    print("\nMJ:", text, "\n")

    try:
        engine.say(text)
        engine.runAndWait()
    except Exception as error:
        print("Voice error:", error)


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
        "normal mode",
        "be normal",
        "default mode",
        "reset personality",
        "back to normal",
        "switch to normal"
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
    """Send a question to Gemini and return its answer."""

    system_instruction = f"""
You are MJ, a personal desktop AI assistant.

Current personality:
{current_personality}

Personality instructions:
{PERSONALITIES[current_personality]}

Important rules:
- Speak naturally, as in a real conversation.
- Answer in the language the user is using.
- You can understand English, Hindi, Malayalam and Hinglish.
- Keep ordinary spoken answers reasonably concise.
- Give detailed answers when the user asks for detail.
- Never claim you performed an action unless the program did it.
- Never claim you can see the user's screen, files, GPS or private data.
- You can explain how to perform tasks on Windows.
- If a request requires a local command, do not pretend it was completed.
"""

    conversation_history.append({
        "role": "user",
        "parts": [{"text": question}]
    })

    # Keep the most recent conversation context.
    recent_history = conversation_history[-12:]

    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=recent_history,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.7
            )
        )

        answer = response.text or "I couldn't prepare a response."

        conversation_history.append({
            "role": "model",
            "parts": [{"text": answer}]
        })

        return answer

    except Exception as error:
        print("Gemini error:", error)

        # Remove the unanswered question from history.
        if conversation_history:
            conversation_history.pop()

        return (
            "I'm having trouble connecting to my AI service. "
            "Please try again in a moment."
        )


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


def search_song(song_name):
    songs = find_songs(MUSIC_DIR)

    if not songs:
        return None

    query = re.sub(r"[^a-z0-9 ]", " ", song_name.lower())
    query_words = set(query.split())

    if not query_words:
        return None

    best_match = None
    best_score = 0

    for song in songs:
        name = re.sub(
            r"[^a-z0-9 ]",
            " ",
            song.stem.lower()
        )

        if query in name:
            return song

        name_words = set(name.split())
        score = len(query_words & name_words)

        if score > best_score:
            best_score = score
            best_match = song

    if best_score >= 1:
        return best_match

    return None


def play_track(song):
    global current_song_path, music_loaded

    try:
        player.stop()

        media = vlc_instance.media_new(str(song))
        player.set_media(media)

        result = player.play()

        if result == -1:
            speak("I couldn't start that song.")
            return False

        current_song_path = song
        music_loaded = True

        speak(f"Playing {song.stem}")
        return True

    except Exception as error:
        print("Music error:", error)
        speak("There was a problem playing that song.")
        return False


def play_playlist(songs):
    global current_playlist, current_song_index

    if not songs:
        speak("I couldn't find any songs in your music folder.")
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
        speak(f"I couldn't find {song_name} in your music folder.")


def play_random_music():
    songs = find_songs(MUSIC_DIR)

    if not songs:
        speak("Your music folder doesn't contain any supported songs.")
        return

    random.shuffle(songs)
    play_playlist(songs)


def play_random_malayalam():
    songs = find_songs(MALAYALAM_DIR)

    if not songs:
        speak("I couldn't find Malayalam songs in your Malayalam folder.")
        return

    random.shuffle(songs)
    play_playlist(songs)


def pause_music():
    if not music_loaded:
        speak("There is no loaded song to pause.")
        return

    player.set_pause(1)
    speak("Music paused.")


def resume_music():
    if not music_loaded:
        speak("There is no loaded song to resume.")
        return

    player.set_pause(0)
    speak("Music resumed.")


def stop_music():
    global music_loaded

    player.stop()
    music_loaded = False
    speak("Music stopped.")


def next_song():
    global current_song_index

    if not current_playlist:
        speak("There is no playlist running.")
        return

    current_song_index += 1

    if current_song_index >= len(current_playlist):
        current_song_index = 0

    play_track(current_playlist[current_song_index])


def previous_song():
    global current_song_index

    if not current_playlist:
        speak("There is no playlist running.")
        return

    current_song_index -= 1

    if current_song_index < 0:
        current_song_index = len(current_playlist) - 1

    play_track(current_playlist[current_song_index])


def replay_song():
    if current_song_path and current_song_path.exists():
        play_track(current_song_path)
    else:
        speak("There is no previous song to replay.")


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

    pending_notepad_text = letter

    speak(
        "Your letter is ready. "
        "Would you like me to open Notepad and type it? "
        "Say yes to confirm or no to cancel."
    )


def type_into_notepad():
    global pending_notepad_text

    if not pending_notepad_text:
        speak("There is no prepared text to insert.")
        return

    try:
        subprocess.Popen(["notepad.exe"])
        time.sleep(2)

        # Use the system clipboard through tkinter.
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(pending_notepad_text)
        root.update()
        root.destroy()

        # Paste into the newly opened Notepad window.
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.5)

        pending_notepad_text = None

        speak(
            "Your letter has been typed into Notepad. "
            "Please review it and save it using Control and S."
        )

    except Exception as error:
        print("Notepad error:", error)
        speak(
            "I couldn't type into Notepad. "
            "Please make sure Notepad is open and try again."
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
    command = re.sub(r"^(mj|mg|m j|m g)\s+", "", command)

    return command


def handle_yes_no(command):
    global pending_notepad_text

    yes_words = {
        "yes", "yeah", "yep", "okay", "ok",
        "sure", "confirm", "do it", "go ahead",
        "haan", "ha", "athe"
    }

    no_words = {
        "no", "nope", "cancel", "don't",
        "stop", "nahi", "illa"
    }

    if pending_notepad_text is not None:
        if command in yes_words:
            type_into_notepad()
            return True

        if command in no_words:
            cancel_pending_text()
            return True

    return False


# =========================================================
# 9. MAIN COMMAND HANDLER
# =========================================================

def handle_command(raw_command):
    command = clean_command(raw_command)

    if not command:
        return

    print("Recognized command:", command)

    # Exit
    if command in {"exit", "quit", "shutdown mj", "stop mj", "goodbye mj"}:
        speak("Goodbye! MJ is shutting down.")
        raise SystemExit

    # Confirm or cancel a pending Notepad action.
    if handle_yes_no(command):
        return

    # Personality switching
    if handle_personality_command(command):
        return

    # Ask which personality is active.
    if any(phrase in command for phrase in [
        "what mode are you in",
        "which mode are you in",
        "current mode"
    ]):
        speak(f"I'm currently in {current_personality} mode.")
        return

    # Clear conversation history.
    if command in {
        "clear conversation",
        "clear chat history",
        "reset conversation"
    }:
        conversation_history.clear()
        speak("Our conversation history has been cleared.")
        return

    # -----------------------------------------------------
    # MUSIC COMMANDS
    # -----------------------------------------------------

    if command in {
        "pause", "pause music", "pause the music",
        "stop music temporarily"
    }:
        pause_music()
        return

    if command in {
        "resume", "continue", "continue music",
        "continue the music", "resume music",
        "play again", "unpause"
    }:
        resume_music()
        return

    if command in {
        "stop music", "stop the music", "music stop"
    }:
        stop_music()
        return

    if command in {
        "next", "next song", "skip", "skip song",
        "play next song"
    }:
        next_song()
        return

    if command in {
        "previous", "previous song", "last song",
        "play previous song"
    }:
        previous_song()
        return

    if command in {
        "replay", "replay song", "repeat song"
    }:
        replay_song()
        return

    if any(phrase in command for phrase in [
        "play malayalam music",
        "play malayalam songs",
        "play malayalam song",
        "malayalam music"
    ]):
        play_random_malayalam()
        return

    if command in {
        "play music", "play songs", "play song",
        "start music", "play some music",
        "play music for me"
    }:
        play_random_music()
        return

    # "Play <song name>"
    if command.startswith("play "):
        song_name = command[5:].strip()

        if song_name and song_name not in {
            "music", "songs", "song", "some music"
        }:
            play_song(song_name)
            return

    # -----------------------------------------------------
    # WINDOWS COMMANDS
    # -----------------------------------------------------

    if command in {
        "open notepad", "start notepad",
        "open new notepad"
    }:
        open_notepad()
        return

    if command in {
        "open calculator", "open calc",
        "start calculator"
    }:
        open_calculator()
        return

    if "current time" in command or command == "time":
        tell_time()
        return

    if "today date" in command or command == "date" or "current date" in command:
        tell_date()
        return

    # -----------------------------------------------------
    # LETTER / NOTEPAD WRITING
    # -----------------------------------------------------

    writing_words = [
        "write", "prepare", "create", "draft"
    ]

    letter_words = [
        "letter", "application", "job application",
        "leave letter", "request letter", "email"
    ]

    if (
        any(word in command for word in writing_words)
        and any(word in command for word in letter_words)
    ):
        create_letter_with_ai(raw_command)
        return

    # -----------------------------------------------------
    # GENERAL AI CONVERSATION
    # -----------------------------------------------------

    answer = ask_ai(raw_command)
    speak(answer)


# =========================================================
# 10. MICROPHONE
# =========================================================

recognizer = sr.Recognizer()
recognizer.dynamic_energy_threshold = True
recognizer.pause_threshold = 0.8
recognizer.non_speaking_duration = 0.5


def listen():
    with sr.Microphone() as source:
        print("\nListening... Speak now!")

        try:
            audio = recognizer.listen(
                source,
                timeout=8,
                phrase_time_limit=12
            )

            print("Understanding your voice...")

            text = recognizer.recognize_google(
                audio,
                language=RECOGNITION_LANGUAGE
            )

            print("You:", text)
            return text

        except sr.WaitTimeoutError:
            return None

        except sr.UnknownValueError:
            print("I couldn't understand that. Try again.")
            return None

        except sr.RequestError as error:
            print("Speech recognition service error:", error)
            speak("My speech recognition service is unavailable.")
            return None


# =========================================================
# 11. START MJ
# =========================================================

def main():
    speak(
        "Hello! MJ is online. "
        "Music controls and conversation are ready."
    )

    print("\nCalibrating microphone. Please stay quiet...")

    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(
                source,
                duration=1
            )

        print("Microphone ready.")

        while True:
            command = listen()

            if command:
                try:
                    handle_command(command)

                except SystemExit:
                    break

                except Exception as error:
                    print("Command error:", error)
                    speak("Something went wrong while processing that command.")

    except KeyboardInterrupt:
        print("\nMJ stopped by keyboard.")

    except Exception as error:
        print("Startup error:", error)
        speak("I encountered a problem starting my microphone.")

    finally:
        try:
            player.stop()
            player.release()
            vlc_instance.release()
        except Exception:
            pass

        speak("MJ has shut down safely.")


if __name__ == "__main__":
    main()
