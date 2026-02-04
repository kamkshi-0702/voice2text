const BACKEND_URL = "http://127.0.0.1:5000";
const MAX_SECONDS = 60;

const micBtn = document.getElementById("micBtn");
const micLabel = document.getElementById("micLabel");
const statusEl = document.getElementById("status");
const timerEl = document.getElementById("timer");
const outputEl = document.getElementById("output");
const audioLink = document.getElementById("audioLink");
const audioPlayer = document.getElementById("audioPlayer");
const backendUrlEl = document.getElementById("backendUrl");
const micSelect = document.getElementById("micSelect");
const refreshMicsBtn = document.getElementById("refreshMics");
const waveformCanvas = document.getElementById("waveform");

backendUrlEl.textContent = BACKEND_URL;

// Load available microphones
async function loadMicrophones() {
  try {
    // Request permission first (needed to get device labels)
    await navigator.mediaDevices.getUserMedia({ audio: true }).then(s => s.getTracks().forEach(t => t.stop()));
    
    const devices = await navigator.mediaDevices.enumerateDevices();
    const audioInputs = devices.filter(d => d.kind === "audioinput");
    
    micSelect.innerHTML = "";
    
    if (audioInputs.length === 0) {
      micSelect.innerHTML = '<option value="">No microphones found</option>';
      return;
    }
    
    audioInputs.forEach((device, i) => {
      const option = document.createElement("option");
      option.value = device.deviceId;
      option.textContent = device.label || `Microphone ${i + 1}`;
      micSelect.appendChild(option);
    });
    
    console.log("Found microphones:", audioInputs.map(d => d.label));
  } catch (err) {
    console.error("Failed to load microphones:", err);
    micSelect.innerHTML = '<option value="">Grant microphone permission first</option>';
  }
}

refreshMicsBtn.addEventListener("click", loadMicrophones);
loadMicrophones();

let mediaRecorder = null;
let recordedChunks = [];
let startedAt = 0;
let timerInterval = null;
let stopTimeout = null;
let currentStream = null;

// Waveform visualization (during recording)
let waveformCtx = null;
let waveformAudioCtx = null;
let waveformAnalyser = null;
let waveformData = null;
let waveformAnimId = null;
let waveformResizeHandler = null;
let waveformCssWidth = 0;
let waveformCssHeight = 0;

