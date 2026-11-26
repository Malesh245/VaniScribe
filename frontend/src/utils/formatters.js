export function formatDuration(seconds) {
  const safe = Math.max(0, Math.round(Number(seconds) || 0));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  if (mins >= 60) {
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    return `${hrs}:${String(remMins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function formatTimestamp(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatSegmentTime(seconds) {
  const safe = Math.max(0, Number(seconds) || 0);
  const mins = Math.floor(safe / 60);
  const secs = Math.floor(safe % 60);
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function getLanguageBadge(code) {
  switch ((code || "").toLowerCase()) {
    case "hi-en":
    case "multilingual":
      return { label: "हिन्दी + EN", tone: "indigo" };
    case "hinglish_latin":
      return { label: "Hinglish", tone: "violet" };
    case "hi":
      return { label: "हिन्दी (Hindi)", tone: "amber" };
    case "en":
      return { label: "English", tone: "emerald" };
    case "auto":
      return { label: "Auto", tone: "slate" };
    default:
      return { label: code ? code.toUpperCase() : "Multi", tone: "slate" };
  }
}

export function getSourceLabel(sourceType) {
  switch (sourceType) {
    case "live_ws":
      return "Whisper Live WS";
    case "live_http":
      return "Whisper HTTP Stream";
    case "file_upload":
      return "Audio File";
    case "browser_live":
      return "Browser Speech";
    case "manual":
      return "Manual Note";
    default:
      return sourceType || "Live";
  }
}

export function countWords(text) {
  return String(text || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean).length;
}
