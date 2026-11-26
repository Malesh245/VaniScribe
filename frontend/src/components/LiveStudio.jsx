import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  FileAudio,
  Languages,
  Loader2,
  Mic,
  Save,
  Square,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import { api } from "../api/client";
import { isBrowserSpeechSupported, useRealtimeTranscriber } from "../hooks/useRealtimeTranscriber";
import {
  countWords,
  formatDuration,
  formatSegmentTime,
  getLanguageBadge,
} from "../utils/formatters";
import { WaveformVisualizer } from "./WaveformVisualizer";

const DEFAULT_MODES = [
  { id: "multilingual", label: "Multilingual (हिन्दी + EN)" },
  { id: "hinglish_latin", label: "Hinglish (Roman)" },
  { id: "hi", label: "Hindi (हिन्दी)" },
  { id: "en", label: "English" },
  { id: "auto", label: "Auto" },
];

export function LiveStudio({ capabilities, tts, onSaved }) {
  const modes = capabilities?.supported_language_modes || DEFAULT_MODES;
  const serverSttReady = Boolean(capabilities?.stt_available);
  const browserFallbackReady = isBrowserSpeechSupported();
  const canRecord = serverSttReady || browserFallbackReady;
  const activeProvider = capabilities?.active_provider || (serverSttReady ? "faster-whisper" : "browser-speech");
  const activeModel = capabilities?.active_model || (serverSttReady ? "tiny" : "web-speech");
  const wsReady = capabilities?.websocket_supported !== false;

  const [languageMode, setLanguageMode] = useState("multilingual");
  const [autoSaveOnStop, setAutoSaveOnStop] = useState(true);
  const [title, setTitle] = useState("");
  const [tagsInput, setTagsInput] = useState("hinglish, live");
  const [editedText, setEditedText] = useState("");
  const [isEditingDraft, setIsEditingDraft] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [bannerMsg, setBannerMsg] = useState("");

  const fileInputRef = useRef(null);
  const pendingAutoSaveRef = useRef(false);

  const transcriber = useRealtimeTranscriber({ capabilities });
  const isRecording = transcriber.status === "recording";
  const isBusy = transcriber.status === "connecting" || transcriber.status === "finalizing";

  useEffect(() => {
    if (!isEditingDraft) {
      setEditedText(transcriber.fullText);
    }
  }, [transcriber.fullText, isEditingDraft]);

  const activeText = isEditingDraft ? editedText : transcriber.fullText;

  const persistTranscript = async (textOverride, sourceOverride) => {
    const finalText = (textOverride ?? activeText).trim();
    if (!finalText) return;

    setSaving(true);
    setBannerMsg("");
    try {
      const parsedTags = tagsInput
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);

      const sourceType =
        sourceOverride ||
        (transcriber.transport === "browser_speech"
          ? "browser_live"
          : transcriber.transport === "http_chunk"
          ? "live_http"
          : "live_ws");

      const saved = await api.createTranscription({
        title: title.trim() || null,
        text: finalText,
        detected_language: transcriber.detectedLanguage || languageMode,
        language_mode: languageMode,
        provider: transcriber.activeProviderInfo?.provider || activeProvider,
        model_name: transcriber.activeProviderInfo?.model || activeModel,
        source_type: sourceType,
        duration_seconds: transcriber.elapsedSeconds || 0,
        tags: parsedTags,
        segments: transcriber.segments,
      });

      transcriber.resetTranscript();
      setEditedText("");
      setTitle("");
      setIsEditingDraft(false);
      setBannerMsg(`Saved "${saved.title}"`);
      onSaved?.(saved);
    } catch (err) {
      transcriber.setErrorMessage(err.message || "Failed to save transcription");
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    if (pendingAutoSaveRef.current && transcriber.status === "idle") {
      pendingAutoSaveRef.current = false;
      if (transcriber.fullText.trim()) {
        persistTranscript(transcriber.fullText);
      }
    }
  }, [transcriber.status, transcriber.fullText]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleToggleRecording = async () => {
    setBannerMsg("");
    if (isRecording) {
      pendingAutoSaveRef.current = autoSaveOnStop;
      await transcriber.stop();
    } else {
      setIsEditingDraft(false);
      await transcriber.start({
        languageMode,
        model: activeModel,
      });
    }
  };

  const handleLanguageChange = (nextMode) => {
    setLanguageMode(nextMode);
    if (isRecording) {
      transcriber.updateLanguageMidStream(nextMode);
    }
  };

  const handleFileUpload = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    setUploading(true);
    setBannerMsg("");
    transcriber.setErrorMessage("");
    try {
      const res = await api.transcribeFile({
        file,
        languageMode,
        title: title.trim() || file.name.replace(/\.[^/.]+$/, ""),
        tags: tagsInput,
        saveToDb: true,
        model: activeModel,
      });

      if (res.text) {
        setIsEditingDraft(true);
        setEditedText(res.text);
        if (res.segments) {
          const batchPrefix = Date.now();
          transcriber.setSegments(
            res.segments.map((seg, idx) => ({
              ...seg,
              id: `upload-${batchPrefix}-${idx}`,
            }))
          );
        }
        setBannerMsg(`Transcribed "${file.name}"`);
        if (res.saved_record) onSaved?.(res.saved_record);
      } else {
        setBannerMsg("No spoken words detected in file");
      }
    } catch (err) {
      transcriber.setErrorMessage(err.message || "Audio upload transcription failed");
    } finally {
      setUploading(false);
    }
  };

  const handleCopy = async () => {
    if (!activeText) return;
    await navigator.clipboard.writeText(activeText);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleClear = () => {
    transcriber.resetTranscript();
    setEditedText("");
    setTitle("");
    setIsEditingDraft(false);
    setBannerMsg("");
  };

  const langBadge = getLanguageBadge(transcriber.detectedLanguage || languageMode);

  return (
    <section className="panel studio-panel" aria-label="Transcription studio">
      <div className="panel-header">
        <div>
          <h2>Speech Studio</h2>
          <p className="panel-subtitle">
            {serverSttReady
              ? wsReady
                ? `Local Faster-Whisper (${activeModel}, CPU int8) with buffered WebSocket chunk inference`
                : `Whisper (${activeProvider} · ${activeModel}) via HTTP WAV chunk streaming`
              : "Serverless mode with browser speech recognition and PostgreSQL persistence"}
          </p>
        </div>
        <div className="studio-timer" aria-label="Recording duration">
          <span className={`rec-dot ${isRecording ? "active" : ""}`} />
          <span className="mono">{formatDuration(transcriber.elapsedSeconds)}</span>
        </div>
      </div>

      {capabilities?.notice && (
        <div className="notice-banner" role="status">
          <AlertCircle size={16} strokeWidth={1.5} />
          <div>{capabilities.notice}</div>
        </div>
      )}

      <div className="control-group">
        <div className="control-label">
          <Languages size={16} strokeWidth={1.5} />
          <span>Language mode</span>
        </div>
        <div className="mode-pills">
          {modes.map((mode) => (
            <button
              key={mode.id}
              type="button"
              className={`mode-pill ${languageMode === mode.id ? "active" : ""}`}
              onClick={() => handleLanguageChange(mode.id)}
              title={mode.description || mode.label}
            >
              {mode.label}
            </button>
          ))}
        </div>
      </div>

      <div className="studio-options-row">
        <div className="field-inline">
          <span>Model runtime</span>
          <input
            type="text"
            readOnly
            className="mono"
            value={
              serverSttReady
                ? `${activeProvider} · ${activeModel}${activeProvider === "faster-whisper" ? " · cpu/int8" : ""}`
                : "browser-speech · serverless fallback"
            }
            aria-label="Model runtime"
          />
        </div>

        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={autoSaveOnStop}
            onChange={(e) => setAutoSaveOnStop(e.target.checked)}
          />
          <span>Auto-save on stop</span>
        </label>
      </div>

      <div className="recorder-box">
        <WaveformVisualizer analyserRef={transcriber.analyserRef} isRecording={isRecording} />

        <div className="recorder-actions">
          <button
            type="button"
            className={`btn-record ${isRecording ? "recording" : ""}`}
            onClick={handleToggleRecording}
            disabled={isBusy || (capabilities !== null && !canRecord)}
          >
            {isBusy ? (
              <>
                <Loader2 size={16} strokeWidth={1.5} className="spin" />
                {transcriber.status === "connecting" ? "Connecting" : "Finalizing"}
              </>
            ) : isRecording ? (
              <>
                <Square size={16} strokeWidth={1.5} fill="currentColor" />
                Stop recording
              </>
            ) : (
              <>
                <Mic size={16} strokeWidth={1.5} />
                Start recording
              </>
            )}
          </button>

          <input
            ref={fileInputRef}
            type="file"
            accept="audio/*,.wav,.mp3,.webm,.m4a,.ogg"
            hidden
            onChange={handleFileUpload}
          />
          <button
            type="button"
            className="btn-secondary"
            onClick={() => fileInputRef.current?.click()}
            disabled={isRecording || uploading || (capabilities !== null && !serverSttReady)}
          >
            {uploading ? (
              <Loader2 size={16} strokeWidth={1.5} className="spin" />
            ) : (
              <FileAudio size={16} strokeWidth={1.5} />
            )}
            {uploading ? "Transcribing" : "Upload audio"}
          </button>
        </div>

        <div className="mic-meter-row">
          <span className="muted-xs">
            {isRecording
              ? transcriber.transport === "browser_speech"
                ? "Listening via Browser Web Speech API"
                : transcriber.transport === "http_chunk"
                ? "Streaming 16kHz WAV chunks over HTTPS"
                : "Streaming 16kHz PCM16 over WebSocket"
              : "Microphone ready for Hindi and English"}
          </span>
          <div className="rms-track" aria-hidden="true">
            <div
              className="rms-fill"
              style={{ width: `${Math.round(transcriber.rmsLevel * 100)}%` }}
            />
          </div>
        </div>
      </div>

      {transcriber.errorMessage && (
        <div className="error-banner" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} />
          <span>{transcriber.errorMessage}</span>
        </div>
      )}

      {bannerMsg && (
        <div className="success-banner" role="status">
          <Check size={16} strokeWidth={1.5} />
          <span>{bannerMsg}</span>
        </div>
      )}

      <div className="transcript-stage">
        <div className="stage-meta-bar">
          <div className="stage-badges">
            <span className="lang-tag">
              <span className={`lang-dot tone-${langBadge.tone}`} aria-hidden="true" />
              {langBadge.label}
            </span>
            <span className="muted-xs mono">{countWords(activeText)} words</span>
          </div>
          <div className="stage-mini-actions">
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={() => setIsEditingDraft((v) => !v)}
              disabled={!activeText && !isEditingDraft}
            >
              {isEditingDraft ? "Live view" : "Edit text"}
            </button>
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={() =>
                tts.speak(activeText, {
                  id: "studio-draft",
                  language: transcriber.detectedLanguage,
                })
              }
              disabled={!activeText || !tts.isSupported}
            >
              {tts.speakingId === "studio-draft" ? (
                <VolumeX size={16} strokeWidth={1.5} />
              ) : (
                <Volume2 size={16} strokeWidth={1.5} />
              )}
              {tts.speakingId === "studio-draft" ? "Stop" : "Speak"}
            </button>
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={handleCopy}
              disabled={!activeText}
            >
              {copied ? (
                <Check size={16} strokeWidth={1.5} />
              ) : (
                <Copy size={16} strokeWidth={1.5} />
              )}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
        </div>

        {isEditingDraft ? (
          <textarea
            className="draft-textarea"
            value={editedText}
            onChange={(e) => setEditedText(e.target.value)}
            placeholder="Transcript text"
            rows={7}
            data-gramm="false"
            data-gramm_editor="false"
            data-enable-grammarly="false"
          />
        ) : (
          <div className="live-transcript-box" aria-live="polite">
            {transcriber.segments.length === 0 && !transcriber.interimText ? (
              <div className="empty-live-hint">
                <p>
                  Example: &ldquo;नमस्ते team, आज का backend deployment ready है&rdquo;
                </p>
                <span>
                  Interim words appear while speaking and lock into timestamped segments on pause
                </span>
              </div>
            ) : (
              <div className="live-flow">
                {transcriber.segments.map((seg) => (
                  <span
                    key={seg.id}
                    className="committed-seg"
                    title={`${formatSegmentTime(seg.start)} - ${formatSegmentTime(seg.end)}`}
                  >
                    {seg.text}{" "}
                  </span>
                ))}
                {transcriber.interimText && (
                  <span className="interim-seg">{transcriber.interimText}</span>
                )}
              </div>
            )}
          </div>
        )}

        <div className="draft-inputs">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Optional title"
            data-gramm="false"
            data-gramm_editor="false"
            data-enable-grammarly="false"
          />
          <input
            type="text"
            value={tagsInput}
            onChange={(e) => setTagsInput(e.target.value)}
            placeholder="Tags, comma-separated"
            data-gramm="false"
            data-gramm_editor="false"
            data-enable-grammarly="false"
          />
        </div>

        <div className="stage-footer">
          <button
            type="button"
            className="btn-ghost"
            onClick={handleClear}
            disabled={!activeText && !transcriber.interimText && !title}
          >
            <Trash2 size={16} strokeWidth={1.5} />
            Clear
          </button>

          <button
            type="button"
            className="btn-primary"
            onClick={() => persistTranscript()}
            disabled={saving || !activeText.trim()}
          >
            {saving ? (
              <Loader2 size={16} strokeWidth={1.5} className="spin" />
            ) : (
              <Save size={16} strokeWidth={1.5} />
            )}
            {saving ? "Saving" : "Save transcript"}
          </button>
        </div>
      </div>
    </section>
  );
}