function resizeWaveformCanvas() {
  if (!waveformCanvas || !waveformCtx) return;
  const rect = waveformCanvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  waveformCssWidth = Math.max(1, rect.width);
  waveformCssHeight = Math.max(1, rect.height);
  waveformCanvas.width = Math.floor(waveformCssWidth * dpr);
  waveformCanvas.height = Math.floor(waveformCssHeight * dpr);
  waveformCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function startWaveform(stream) {
  if (!waveformCanvas) return;
  try {
    waveformCanvas.classList.remove("hidden");

    const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
    waveformAudioCtx = new AudioContextCtor();
    waveformAnalyser = waveformAudioCtx.createAnalyser();
    waveformAnalyser.fftSize = 2048;
    waveformAnalyser.smoothingTimeConstant = 0.8;

    const source = waveformAudioCtx.createMediaStreamSource(stream);
    source.connect(waveformAnalyser);

    waveformData = new Uint8Array(waveformAnalyser.fftSize);
    waveformCtx = waveformCanvas.getContext("2d", { alpha: false });
    resizeWaveformCanvas();

    // Ensure audio context is running (user gesture already triggered).
    waveformAudioCtx.resume?.().catch(() => {});

    waveformResizeHandler = () => resizeWaveformCanvas();
    window.addEventListener("resize", waveformResizeHandler);

    const draw = () => {
      if (!waveformCtx || !waveformAnalyser || !waveformData) return;

      waveformAnalyser.getByteTimeDomainData(waveformData);

      const w = waveformCssWidth || waveformCanvas.clientWidth || 1;
      const h = waveformCssHeight || waveformCanvas.clientHeight || 1;

      waveformCtx.fillStyle = "#0a1020";
      waveformCtx.fillRect(0, 0, w, h);

      // Midline
      waveformCtx.strokeStyle = "rgba(255,255,255,0.10)";
      waveformCtx.lineWidth = 1;
      waveformCtx.beginPath();
      waveformCtx.moveTo(0, h / 2);
      waveformCtx.lineTo(w, h / 2);
      waveformCtx.stroke();

      // Waveform
      waveformCtx.strokeStyle = "rgba(124,92,255,0.95)";
      waveformCtx.lineWidth = 2;
      waveformCtx.beginPath();

      const slice = w / waveformData.length;
      let x = 0;
      for (let i = 0; i < waveformData.length; i++) {
        const v = waveformData[i] / 128.0; // 0..2
        const y = (v * h) / 2;
        if (i === 0) waveformCtx.moveTo(x, y);
        else waveformCtx.lineTo(x, y);
        x += slice;
      }

      waveformCtx.stroke();
      waveformAnimId = requestAnimationFrame(draw);
    };

    waveformAnimId = requestAnimationFrame(draw);
  } catch (e) {
    // Never block recording if visualization fails.
    console.warn("Waveform init failed:", e);
  }
}

function stopWaveform() {
  if (waveformAnimId) {
    cancelAnimationFrame(waveformAnimId);
    waveformAnimId = null;
  }
  if (waveformResizeHandler) {
    window.removeEventListener("resize", waveformResizeHandler);
    waveformResizeHandler = null;
  }
  if (waveformAudioCtx) {
    try {
      waveformAudioCtx.close?.();
    } catch {
      // ignore
    }
    waveformAudioCtx = null;
  }
  waveformAnalyser = null;
  waveformData = null;
  waveformCtx = null;
  if (waveformCanvas) {
    waveformCanvas.classList.add("hidden");
  }
}

function fmtTime(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const mm = String(Math.floor(s / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function setStatus(text) {
  statusEl.textContent = text;
}

function setTimer(elapsedSeconds) {
  timerEl.textContent = `${fmtTime(elapsedSeconds)} / ${fmtTime(MAX_SECONDS)}`;
}

function cleanup() {
  if (timerInterval) {
    clearInterval(timerInterval);
    timerInterval = null;
  }
  if (stopTimeout) {
    clearTimeout(stopTimeout);
    stopTimeout = null;
  }
  if (currentStream) {
    currentStream.getTracks().forEach(track => track.stop());
    currentStream = null;
  }
  mediaRecorder = null;
  stopWaveform();
}

async function startRecording() {
  // Reset UI
  outputEl.value = "";
  audioLink.classList.add("hidden");
  audioPlayer.classList.add("hidden");
  audioPlayer.src = "";
  
  recordedChunks = [];

  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("Your browser does not support microphone recording.");
  }

  // Get microphone stream with selected device
  const selectedDeviceId = micSelect.value;
  const audioConstraints = selectedDeviceId 
    ? { deviceId: { exact: selectedDeviceId } }
    : true;
  
  console.log("Requesting audio with constraints:", audioConstraints);
  
  currentStream = await navigator.mediaDevices.getUserMedia({ 
    audio: audioConstraints,
    video: false 
  });

  startWaveform(currentStream);

  // Log mic info
  const tracks = currentStream.getAudioTracks();
  if (tracks.length > 0) {
    console.log("Using microphone:", tracks[0].label);
    console.log("Track state:", tracks[0].readyState);
    console.log("Track enabled:", tracks[0].enabled);
  }

  // Find supported MIME type
  let mimeType = "";
  const types = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus", 
    "audio/mp4",
    ""  // Let browser choose
  ];
  
  for (const type of types) {
    if (type === "" || MediaRecorder.isTypeSupported(type)) {
      mimeType = type;
      break;
    }
  }
  console.log("Using MIME type:", mimeType || "(browser default)");

  // Create MediaRecorder
  const options = mimeType ? { mimeType } : {};
  mediaRecorder = new MediaRecorder(currentStream, options);
  
  mediaRecorder.ondataavailable = (event) => {
    console.log("Data available:", event.data.size, "bytes");
    if (event.data && event.data.size > 0) {
      recordedChunks.push(event.data);
    }
  };

  mediaRecorder.onerror = (event) => {
    console.error("MediaRecorder error:", event.error);
    setStatus("Recording error!");
    cleanup();
  };

  mediaRecorder.onstop = () => {
    console.log("MediaRecorder stopped, chunks:", recordedChunks.length);
  };

  // Start recording - collect data every 1 second
  mediaRecorder.start(1000);
  console.log("Recording started, state:", mediaRecorder.state);

  startedAt = Date.now();
  micBtn.classList.add("recording");
  micLabel.textContent = "Stop";
  setStatus("Recording… (speak now!)");
  setTimer(0);

  // Update timer
  timerInterval = setInterval(() => {
    const elapsed = (Date.now() - startedAt) / 1000;
    setTimer(elapsed);
    
    // Also check if tracks are still active
    const tracks = currentStream?.getAudioTracks();
    if (tracks && tracks.length > 0) {
      if (tracks[0].readyState !== "live") {
        console.warn("Audio track is no longer live:", tracks[0].readyState);
      }
    }
  }, 200);

  // Auto-stop at max duration
  stopTimeout = setTimeout(() => {
    if (mediaRecorder && mediaRecorder.state === "recording") {
      console.log("Auto-stopping at max duration");
      stopRecording();
    }
  }, MAX_SECONDS * 1000);
}

async function stopRecording() {
  if (!mediaRecorder || mediaRecorder.state !== "recording") {
    return;
  }

  clearInterval(timerInterval);
  clearTimeout(stopTimeout);
  timerInterval = null;
  stopTimeout = null;

  micBtn.disabled = true;
  setStatus("Processing…");

  // Stop and wait for final data
  const stopPromise = new Promise(resolve => {
    mediaRecorder.onstop = resolve;
  });
  
  mediaRecorder.stop();
  await stopPromise;

  // Stop all tracks
  if (currentStream) {
    currentStream.getTracks().forEach(track => track.stop());
    currentStream = null;
  }
  stopWaveform();

  const elapsedSeconds = (Date.now() - startedAt) / 1000;
  setTimer(Math.min(elapsedSeconds, MAX_SECONDS));

  micBtn.classList.remove("recording");
  micLabel.textContent = "Record";

  // Create blob from chunks
  const mimeType = mediaRecorder.mimeType || "audio/webm";
  const blob = new Blob(recordedChunks, { type: mimeType });
  console.log("Created blob:", blob.size, "bytes, type:", mimeType);
  
  mediaRecorder = null;

  if (blob.size < 500) {
    setStatus("Error");
    outputEl.value = "Recording failed - no audio captured. Please check:\n" +
      "1. Microphone permissions in browser\n" +
      "2. Correct microphone selected in Windows Sound settings\n" +
      "3. Microphone is not muted\n" +
      "4. Try a different browser (Chrome recommended)";
    micBtn.disabled = false;
    return;
  }

  // Show local playback
  const localUrl = URL.createObjectURL(blob);
  audioPlayer.src = localUrl;
  audioPlayer.classList.remove("hidden");

  // Upload and transcribe
  setStatus("Uploading…");
  
  try {
    const result = await uploadAndTranscribe(blob);
    
    setStatus("Done");
    if (!result.text) {
      outputEl.value = "No speech detected. The audio was recorded but Whisper couldn't find speech.\n" +
        "Try speaking louder and closer to the microphone.";
    } else {
      outputEl.value = result.text;
    }

    if (result.audio_url) {
      audioLink.href = result.audio_url;
      audioLink.classList.remove("hidden");
      // Use server URL for playback
      audioPlayer.src = result.audio_url;
    }
  } catch (err) {
    setStatus("Error");
    outputEl.value = "Upload/transcription failed: " + (err.message || err);
  } finally {
    micBtn.disabled = false;
  }
}

async function uploadAndTranscribe(blob) {
  const form = new FormData();
  form.append("audio", blob, "recording.webm");

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 180000);

  const res = await fetch(`${BACKEND_URL}/transcribe`, {
    method: "POST",
    body: form,
    signal: controller.signal,
  });
  clearTimeout(timeout);

  let payload = null;
  try {
    payload = await res.json();
  } catch {
    // ignore parse error
  }

  if (!res.ok) {
    throw new Error(payload?.error || `Request failed (${res.status})`);
  }

  return {
    text: payload?.text || "",
    audio_url: payload?.audio_url || "",
    duration_seconds: payload?.duration_seconds,
  };
}

// Click handler
micBtn.addEventListener("click", async () => {
  try {
    if (!mediaRecorder || mediaRecorder.state === "inactive") {
      await startRecording();
    } else if (mediaRecorder.state === "recording") {
      await stopRecording();
    }
  } catch (err) {
    console.error("Recording error:", err);
    setStatus("Error");
    outputEl.value = "Error: " + (err.message || err);
    cleanup();
    micBtn.classList.remove("recording");
    micLabel.textContent = "Record";
    micBtn.disabled = false;
  }
});

// Initial state
setTimer(0);
setStatus("Idle");
