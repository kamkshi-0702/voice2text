# 🎙️ Voice-to-Text Whisper

A full-stack local speech-to-text web application built using OpenAI Whisper (local model, not API), a Flask backend, and a vanilla JavaScript frontend for microphone-based audio recording.

The application records spoken English audio (up to 60 seconds), processes it on the backend using Whisper, stores the audio file, and returns the transcribed text to the user interface.

## ✨ Features

- 🎧 Browser-based microphone recording
- ⏱️ Maximum recording duration: 60 seconds
- 🌍 English-only transcription enforced
- 🧠 Uses local Whisper model (no paid APIs)
- 💾 Stores recorded audio files on the server
- 🔁 REST-based frontend ↔ backend communication

## 🛠️ Tech Stack

### Backend

- Python 3
- Flask
- Flask-CORS
- OpenAI Whisper
- PyTorch
- FFmpeg (for audio validation)

### Frontend

- HTML5
- CSS3
- Vanilla JavaScript
- MediaRecorder API

## 📁 Project Structure

```
voice-to-text-whisper/
│
├── backend/
│   ├── app.py                # Flask API server
│   ├── whisper_service.py    # Whisper model logic
│   ├── requirements.txt      # Python dependencies
│   └── uploads/              # Stored audio files
│
├── frontend/
│   ├── index.html             # UI layout
│   ├── style.css              # Styling
│   └── script.js              # Recording & API calls
```

## ⚙️ Prerequisites (Windows)

- Python 3.10+ (recommended: Python 3.11+)
- FFmpeg installed and available in system PATH

### Verify FFmpeg Installation

```powershell
ffprobe -version
ffmpeg -version
```

### FFmpeg Path Note

If FFmpeg is installed but not in PATH, set the environment variables:

- `FFMPEG_PATH`
- `FFPROBE_PATH`

Example FFmpeg binary path:

`C:\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe`

## 🚀 Running the Project

### ▶ Backend

```powershell
cd backend
python app.py
```

Backend will start at:

`http://127.0.0.1:5000`

⏳ Note: On first run, Whisper will download and load the model, which may take several minutes.

### ▶ Frontend

Use a local server (recommended):

```powershell
cd frontend
python -m http.server 8000
```

Then open:

`http://127.0.0.1:8000`

## 🔄 Application Workflow

1. User clicks the microphone button
2. Browser records audio (max 60 seconds)
3. Audio is sent to Flask backend
4. Backend:
   - Saves the audio file
   - Validates duration using FFmpeg
   - Transcribes audio using Whisper (English only)
5. Transcribed text is returned to frontend
6. Text is displayed in the UI

## 📌 Important Notes

- Recording duration is enforced both client-side and server-side
- Whisper transcription is explicitly restricted to English
- Recorded audio files are stored in:
  - `backend/uploads/`
- Audio files are accessible via:
  - `/uploads/<filename>`

## 🎯 Use Cases

- Speech-to-text demos
- Machine learning projects
- Internship / academic submissions
- Voice-enabled applications
- Offline transcription systems

## 📄 License

This project is intended for educational and demonstration purposes.
