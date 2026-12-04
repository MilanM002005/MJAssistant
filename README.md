# MJ — Your Personal AI Companion


---

## 🤖 Meet MJ

**MJ (My Jarvis) is a personal AI desktop assistant designed to make human-computer interaction more natural, intelligent, and effortless.**

Inspired by the vision of JARVIS, MJ brings an AI-powered conversational experience directly to your Windows desktop.

Instead of interacting with your computer through endless menus and repetitive commands, you can communicate with MJ using your voice or text. She can understand requests, hold conversations, speak naturally, assist with productivity, play your local music, and help you interact with your computer.

MJ is designed to be more than a voice-command application. She is an evolving personal AI companion with a dedicated desktop interface, multilingual speech capabilities, and permission-based computer interaction.

**The vision is simple: Your computer should feel like an intelligent companion, not just a machine.**

---

## ✨ Key Features

### 🧠 AI-Powered Intelligence
- Natural AI conversations powered by Google's Gemini API.
- Context-aware conversational interactions.
- Answers questions and assists with everyday tasks.
- Designed to support an extensible assistant architecture.

### 🎙️ Natural Female Voice
Powered by Microsoft Edge Neural Text-to-Speech.

MJ supports three female neural voices:

| Language | Voice |
|---|---|
| English (India) | Neerja Neural |
| Malayalam | Sobhana Neural |
| Japanese | Nanami Neural |

Switch languages and let MJ communicate in your preferred language.

### 🌍 Multilingual Communication
- English
- Malayalam
- Japanese

MJ's speech output can switch between supported languages. Microphone recognition currently uses English (India) by default; multilingual speech recognition is a separate development goal.

### 🖥️ Desktop AI Interface
- Dedicated Windows desktop application.
- Modern, light-themed interface.
- Interactive assistant orb.
- Listening and stop controls.
- Language selection.
- Conversation history panel.
- Text-based command input.
- Designed for a clean, welcoming user experience.

### 🎵 Smart Music Assistant
- Play local music.
- Pause and resume playback.
- Skip to the next or previous track.
- Replay tracks.
- Supports a local music library, including Malayalam music.

Music transport controls are designed to work without additional confirmation or spoken status announcements.

### ⚡ Desktop Productivity
MJ includes supported productivity and computer-interaction commands, such as:
- Notes and reminders.
- Opening supported applications.
- Working with local files.
- Web research and information retrieval.
- Screenshot capture and AI-assisted screen analysis.

Computer actions that require approval use confirmation prompts before execution.

### 🔐 Permission-Based Computer Interaction
Your computer should remain under your control.

MJ follows an approval-first approach for supported computer actions.

- Requests confirmation before protected actions.
- Keeps music transport controls convenient.
- Avoids unrestricted administrative access.
- Designed with user control and safety in mind.

---

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.11 | Core application |
| Tkinter | Desktop interface |
| Google Gemini API | AI intelligence |
| Microsoft Edge TTS | Neural speech generation |
| SpeechRecognition | Voice input |
| PyAudio | Microphone access |
| VLC Media Player | Audio playback |
| python-dotenv | Environment configuration |
| PyInstaller | Windows executable packaging |

---

## 💻 Platform Support

- Windows 10
- Windows 11
- Python 3.11 (64-bit recommended)

### System Requirements
- 8 GB RAM minimum recommended.
- Microphone and speakers or headphones.
- Internet connection.
- VLC Media Player installed.
- Google Gemini API key.

---

## 🚀 Installation

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/MJ.git
```

Navigate into the project:

```bash
cd MJ
```

### 2. Create a virtual environment

```powershell
py -3.11 -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure your API key

Create a `.env` file in the same directory as `mj.py`.

Add:

```env
GEMINI_API_KEY=your_gemini_api_key_here

EDGE_TTS_VOICE=en-IN-NeerjaNeural
EDGE_TTS_MALAYALAM_VOICE=ml-IN-SobhanaNeural
EDGE_TTS_JAPANESE_VOICE=ja-JP-NanamiNeural

MJ_OUTPUT_LANGUAGE=english
```

Get your Gemini API key from:

https://aistudio.google.com/apikey

**Never upload your `.env` file or API key to GitHub.**

### 5. Launch MJ

```powershell
python mj.py
```

The desktop interface will open. Start listening using the microphone control or enter a command in the text box.

---

## 📦 Build MJ as a Windows EXE

MJ includes a Windows build script using PyInstaller.

1. Make sure Python 3.11 (64-bit) is installed.
2. Keep your `.env` file beside `mj.py`.
3. Run `BUILD_MJ_EXE.bat`.
4. Wait for the build process to complete.

Your application will be generated at:

```text
dist/
└── MJ/
    ├── MJ.exe
    └── .env
```

Launch `MJ.exe` to use MJ without opening a terminal manually.

Keep the complete `dist/MJ` directory together. VLC Media Player must remain installed separately.

---

## 🔒 Privacy and Security

MJ uses external services for some features.

- Gemini receives text prompts for AI responses.
- Google's speech recognition service processes microphone audio for transcription.
- Microsoft Edge TTS processes text to generate speech.
- Screen images are sent to Gemini when the screen-analysis feature is used after permission.
- Local music playback uses files stored on your computer.

An internet connection is required for these cloud-powered features.

Review the source code and the relevant service privacy policies before use.

---

## 🗺️ Development Roadmap

MJ is an evolving project. Planned improvements include:

- [ ] Multilingual microphone recognition for Malayalam and Japanese.
- [ ] More natural, context-aware voice conversations.
- [ ] Improved conversational memory with user control.
- [ ] Animated assistant orb and voice activity visualization.
- [ ] Advanced desktop application control.
- [ ] Better file and document management.
- [ ] Expanded productivity automation.
- [ ] Optional Windows startup integration.
- [ ] More voice and personality customization.
- [ ] Improved offline capabilities.

---

## 🤝 Contributing

MJ is an evolving personal AI project, and contributions, suggestions, and ideas are welcome.

You can contribute by:
- Reporting bugs.
- Suggesting new features.
- Improving the interface.
- Enhancing voice interaction.
- Improving performance and reliability.
- Contributing documentation.

Please never include API keys, private recordings, personal screenshots, or other sensitive information in issues or pull requests.

---

## 🎯 Project Vision

The long-term goal of MJ is to create a powerful personal AI desktop companion that can communicate naturally, understand context, assist with everyday work, and interact with the computer while keeping the user in control.

**Not just another voice assistant. A personal AI companion built to grow with you.**

---

<p align="center">
  <strong>MJ — Your Desktop. Your Assistant. Your Intelligence.</strong>
  <br>
  <em>Inspired by the future of JARVIS.</em>
</p>
