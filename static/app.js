// ---------- helpers ----------
const $ = (id) => document.getElementById(id);
const api = async (path, opts = {}) => {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.status === 204 ? null : res.json();
};
const escapeHtml = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDate = (iso) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

// ---------- real-time recording ----------
let ws, audioCtx, micStream, workletNode, recording = false;
let sentSeconds = 0, peakLevel = 0;

async function startRecording() {
  $("finalText").textContent = "";
  $("interimText").textContent = "";
  setStatus("Requesting microphone…");

  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
  } catch (e) {
    setStatus("Microphone permission denied.");
    return;
  }

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/transcribe`);
  ws.binaryType = "arraybuffer";

  ws.onopen = () => {
    const languages = $("language").value ? $("language").value.split(",") : [];
    ws.send(JSON.stringify({ type: "start", languages, title: $("title").value.trim() || "Recording " + new Date().toLocaleString() }));
  };

  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "ready") {
      await startAudio();
      setStatus("Listening… speak now.");
    } else if (msg.type === "interim") {
      $("interimText").textContent = " " + msg.text;
    } else if (msg.type === "final") {
      const prev = $("finalText").textContent;
      $("finalText").textContent = (prev ? prev + " " : "") + msg.text;
      $("interimText").textContent = "";
    } else if (msg.type === "saved") {
      setStatus(msg.item ? "Saved to history." : explainEmpty(msg.stats));
      $("title").value = "";
      loadHistory();
    } else if (msg.type === "error") {
      setStatus("⚠ " + msg.message);
    }
  };

  ws.onclose = () => { if (recording) stopRecording(false); };
  ws.onerror = () => setStatus("Connection error.");

  recording = true;
  $("recordBtn").textContent = "■ Stop";
  $("recordBtn").classList.replace("primary", "recording");
  setStatus("Connecting to transcription service…");
}

async function startAudio() {
  audioCtx = new AudioContext();
  await audioCtx.audioWorklet.addModule("/static/pcm-worklet.js");
  const source = audioCtx.createMediaStreamSource(micStream);
  workletNode = new AudioWorkletNode(audioCtx, "pcm-worklet");
  sentSeconds = 0;
  peakLevel = 0;
  workletNode.port.onmessage = (e) => {
    // Live mic level bar, so you can see the microphone is actually hearing you
    const samples = new Int16Array(e.data);
    let peak = 0;
    for (let i = 0; i < samples.length; i++) peak = Math.max(peak, Math.abs(samples[i]));
    const level = peak / 32768;
    peakLevel = Math.max(peakLevel, level);
    $("level").style.width = Math.min(100, level * 300) + "%";
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(e.data);
      sentSeconds += samples.length / 16000;
      setStatus(`Listening… speak now. (${sentSeconds.toFixed(1)} s of audio sent)`);
    }
  };
  source.connect(workletNode);
}

function stopRecording(notifyServer = true) {
  recording = false;
  workletNode?.disconnect();
  audioCtx?.close();
  micStream?.getTracks().forEach((t) => t.stop());
  workletNode = audioCtx = micStream = null;
  $("level").style.width = "0%";
  if (notifyServer && ws?.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: "stop" }));
    setStatus("Finishing up and saving…");
  }
  $("recordBtn").textContent = "● Start speaking";
  $("recordBtn").classList.replace("recording", "primary");
}

function setStatus(text) { $("status").textContent = text; }

// Tell the user *why* nothing was saved
function explainEmpty(stats = {}) {
  if (stats.error) return "⚠ Speech service error: " + stats.error;
  if (!stats.audio_seconds) return "⚠ No audio reached the server. Check that a microphone is connected and allowed.";
  if (peakLevel < 0.01) return `⚠ ${stats.audio_seconds} s of audio was sent but it was silent. Check your microphone in Windows Sound settings.`;
  return `⚠ ${stats.audio_seconds} s of audio reached the server, but the speech service returned no text (${stats.events} events). Check the PowerShell window for details.`;
}

$("recordBtn").addEventListener("click", () => (recording ? stopRecording() : startRecording()));

// ---------- history dashboard (CRUD) ----------
let editingId = null;

async function loadHistory() {
  const q = $("search").value.trim();
  const items = await api(`/api/transcriptions${q ? `?q=${encodeURIComponent(q)}` : ""}`);
  $("empty").hidden = items.length > 0;
  $("list").innerHTML = items.map((t) => `
    <li data-id="${t.id}">
      <div class="item-head">
        <span class="item-title">${escapeHtml(t.title)}</span>
        <span class="item-meta">${fmtDate(t.created_at)} · ${t.duration_seconds}s · ${escapeHtml(t.language)}</span>
      </div>
      <p class="item-text">${escapeHtml(t.text)}</p>
      <div class="item-actions">
        <button data-action="speak">🔊 Listen</button>
        <button data-action="copy">Copy</button>
        <button data-action="edit">Edit</button>
        <button data-action="delete">Delete</button>
      </div>
    </li>`).join("");
}

$("list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  const id = btn.closest("li").dataset.id;
  const item = await api(`/api/transcriptions/${id}`);
  switch (btn.dataset.action) {
    case "edit":
      openEditor(item);
      break;
    case "delete":
      if (confirm(`Delete "${item.title}"?`)) { await api(`/api/transcriptions/${id}`, { method: "DELETE" }); loadHistory(); }
      break;
    case "copy":
      await navigator.clipboard.writeText(item.text);
      btn.textContent = "Copied ✓";
      setTimeout(() => (btn.textContent = "Copy"), 1200);
      break;
    case "speak": {
      // Text-to-speech using the browser's built-in engine (no API key needed)
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(item.text);
      u.lang = /[ऀ-ॿ]/.test(item.text) ? "hi-IN" : "en-IN";
      speechSynthesis.speak(u);
      break;
    }
  }
});

function openEditor(item = null) {
  editingId = item?.id ?? null;
  $("editorTitle").textContent = item ? "Edit transcription" : "New transcription";
  $("editTitle").value = item?.title ?? "";
  $("editText").value = item?.text ?? "";
  $("editor").showModal();
}

$("editor").addEventListener("close", async () => {
  if ($("editor").returnValue !== "save") return;
  const body = JSON.stringify({ title: $("editTitle").value.trim(), text: $("editText").value.trim() });
  try {
    if (editingId) await api(`/api/transcriptions/${editingId}`, { method: "PUT", body });
    else await api("/api/transcriptions", { method: "POST", body });
    loadHistory();
  } catch (err) {
    alert("Could not save: " + err.message);
  }
});

$("newBtn").addEventListener("click", () => openEditor());
let searchTimer;
$("search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadHistory, 250); });

// ---------- init ----------
api("/api/health").then((h) => ($("provider").textContent = { gemini: "Gemini Live", "gemini-chunked": "Gemini (chunked)" }[h.provider] || "Demo mode (mock STT)"));
loadHistory();
