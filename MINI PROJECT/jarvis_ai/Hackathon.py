import speech_recognition as sr
import datetime
import webbrowser
import wikipedia
import os
import psutil
import asyncio
import threading
import edge_tts
import pygame
import time
from groq import Groq

# --------- 🔐 Setup Groq Client ----------
# Your key remains hardcoded here as requested.
GROQ_API_KEY = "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"
client = Groq(api_key=GROQ_API_KEY)

# --------- 📁 Session Memory ----------
def remember_context(text):
    with open("context_memory.txt", "a", encoding="utf-8") as file:
        file.write(text + "\n")


def load_context():
    if not os.path.exists("context_memory.txt"):
        return ""
    with open("context_memory.txt", "r", encoding="utf-8") as file:
        return file.read().strip()


# --------- 🛑 Frontend control hooks ----------
# app.py injects these at runtime.
_STOP_EVENT = None
_LOG_CALLBACK = None


def set_stop_event(stop_event):
    global _STOP_EVENT
    _STOP_EVENT = stop_event


def set_log_callback(cb):
    global _LOG_CALLBACK
    _LOG_CALLBACK = cb


def _log(role: str, text: str):
    if _LOG_CALLBACK is None:
        return
    try:
        _LOG_CALLBACK(role, text)
    except Exception:
        pass


def _should_stop() -> bool:
    return _STOP_EVENT is not None and _STOP_EVENT.is_set()


# --------- 🔊 Human-like Voice with Interruption ----------
BREAK_FLAG = False


def listen_for_break():
    global BREAK_FLAG
    r = sr.Recognizer()
    with sr.Microphone() as source:
        r.adjust_for_ambient_noise(source, duration=0.5)
        try:
            # Short timeout to allow quick interruption checks
            audio = r.listen(source, timeout=3, phrase_time_limit=3)
            command = r.recognize_google(audio).lower()
            if any(x in command for x in ["stop", "enough", "hush", "shut up"]):
                BREAK_FLAG = True
                pygame.mixer.music.stop()
        except Exception:
            pass


async def speak_async(text, voice="en-US-JennyNeural"):
    global BREAK_FLAG
    BREAK_FLAG = False
    filename = "voice.mp3"

    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(filename)

    if not pygame.mixer.get_init():
        pygame.mixer.init()

    pygame.mixer.music.load(filename)

    # Start the background thread for interruption
    threading.Thread(target=listen_for_break, daemon=True).start()

    pygame.mixer.music.play()

    while pygame.mixer.music.get_busy():
        if BREAK_FLAG:
            break
        if _should_stop():
            break
        await asyncio.sleep(0.1)

    # Unload music to release the file for the next 'save'
    try:
        pygame.mixer.music.unload()
    except Exception:
        pass

    # Small safety delay for Windows file system
    time.sleep(0.1)
    if os.path.exists(filename):
        try:
            os.remove(filename)
        except Exception:
            pass


def speak(text):
    print(f"\nMENTOR: {text}\n")
    _log("mentor", text)
    asyncio.run(speak_async(text))


# --------- 🎤 Listen ----------
def listen():
    recognizer = sr.Recognizer()
    recognizer.dynamic_energy_threshold = True
    full_command = ""

    with sr.Microphone() as source:
        print("🎤 Listening...")
        recognizer.adjust_for_ambient_noise(source, duration=1)

        while True:
            if _should_stop():
                return ""

            try:
                audio = recognizer.listen(source, timeout=5, phrase_time_limit=10)
                if _should_stop():
                    return ""

                command = recognizer.recognize_google(audio)
                print(f"You: {command}")
                full_command += " " + command.lower()
                _log("user", full_command.strip())

                # Check for stop phrases to finish a long command
                if any(sp in command.lower() for sp in ["that's it", "okay done", "that's all"]):
                    break
                else:
                    # If it's a short command, return immediately
                    return full_command.strip()

            except sr.WaitTimeoutError:
                break
            except sr.UnknownValueError:
                return ""
            except sr.RequestError:
                speak("Network error. Try again later.")
                return ""

    return full_command.strip()


# --------- 💬 Ask Groq (Llama 3.3) ----------
def ask_groq(prompt):
    try:
        chat = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "system",
                    "content": "You are a smart, funny and helpful AI mentor. Respond in 2 short sentences.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
            max_tokens=150,
        )
        return chat.choices[0].message.content.strip()
    except Exception as e:
        print(f"DEBUG Error: {e}")
        return "I'm having a bit of a brain freeze. Check the model or your API credits."


# --------- 👋 Greet ----------
def greet():
    hour = int(datetime.datetime.now().hour)
    if 5 <= hour < 12:
        speak("Good morning! Ready to hack?")
    elif 12 <= hour < 18:
        speak("Good afternoon! Hope you've had lunch, or your brain will crash.")
    else:
        speak("Good evening! Midnight coding is where the magic happens.")


# --------- 🔁 Main Loop (callable by frontend) ----------
def run_bot_loop():
    greet()
    while True:
        if _should_stop():
            return

        command = listen()
        if _should_stop():
            return

        if not command or len(command) < 2:
            continue

        # Basic Utilities
        if "time" in command:
            now = datetime.datetime.now().strftime("%I:%M %p")
            speak(f"The time is {now}")
            continue

        if "wikipedia" in command:
            speak("Checking the archives...")
            try:
                topic = command.replace("wikipedia", "").strip()
                summary = wikipedia.summary(topic, sentences=2)
                speak(summary)
            except Exception:
                speak("Wikipedia doesn't seem to have that. Maybe you're too advanced for it.")
            continue

        if "open youtube" in command:
            webbrowser.open("https://youtube.com")
            speak("Opening YouTube. Don't get distracted by cat videos.")
            continue

        if "open google" in command:
            webbrowser.open("https://google.com")
            speak("Opening Google.")
            continue

        if "battery" in command:
            battery = psutil.sensors_battery()
            speak(f"Your battery is at {battery.percent} percent.")
            continue

        if any(kw in command for kw in ["exit", "bye", "stop"]):
            speak("Goodbye! Go win that hackathon.")
            return

        # Save hackathon context
        if any(word in command for word in ["idea", "project", "app", "build", "develop", "hackathon"]):
            remember_context(command)

        # Build context-aware prompt
        context = load_context()
        prompt = (
            "Keep your response to exactly 2 sentences. "
            "You are an AI mentor for a hackathon student.\n"
            f"Context: {context}\n\n"
            f"Question: {command}"
        )

        response = ask_groq(prompt)
        _log("mentor", response)
        speak(response)


# Keep original CLI behavior working, too.

def main():
    run_bot_loop()


if __name__ == "__main__":
    main()

