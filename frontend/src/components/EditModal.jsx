import { useEffect, useState } from "react";
import { Loader2, Pin, Plus, Save, Volume2, VolumeX, X } from "lucide-react";
import { countWords, formatSegmentTime } from "../utils/formatters";

export function EditModal({ open, mode, item, tts, onClose, onSubmit }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [detectedLanguage, setDetectedLanguage] = useState("hi-en");
  const [tags, setTags] = useState([]);
  const [tagDraft, setTagDraft] = useState("");
  const [notes, setNotes] = useState("");
  const [isPinned, setIsPinned] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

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
  }, [open, mode, item]);

  if (!open) return null;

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
    if (!text.trim()) {
      setError("Transcription text cannot be empty");
      return;
    }

    setSaving(true);
    setError("");
    try {
      await onSubmit({
        title: title.trim() || null,
        text: text.trim(),
        detected_language: detectedLanguage,
        tags,
        notes: notes.trim(),
        is_pinned: isPinned,
      });
      onClose();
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
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close modal">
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
              />
            </label>

            <label className="form-field">
              <span>Language</span>
              <select
                value={detectedLanguage}
                onChange={(e) => setDetectedLanguage(e.target.value)}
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
            <textarea
              rows={6}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Hindi or English transcript text"
              required
            />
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

          {error && <div className="error-banner">{error}</div>}

          <div className="modal-footer">
            <button type="button" className="btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn-primary" disabled={saving}>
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
