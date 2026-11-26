import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { EditModal } from "./components/EditModal";
import { Header } from "./components/Header";
import { HistoryDashboard } from "./components/HistoryDashboard";
import { LiveStudio } from "./components/LiveStudio";
import { useTextToSpeech } from "./hooks/useTextToSpeech";

export default function App() {
  const [capabilities, setCapabilities] = useState(null);
  const [items, setItems] = useState([]);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [filters, setFilters] = useState({
    q: "",
    language: "all",
    sort: "pinned",
  });
  const [modalState, setModalState] = useState({
    open: false,
    mode: "edit",
    item: null,
  });

  const tts = useTextToSpeech({
    ttsBackendAvailable: Boolean(capabilities?.tts_backend_available),
  });

  const loadCapabilities = useCallback(async () => {
    try {
      const caps = await api.getCapabilities();
      setCapabilities(caps);
    } catch {
      setCapabilities({
        database_connected: false,
        database_dialect: "postgresql",
        stt_available: false,
        websocket_supported: false,
        tts_backend_available: false,
        notice: "Backend API unreachable — check deployment logs or local server",
      });
    }
  }, []);

  const loadTranscriptions = useCallback(async (activeFilters) => {
    setLoading(true);
    setHistoryError("");
    try {
      const res = await api.listTranscriptions(activeFilters);
      setItems(res.items || []);
      setStats(res.stats || null);
    } catch (err) {
      setHistoryError(err?.message || "Unable to load transcripts from PostgreSQL");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadCapabilities();
  }, [loadCapabilities]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadTranscriptions(filters);
    }, 180);
    return () => clearTimeout(timer);
  }, [filters, loadTranscriptions]);

  const handleFilterChange = (patch) => {
    setFilters((prev) => ({ ...prev, ...patch }));
  };

  const handleModalSubmit = async (payload) => {
    if (modalState.mode === "create") {
      await api.createTranscription({
        source_type: "manual",
        provider: "manual",
        model_name: "manual",
        ...payload,
      });
    } else if (modalState.item) {
      await api.updateTranscription(modalState.item.id, payload);
    }
    await loadTranscriptions(filters);
  };

  const handleTogglePin = async (item) => {
    await api.updateTranscription(item.id, { is_pinned: !item.is_pinned });
    await loadTranscriptions(filters);
  };

  const handleDelete = async (id) => {
    await api.deleteTranscription(id);
    await loadTranscriptions(filters);
  };

  const handleBulkDelete = async (ids) => {
    await api.bulkDeleteTranscriptions(ids);
    await loadTranscriptions(filters);
  };

  return (
    <div className="app-shell">
      <Header />

      <main className="workspace-grid">
        <LiveStudio
          capabilities={capabilities}
          tts={tts}
          onSaved={() => loadTranscriptions(filters)}
        />

        <HistoryDashboard
          items={items}
          stats={stats}
          loading={loading}
          error={historyError}
          filters={filters}
          onFilterChange={handleFilterChange}
          onNewManual={() => setModalState({ open: true, mode: "create", item: null })}
          onEdit={(item) => setModalState({ open: true, mode: "edit", item })}
          onTogglePin={handleTogglePin}
          onDelete={handleDelete}
          onBulkDelete={handleBulkDelete}
          tts={tts}
        />
      </main>

      <EditModal
        open={modalState.open}
        mode={modalState.mode}
        item={modalState.item}
        capabilities={capabilities}
        tts={tts}
        onClose={() => setModalState({ open: false, mode: "edit", item: null })}
        onSubmit={handleModalSubmit}
      />
    </div>
  );
}
