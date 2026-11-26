import { useEffect, useRef, useState } from "react";
import { Loader2, Mic, Pin, Plus, Save, Square, Volume2, VolumeX, X } from "lucide-react";
import {
  isBrowserSpeechSupported,
  useRealtimeTranscriber,
} from "../hooks/useRealtimeTranscriber";
import { countWords, formatDuration, formatSegmentTime } from "../utils/formatters";

const GRAMMARLY_OPT_OUT = {
  "data-gramm": "false",
  "data-gramm_editor": "false",
  "data-enable-grammarly": "false",
};

export function EditModal({ open, mode, item, capabilities, tts, onClose, onSubmit }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [detectedLanguage, setDetectedLanguage] = useState("hi-en");
  const [tags, setTags] = useState([]);
  const [tagDraft, setTagDraft] = useState("");
  const [notes, setNotes] = useState("");
  const [isPinned, setIsPinned] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const serverSttReady = Boolean(capabilities?.stt_available);
  const canRecord = serverSttReady || isBrowserSpeechSupported();
  const activeProvider =
    capabilities?.active_provider || (serverSttReady ? "faster-whisper" : "browser-speech");
  const activeModel =
    capabilities?.active_model || (serverSttReady ? "tiny" : "web-speech");
  const languageMode =
    detectedLanguage === "hi-en" ? "multilingual" : detectedLanguage;

  const transcriber = useRealtimeTranscriber({ capabilities });
  const isRecording = transcriber.status === "recording";
  const isBusy =
    transcriber.status === "connecting" || transcriber.status === "finalizing";
  const lastMergedCountRef = useRef(0);

  useEffect(() => {
    if (!open) return;
    if (mode === "edit" && item) {
      setTitle(item.title || "");
      setText(item.text || "");
      setDetectedLanguage(item.detected_language || "hi-en");
      setTags(item.tags || []);
      setNotes(item.notes || "");
      setIsPinned(Boolean(item.is_pinned));
    } else {
      setTitle("");
      setText("");
      setDetectedLanguage("hi-en");
      setTags(["manual"]);
      setNotes("");
      setIsPinned(false);
    }
    setTagDraft("");
    setError("");
    lastMergedCountRef.current = 0;
    transcriber.resetTranscript();
  }, [open, mode, item]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return;
    const segments = transcriber.segments;
    if (segments.length <= lastMergedCountRef.current) return;
    const newSegments = segments.slice(lastMergedCountRef.current);
    lastMergedCountRef.current = segments.length;
    const appended = newSegments
      .map((seg) => seg.text?.trim())
      .filter(Boolean)
      .join(" ");
    if (!appended) return;

    setText((prev) => {
      if (!prev.trim()) return appended;
      return /\s$/.test(prev) ? `${prev}${appended}` : `${prev} ${appended}`;
    });
  }, [open, transcriber.segments]);

  if (!open) return null;

  const handleClose = async () => {
    if (transcriber.status !== "idle") {
      await transcriber.stop();
    }
    transcriber.resetTranscript();
    lastMergedCountRef.current = 0;
    onClose();
  };

  const handleToggleVoice = async () => {
    setError("");
    transcriber.setErrorMessage("");
    if (isRecording) {
      await transcriber.stop();
    } else {
      await transcriber.start({
        languageMode,
        model: activeModel,
      });
    }
  };

  const handleAddTag = () => {
    const clean = tagDraft.trim().toLowerCase();
    if (!clean) return;
    if (!tags.includes(clean)) {
      setTags((prev) => [...prev, clean]);
    }
    setTagDraft("");
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isRecording || isBusy) {
      setError("Stop voice recording before saving");
      return;
    }
    if (!text.trim()) {
      setError("Transcription text cannot be empty");
      return;
    }

    setSaving(true);
    setError("");
    try {
      const payload = {
        title: title.trim() || null,
        text: text.trim(),
        detected_language:
          detectedLanguage === "auto"
            ? transcriber.detectedLanguage || "auto"
            : detectedLanguage,
        tags,
        notes: notes.trim(),
        is_pinned: isPinned,
      };
      if (mode === "create" && transcriber.segments.length > 0) {
        payload.source_type =
          transcriber.transport === "browser_speech"
            ? "browser_live"
            : transcriber.transport === "http_chunk"
            ? "live_http"
            : "live_ws";
        payload.provider =
          transcriber.activeProviderInfo?.provider || activeProvider;
        payload.model_name =
          transcriber.activeProviderInfo?.model || activeModel;
        payload.language_mode = languageMode;
        payload.duration_seconds = transcriber.elapsedSeconds || 0;
        payload.segments = transcriber.segments;
      }
      await onSubmit(payload);
      await handleClose();
    } catch (err) {
      setError(err.message || "Failed to save changes");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="modal-title">
      <div className="modal-card">
        <div className="modal-header">
          <h3 id="modal-title">
            {mode === "create" ? "New transcript note" : "Edit transcript"}
          </h3>
          <button
            type="button"
            className="icon-btn"
            onClick={handleClose}
            aria-label="Close modal"
          >
            <X size={16} strokeWidth={1.5} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-form">
          <div className="form-row-2">
            <label className="form-field">
              <span>Title</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Optional title"
                {...GRAMMARLY_OPT_OUT}
              />
            </label>

            <label className="form-field">
              <span>Language</span>
              <select
                value={detectedLanguage}
                onChange={(e) => {
                  const nextLang = e.target.value;
                  setDetectedLanguage(nextLang);
                  if (isRecording) {
                    transcriber.updateLanguageMidStream(
                      nextLang === "hi-en" ? "multilingual" : nextLang,
                      activeModel
                    );
                  }
                }}
              >
                <option value="hi-en">हिन्दी + English (Mixed)</option>
                <option value="hi">हिन्दी (Hindi)</option>
                <option value="en">English</option>
                <option value="hinglish_latin">Hinglish (Roman)</option>
                <option value="auto">Auto / Other</option>
              </select>
            </label>
          </div>

          <div className="form-field">
            <div className="label-with-action">
              <span>Transcript ({countWords(text)} words)</span>
              <div className="modal-voice-controls">
                {(isRecording || transcriber.elapsedSeconds > 0) && (
                  <span className="modal-rec-timer mono">
                    <span className={`rec-dot ${isRecording ? "active" : ""}`} />
                    {formatDuration(transcriber.elapsedSeconds)}
                  </span>
                )}
                <button
                  type="button"
                  className={isRecording ? "btn-danger-sm" : "btn-voice-sm"}
                  disabled={!canRecord || isBusy}
                  onClick={handleToggleVoice}
                  title={
                    !canRecord
                      ? "Voice recording is not supported in this browser"
                      : isRecording
                      ? "Stop voice recording"
                      : "Start voice recording and append to transcript"
                  }
                >
                  {isBusy ? (
                    <Loader2 size={16} strokeWidth={1.5} className="spin" />
                  ) : isRecording ? (
                    <Square size={14} strokeWidth={1.5} />
                  ) : (
                    <Mic size={16} strokeWidth={1.5} />
                  )}
                  {isBusy
                    ? "Connecting"
                    : isRecording
                    ? "Stop recording"
                    : "Start recording"}
                </button>
                <button
                  type="button"
                  className="btn-ghost-sm"
                  disabled={!text.trim() || !tts?.isSupported}
                  onClick={() =>
                    tts.speak(text, {
                      id: `modal-${item?.id || "new"}`,
                      language: detectedLanguage,
                    })
                  }
                >
                  {tts?.speakingId === `modal-${item?.id || "new"}` ? (
                    <VolumeX size={16} strokeWidth={1.5} />
                  ) : (
                    <Volume2 size={16} strokeWidth={1.5} />
                  )}
                  {tts?.speakingId === `modal-${item?.id || "new"}` ? "Stop" : "Speak"}
                </button>
              </div>
            </div>
            <textarea
              rows={6}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Hindi or English transcript text"
              required
              {...GRAMMARLY_OPT_OUT}
            />
            {isRecording && (
              <div className="modal-interim-box" aria-live="polite">
                <span className="rec-dot active" />
                {transcriber.interimText ? (
                  <span className="interim-seg">{transcriber.interimText}</span>
                ) : (
                  <span className="muted-xs">Listening for speech...</span>
                )}
              </div>
            )}
          </div>

          <div className="form-field">
            <span>Tags</span>
            <div className="tag-editor">
              {tags.length > 0 && (
                <div className="tag-chips">
                  {tags.map((tag) => (
                    <span key={tag} className="tag-chip mono">
                      #{tag}
                      <button
                        type="button"
                        onClick={() => setTags((prev) => prev.filter((t) => t !== tag))}
                        aria-label={`Remove ${tag}`}
                      >
                        <X size={14} strokeWidth={1.5} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
              <div className="tag-add-row">
                <input
                  type="text"
                  value={tagDraft}
                  onChange={(e) => setTagDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleAddTag();
                    }
                  }}
                  placeholder="Add tag"
                  {...GRAMMARLY_OPT_OUT}
                />
                <button type="button" className="btn-secondary-sm" onClick={handleAddTag}>
                  <Plus size={16} strokeWidth={1.5} />
                  Add
                </button>
              </div>
            </div>
          </div>

          <label className="form-field">
            <span>Notes</span>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Meeting notes or context"
              {...GRAMMARLY_OPT_OUT}
            />
          </label>

          {mode === "edit" && item?.segments?.length > 0 && (
            <div className="segments-preview">
              <span className="muted-xs mono">Segments ({item.segments.length})</span>
              <div className="segments-list">
                {item.segments.map((seg, idx) => (
                  <div key={seg.id || idx} className="segment-row">
                    <span className="mono segment-time">
                      {formatSegmentTime(seg.start)}–{formatSegmentTime(seg.end)}
                    </span>
                    <span>{seg.text}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={isPinned}
              onChange={(e) => setIsPinned(e.target.checked)}
            />
            <Pin size={16} strokeWidth={1.5} />
            <span>Pin to top</span>
          </label>

          {(error || transcriber.errorMessage) && (
            <div className="error-banner">{error || transcriber.errorMessage}</div>
          )}

          <div className="modal-footer">
            <button type="button" className="btn-ghost" onClick={handleClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary"
              disabled={saving || isRecording || isBusy}
              title={isRecording ? "Stop recording before saving" : undefined}
            >
              {saving ? (
                <Loader2 size={16} strokeWidth={1.5} className="spin" />
              ) : (
                <Save size={16} strokeWidth={1.5} />
              )}
              {mode === "create" ? "Create note" : "Save changes"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
