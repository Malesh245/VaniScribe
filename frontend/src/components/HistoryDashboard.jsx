import { useState } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  Download,
  Edit3,
  Loader2,
  Pin,
  Plus,
  Search,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import { api } from "../api/client";
import {
  formatDuration,
  formatTimestamp,
  getLanguageBadge,
  getSourceLabel,
} from "../utils/formatters";

export function HistoryDashboard({
  items,
  stats,
  loading,
  error,
  filters,
  onFilterChange,
  onNewManual,
  onEdit,
  onTogglePin,
  onDelete,
  onBulkDelete,
  tts,
}) {
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [copiedId, setCopiedId] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);

  const toggleSelect = (id) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleCopy = async (item) => {
    await navigator.clipboard.writeText(item.text);
    setCopiedId(item.id);
    setTimeout(() => setCopiedId(null), 1600);
  };

  const handleBulkRemove = async () => {
    if (selectedIds.length === 0) return;
    await onBulkDelete(selectedIds);
    setSelectedIds([]);
  };

  const uniqueLanguages = Object.keys(stats?.languages || {}).length;

  return (
    <section className="panel history-panel" aria-label="Transcription history">
      <div className="panel-header">
        <div>
          <h2>Saved Transcripts</h2>
          <p className="panel-subtitle">
            Search, edit, export, and play back PostgreSQL records
          </p>
        </div>
        <button type="button" className="btn-primary-sm" onClick={onNewManual}>
          <Plus size={16} strokeWidth={1.5} />
          New note
        </button>
      </div>

      <div className="stats-grid">
        <div className="stat-card">
          <span className="stat-label">Saved records</span>
          <strong className="stat-value">{stats?.total_count ?? 0}</strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Total words</span>
          <strong className="stat-value">{stats?.total_words ?? 0}</strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Audio duration</span>
          <strong className="stat-value">
            {formatDuration(stats?.total_duration_seconds ?? 0)}
          </strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Languages</span>
          <strong className="stat-value">{uniqueLanguages}</strong>
        </div>
      </div>

      <div className="toolbar">
        <div className="search-box">
          <Search size={16} strokeWidth={1.5} />
          <input
            type="search"
            value={filters.q}
            onChange={(e) => onFilterChange({ q: e.target.value })}
            placeholder="Search"
            data-gramm="false"
            data-gramm_editor="false"
            data-enable-grammarly="false"
          />
        </div>

        <select
          value={filters.language}
          onChange={(e) => onFilterChange({ language: e.target.value })}
          aria-label="Filter by language"
        >
          <option value="all">All languages</option>
          <option value="hi-en">हिन्दी + English</option>
          <option value="hi">Hindi (हिन्दी)</option>
          <option value="en">English</option>
          <option value="hinglish_latin">Hinglish (Roman)</option>
        </select>

        <select
          value={filters.sort}
          onChange={(e) => onFilterChange({ sort: e.target.value })}
          aria-label="Sort transcriptions"
        >
          <option value="pinned">Pinned first</option>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="longest">Longest first</option>
        </select>
      </div>

      {error && (
        <div className="error-banner" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} />
          <span>{error}</span>
        </div>
      )}

      {selectedIds.length > 0 && (
        <div className="bulk-bar">
          <span className="mono">{selectedIds.length} selected</span>
          <div className="bulk-actions">
            <button type="button" className="btn-ghost-sm" onClick={() => setSelectedIds([])}>
              Clear
            </button>
            <button type="button" className="btn-danger-sm" onClick={handleBulkRemove}>
              <Trash2 size={16} strokeWidth={1.5} />
              Delete selected
            </button>
          </div>
        </div>
      )}

      {loading ? (
        <div className="empty-state">
          <Loader2 size={16} strokeWidth={1.5} className="spin" />
          <p>Loading transcripts</p>
        </div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          <p>No transcripts yet</p>
          <span>Record speech in the studio, upload audio, or create a note</span>
        </div>
      ) : (
        <div className="history-list">
          {items.map((item) => {
            const langBadge = getLanguageBadge(item.detected_language);
            const isSpeaking = tts.speakingId === item.id;
            const isSelected = selectedIds.includes(item.id);

            return (
              <article
                key={item.id}
                className={`history-card ${item.is_pinned ? "pinned" : ""} ${
                  isSelected ? "selected" : ""
                }`}
              >
                <div className="card-top">
                  <div className="card-title-group">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelect(item.id)}
                      aria-label={`Select ${item.title}`}
                    />
                    <button
                      type="button"
                      className={`pin-btn ${item.is_pinned ? "active" : ""}`}
                      onClick={() => onTogglePin(item)}
                      title={item.is_pinned ? "Unpin" : "Pin"}
                      aria-label={item.is_pinned ? "Unpin transcription" : "Pin transcription"}
                    >
                      <Pin size={16} strokeWidth={1.5} />
                    </button>
                    <h3 onClick={() => onEdit(item)}>{item.title}</h3>
                  </div>

                  <div className="card-badges">
                    <span className="lang-tag">
                      <span className={`lang-dot tone-${langBadge.tone}`} aria-hidden="true" />
                      {langBadge.label}
                    </span>
                    <span className="source-tag mono">{getSourceLabel(item.source_type)}</span>
                  </div>
                </div>

                <p className="card-text">{item.text}</p>

                {item.notes && <p className="card-notes">Note: {item.notes}</p>}

                {item.tags?.length > 0 && (
                  <div className="card-tags">
                    {item.tags.map((tag) => (
                      <button
                        key={tag}
                        type="button"
                        className="tag-chip-btn mono"
                        onClick={() => onFilterChange({ q: tag })}
                      >
                        #{tag}
                      </button>
                    ))}
                  </div>
                )}

                <div className="card-footer">
                  <span className="card-meta mono">
                    {formatTimestamp(item.created_at)} · {item.word_count} words ·{" "}
                    {formatDuration(item.duration_seconds)} · {item.provider} ({item.model_name})
                  </span>

                  <div className="card-actions">
                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() =>
                        tts.speak(item.text, {
                          id: item.id,
                          language: item.detected_language,
                        })
                      }
                      disabled={!tts.isSupported}
                      title="Speak transcript"
                    >
                      {isSpeaking ? (
                        <VolumeX size={16} strokeWidth={1.5} />
                      ) : (
                        <Volume2 size={16} strokeWidth={1.5} />
                      )}
                      {isSpeaking ? "Stop" : "Speak"}
                    </button>

                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() => handleCopy(item)}
                      title="Copy transcript"
                    >
                      {copiedId === item.id ? (
                        <Check size={16} strokeWidth={1.5} />
                      ) : (
                        <Copy size={16} strokeWidth={1.5} />
                      )}
                    </button>

                    <a
                      className="btn-ghost-sm"
                      href={api.exportUrl(item.id, "txt")}
                      download
                      title="Download TXT"
                    >
                      <Download size={16} strokeWidth={1.5} />
                      TXT
                    </a>
                    <a
                      className="btn-ghost-sm"
                      href={api.exportUrl(item.id, "srt")}
                      download
                      title="Download SRT"
                    >
                      SRT
                    </a>

                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() => onEdit(item)}
                      title="Edit transcript"
                    >
                      <Edit3 size={16} strokeWidth={1.5} />
                      Edit
                    </button>

                    {confirmDeleteId === item.id ? (
                      <div className="confirm-inline">
                        <button
                          type="button"
                          className="btn-danger-sm"
                          onClick={() => {
                            setConfirmDeleteId(null);
                            onDelete(item.id);
                          }}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="btn-ghost-sm"
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="btn-ghost-sm danger"
                        onClick={() => setConfirmDeleteId(item.id)}
                        title="Delete transcript"
                      >
                        <Trash2 size={16} strokeWidth={1.5} />
                      </button>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
