
import os
import time
import ctypes
import webbrowser
from urllib.parse import quote_plus
from datetime import datetime

import pyttsx3
import speech_recognition as sr
from dotenv import load_dotenv
from google import genai

# ---------------- CONFIGURATION ----------------

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise RuntimeError("Gemini API key missing. Check your .env file.")

client = genai.Client(api_key=api_key)
MODEL = "gemini-3.5-flash-lite"

# ---------------- VOICE ENGINE ----------------

engine = pyttsx3.init()
engine.setProperty("rate", 175)
engine.setProperty("volume", 1.0)

def speak(text):
    print("\nMJ:", text)
    engine.say(text)
    engine.runAndWait()

# ---------------- AI CONVERSATION ----------------

history = []

def ask_ai(question):
    global history

    history.append({
        "role": "user",
        "parts": [{"text": question}]
    })

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=history,
                config={
                    "system_instruction": (
                        "You are MJ, a friendly and intelligent AI "
                        "voice assistant. Give natural, helpful and "
                        "clear answers. Speak in English, Hindi or "
                        "Malayalam depending on the user's language. "
                        "Keep spoken answers reasonably concise."
                    )
                }
            )

            answer = response.text or "I couldn't generate an answer."

            history.append({
                "role": "model",
                "parts": [{"text": answer}]
            })

            history = history[-12:]
            return answer

        except Exception as error:
            error_text = str(error)
            print("AI ERROR:", error_text)

            # Retry temporary server errors
            if "503" in error_text or "UNAVAILABLE" in error_text:
                if attempt < 2:
                    print("Gemini is busy. Retrying...")
                    time.sleep(2 * (attempt + 1))
                    continue

            history.pop()
            return (
                "My AI service is temporarily unavailable. "
                "Please try again in a little while."
            )

    history.pop()
    return "I couldn't connect to my AI brain. Please try again."

# ---------------- MUSIC CONTROL ----------------

def media_key(key):
    """Send a Windows media-control key."""
    try:
        VK_MEDIA_STOP = 0xB2
        VK_MEDIA_PLAY_PAUSE = 0xB3
        KEYEVENTF_KEYUP = 0x0002

        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(
            key, 0, KEYEVENTF_KEYUP, 0
        )
        return True

    except Exception as error:
        print("MEDIA ERROR:", error)
        return False


def play_music(command):
    command = command.lower()

    if "random malayalam" in command:
        search = "random Malayalam hit songs"

    elif "malayalam songs" in command:
        search = "popular Malayalam songs"

    elif "sai abhyankkar" in command:
        search = "Sai Abhyankkar songs"

    elif command.strip() in [
        "play music", "play some music", "play a song"
    ]:
        search = "popular music songs"

    else:
        search = command

        for word in ["mj", "please", "play", "song"]:
            search = search.replace(word, " ")

        search = " ".join(search.split())

    if not search:
        search = "popular music songs"

    url = "https://www.youtube.com/results?search_query=" + quote_plus(search)

    webbrowser.open(url)
    speak("Here are the music results for " + search)


def pause_music():
    if media_key(0xB3):
        speak("Pausing or resuming music.")
    else:
        speak("I couldn't control the media player.")


def stop_music():
    if media_key(0xB2):
        speak("Stopping music.")
    else:
        speak("I couldn't stop the music.")

# ---------------- COMMAND HANDLER ----------------

def handle_command(command):
    command = command.lower().strip()

    print("You:", command)

    # Stop MJ
    if any(x in command for x in [
        "stop mj", "exit mj", "quit mj", "goodbye"
    ]):
        speak("Goodbye! MJ is going offline.")
        return False

    # Music pause
    elif any(x in command for x in [
        "pause music", "pause the music",
        "resume music", "resume the music",
        "continue music"
    ]):
        pause_music()

    # Stop music
    elif "stop music" in command:
        stop_music()

    # Play music
    elif "play" in command and any(
        x in command for x in [
            "music", "song", "songs", "karuppu",
            "sai abhyankkar", "malayalam"
        ]
    ):
        play_music(command)

    # Open Notepad
    elif "open notepad" in command:
        import subprocess
        subprocess.Popen(["notepad.exe"])
        speak("Opening Notepad.")

    # Open Calculator
    elif "open calculator" in command:
        import subprocess
        subprocess.Popen(["calc.exe"])
        speak("Opening Calculator.")

    # Current time
    elif "time" in command:
        current_time = datetime.now().strftime("%I:%M %p")
        speak("The time is " + current_time)

    # Today's date
    elif "date" in command or "today" in command:
        today = datetime.now().strftime("%d %B %Y")
        speak("Today's date is " + today)

    # General AI question
    else:
        answer = ask_ai(command)
        speak(answer)

    return True

# ---------------- MAIN PROGRAM ----------------

recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8

speak("Hello! MJ is online. Your AI and music features are ready.")

running = True

while running:
    try:
        with sr.Microphone() as source:
            print("\nListening... Speak now!")

            audio = recognizer.listen(
                source,
                timeout=8,
                phrase_time_limit=10
            )

        print("Understanding your voice...")

        command = recognizer.recognize_google(audio)

        running = handle_command(command)

    except sr.WaitTimeoutError:
        print("No voice detected. Listening again...")

    except sr.UnknownValueError:
        speak("Sorry, I couldn't understand that.")

    except sr.RequestError as error:
        print("Speech recognition error:", error)
        speak("Speech recognition service is unavailable.")

    except Exception as error:
        print("ERROR:", type(error).__name__, error)
        speak("Something went wrong. Please check the terminal.")

print("MJ has shut down.")
