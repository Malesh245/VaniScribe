import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";

const DEVANAGARI_REGEX = /[\u0900-\u097F]/;

export function useTextToSpeech({ ttsBackendAvailable = false } = {}) {
  const [speakingId, setSpeakingId] = useState(null);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);

  const stop = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setSpeakingId(null);
  }, []);

  useEffect(() => () => stop(), [stop]);

  const speak = useCallback(
    async (text, { id = "active", language = "multilingual" } = {}) => {
      const cleaned = String(text || "").trim();
      if (!cleaned) return;

      if (speakingId === id) {
        stop();
        return;
      }

      stop();
      setSpeakingId(id);

      // Prefer backend open-source TTS if configured on the server
      if (ttsBackendAvailable) {
        try {
          const blob = await api.synthesizeSpeech({ text: cleaned.slice(0, 1800), language });
          const url = URL.createObjectURL(blob);
          audioUrlRef.current = url;
          const audio = new Audio(url);
          audioRef.current = audio;
          audio.onended = () => stop();
          audio.onerror = () => stop();
          await audio.play();
          return;
        } catch {
          // Gracefully fall back to browser Web Speech Synthesis
        }
      }

      if (typeof window === "undefined" || !("speechSynthesis" in window)) {
        setSpeakingId(null);
        return;
      }

      const utterance = new SpeechSynthesisUtterance(cleaned);
      const hasHindi = DEVANAGARI_REGEX.test(cleaned);
      const voices = window.speechSynthesis.getVoices();

      let chosen = null;
      if (hasHindi || language === "hi") {
        chosen = voices.find((v) => v.lang.toLowerCase().startsWith("hi"));
        utterance.lang = "hi-IN";
      } else if (language === "hi-en" || language === "multilingual" || language === "hinglish_latin") {
        chosen =
          voices.find((v) => v.lang.toLowerCase() === "en-in") ||
          voices.find((v) => v.lang.toLowerCase().startsWith("en"));
        utterance.lang = chosen?.lang || "en-IN";
      } else {
        chosen = voices.find((v) => v.lang.toLowerCase().startsWith("en"));
        utterance.lang = chosen?.lang || "en-US";
      }

      if (chosen) utterance.voice = chosen;
      utterance.rate = 0.98;
      utterance.onend = () => setSpeakingId(null);
      utterance.onerror = () => setSpeakingId(null);

      window.speechSynthesis.speak(utterance);
    },
    [speakingId, stop, ttsBackendAvailable]
  );

  const isSupported =
    ttsBackendAvailable ||
    (typeof window !== "undefined" && "speechSynthesis" in window);

  return {
    speakingId,
    isSpeaking: speakingId !== null,
    isSupported,
    speak,
    stop,
  };
}
