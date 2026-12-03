
import pyttsx3
import speech_recognition as sr
from datetime import datetime

# MJ voice
engine = pyttsx3.init()
engine.setProperty("rate", 175)
engine.setProperty("volume", 1.0)

def speak(message):
    print("\nMJ:", message)
    engine.say(message)
    engine.runAndWait()

# Microphone setup
recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8

def listen():
    with sr.Microphone() as source:
        print("\nListening... Speak now!")
        recognizer.adjust_for_ambient_noise(source, duration=0.5)

        try:
            audio = recognizer.listen(
                source,
                timeout=8,
                phrase_time_limit=10
            )

            print("Understanding your voice...")

            text = recognizer.recognize_google(audio)
            print("You:", text)

            return text.lower()

        except sr.WaitTimeoutError:
            return ""

        except sr.UnknownValueError:
            speak("Sorry, I couldn't understand. Please repeat.")

        except sr.RequestError:
            speak("Speech recognition service is unavailable. Check your internet.")

        return ""

def respond(command):

    if "how are you" in command:
        return "I'm doing great! How are you?"

    elif "your name" in command:
        return "I'm MJ, your personal AI companion."

    elif "time" in command:
        return "The time is " + datetime.now().strftime("%I:%M %p")

    elif "date" in command:
        return "Today is " + datetime.now().strftime("%d %B %Y")

    elif "hello" in command or "hi" in command:
        return "Hey! Nice to hear your voice."

    elif "who made you" in command:
        return "You and I are building me together!"

    elif "exit" in command or "goodbye" in command:
        return "Goodbye! Talk to you soon."

    else:
        return "I heard you! My advanced AI brain is coming soon."

def main():
    speak("Hello! MJ is online. I can hear you now.")

    while True:
        command = listen()

        if not command:
            continue

        answer = respond(command)

        speak(answer)

        if "exit" in command or "goodbye" in command:
            break

if __name__ == "__main__":
    main()
