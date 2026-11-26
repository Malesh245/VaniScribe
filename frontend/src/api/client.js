const RAW_API_BASE = (import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/+$/, "");

export function apiUrl(path) {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return RAW_API_BASE ? `${RAW_API_BASE}${normalized}` : normalized;
}

export function wsUrl(path) {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (RAW_API_BASE) {
    const parsed = new URL(RAW_API_BASE);
    const proto = parsed.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${parsed.host}${normalized}`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${normalized}`;
}

async function requestJson(path, options = {}) {
  const resp = await fetch(apiUrl(path), {
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(options.headers || {}),
    },
  });

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }

  return resp.json();
}

export const api = {
  getCapabilities() {
    return requestJson("/api/capabilities");
  },

  listTranscriptions(params = {}) {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "" && value !== "all") {
        search.set(key, String(value));
      }
    });
    const qs = search.toString();
    return requestJson(`/api/transcriptions${qs ? `?${qs}` : ""}`);
  },

  createTranscription(payload) {
    return requestJson("/api/transcriptions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateTranscription(id, payload) {
    return requestJson(`/api/transcriptions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteTranscription(id) {
    return requestJson(`/api/transcriptions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },

  bulkDeleteTranscriptions(ids) {
    return requestJson("/api/transcriptions/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ ids }),
    });
  },

  exportUrl(id, format = "txt") {
    return apiUrl(`/api/transcriptions/${encodeURIComponent(id)}/export?format=${encodeURIComponent(format)}`);
  },

  transcribeChunk({ blob, languageMode, isFinal, contextPrompt = "", model = "" }) {
    const form = new FormData();
    form.append("file", blob, "chunk.wav");
    form.append("language_mode", languageMode);
    form.append("is_final", isFinal ? "true" : "false");
    form.append("context_prompt", contextPrompt);
    if (model) form.append("model", model);

    return requestJson("/api/transcribe/chunk", {
      method: "POST",
      body: form,
    });
  },

  transcribeFile({ file, languageMode, title = "", tags = "", saveToDb = true, model = "" }) {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("language_mode", languageMode);
    form.append("title", title);
    form.append("tags", tags);
    form.append("save_to_db", saveToDb ? "true" : "false");
    if (model) form.append("model", model);

    return requestJson("/api/transcribe/file", {
      method: "POST",
      body: form,
    });
  },

  async synthesizeSpeech({ text, language }) {
    const resp = await fetch(apiUrl("/api/tts"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, language }),
    });
    if (!resp.ok) {
      throw new Error(`TTS unavailable (${resp.status})`);
    }
    return resp.blob();
  },
};
