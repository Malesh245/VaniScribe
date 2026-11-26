import { useCallback, useEffect, useRef, useState } from "react";
import { api, wsUrl } from "../api/client";
import {
  computeFloat32Rms,
  concatInt16Chunks,
  downsampleFloat32,
  encodeInt16ToWavBlob,
  float32ToInt16,
} from "../utils/wavEncoder";

const TARGET_SAMPLE_RATE = 16000;
const HTTP_VAD_THRESHOLD = 0.01;
const HTTP_PARTIAL_INTERVAL_MS = 1400;
const HTTP_SILENCE_COMMIT_MS = 900;
const HTTP_MAX_UTTERANCE_MS = 10000;

export function isBrowserSpeechSupported() {
  return (
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition)
  );
}

function formatMicError(err) {
  const name = err?.name || "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone permission was denied. Allow microphone access in your browser site settings and try again";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone detected. Connect an audio input device and try again";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "Microphone is busy or unavailable in another application";
  }
  if (name === "OverconstrainedError" || name === "ConstraintNotSatisfiedError") {
    return "Microphone does not support the requested audio constraints";
  }
  if (name === "SecurityError") {
    return "Microphone access requires HTTPS or localhost";
  }
  return err?.message || "Unable to access microphone";
}

export function useRealtimeTranscriber({ capabilities }) {
  const [status, setStatus] = useState("idle"); // idle | connecting | recording | finalizing | error
  const [transport, setTransport] = useState("ws"); // ws | http_chunk | browser_speech
  const [segments, setSegments] = useState([]);
  const [interimText, setInterimText] = useState("");
  const [detectedLanguage, setDetectedLanguage] = useState("multilingual");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [rmsLevel, setRmsLevel] = useState(0);
  const [errorMessage, setErrorMessage] = useState("");
  const [activeProviderInfo, setActiveProviderInfo] = useState({
    provider: capabilities?.active_provider || "faster-whisper",
    model: capabilities?.active_model || "tiny",
  });

  const analyserRef = useRef(null);
  const streamRef = useRef(null);
  const audioCtxRef = useRef(null);
  const processorRef = useRef(null);
  const wsRef = useRef(null);
  const speechRecRef = useRef(null);
  const timerRef = useRef(null);

  const statusRef = useRef("idle");
  const transportRef = useRef("ws");
  const intentionalCloseRef = useRef(false);
  const languageModeRef = useRef("multilingual");
  const modelRef = useRef("tiny");
  const committedContextRef = useRef("");
  const elapsedRef = useRef(0);
  const segmentSeqRef = useRef(0);

  // HTTP chunk accumulation refs (used on Vercel serverless with remote Whisper API)
  const httpChunksRef = useRef([]);
  const httpSpeechActiveRef = useRef(false);
  const httpSilenceMsRef = useRef(0);
  const httpSincePartialMsRef = useRef(0);
  const httpUtteranceMsRef = useRef(0);
  const httpPreRollRef = useRef([]);
  const httpInFlightRef = useRef(false);

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  const appendFinalSegment = useCallback(
    ({ text, detected_language, segment, provider, model_name }) => {
      const cleaned = String(text || "").trim();
      if (!cleaned) return;

      segmentSeqRef.current += 1;
      const fallbackId = `seg-${Date.now()}-${segmentSeqRef.current}`;

      setSegments((prev) => {
        const candidateId = segment?.id || fallbackId;
        const isDuplicateId = prev.some((item) => item.id === candidateId);
        const resolvedId = isDuplicateId ? `${candidateId}-${segmentSeqRef.current}` : candidateId;
        const nextSeg = segment
          ? { ...segment, id: resolvedId }
          : {
              id: resolvedId,
              start: Math.max(0, Number((elapsedRef.current - 1.5).toFixed(2))),
              end: Number(elapsedRef.current.toFixed(2)),
              text: cleaned,
              language: detected_language || languageModeRef.current,
            };
        return [...prev, nextSeg];
      });
      setInterimText("");
      if (detected_language) {
        setDetectedLanguage(detected_language);
      }
      if (provider || model_name) {
        setActiveProviderInfo((prev) => ({
          provider: provider || prev.provider,
          model: model_name || prev.model,
        }));
      }
      committedContextRef.current = `${committedContextRef.current} ${cleaned}`.trim().slice(-240);
    },
    []
  );

  const cleanupAudioPipeline = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (processorRef.current) {
      try {
        processorRef.current.disconnect();
      } catch {
        // ignore disconnect errors
      }
      processorRef.current.onaudioprocess = null;
      processorRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => {
        track.onended = null;
        track.stop();
      });
      streamRef.current = null;
    }
    analyserRef.current = null;
    setRmsLevel(0);
  }, []);

  const flushHttpChunkBuffer = useCallback(
    async (isFinal) => {
      if (httpChunksRef.current.length === 0) return;
      if (!isFinal && httpInFlightRef.current) return;

      const merged = concatInt16Chunks(httpChunksRef.current);
      if (isFinal) {
        httpChunksRef.current = [];
        httpSpeechActiveRef.current = false;
        httpSilenceMsRef.current = 0;
        httpSincePartialMsRef.current = 0;
        httpUtteranceMsRef.current = 0;
      }

      if (merged.length < TARGET_SAMPLE_RATE * 0.25) return;

      const wavBlob = encodeInt16ToWavBlob(merged, TARGET_SAMPLE_RATE);
      httpInFlightRef.current = true;
      try {
        const res = await api.transcribeChunk({
          blob: wavBlob,
          languageMode: languageModeRef.current,
          isFinal,
          contextPrompt: committedContextRef.current,
          model: modelRef.current,
        });

        if (res.skipped_silence || !res.text) {
          if (isFinal) setInterimText("");
          return;
        }

        if (isFinal) {
          appendFinalSegment(res);
        } else {
          setInterimText(res.text);
          if (res.detected_language) setDetectedLanguage(res.detected_language);
        }
      } catch (err) {
        setErrorMessage(err?.message || "HTTP chunk transcription failed");
      } finally {
        httpInFlightRef.current = false;
      }
    },
    [appendFinalSegment]
  );

  const handleHttpPcmFrame = useCallback(
    (int16Chunk, rms, frameDurationMs) => {
      if (rms >= HTTP_VAD_THRESHOLD) {
        if (!httpSpeechActiveRef.current) {
          httpSpeechActiveRef.current = true;
          if (httpPreRollRef.current.length > 0) {
            httpChunksRef.current.push(...httpPreRollRef.current);
            httpPreRollRef.current = [];
          }
        }
        httpSilenceMsRef.current = 0;
        httpChunksRef.current.push(int16Chunk);
        httpUtteranceMsRef.current += frameDurationMs;
        httpSincePartialMsRef.current += frameDurationMs;
      } else if (httpSpeechActiveRef.current) {
        httpChunksRef.current.push(int16Chunk);
        httpSilenceMsRef.current += frameDurationMs;
        httpUtteranceMsRef.current += frameDurationMs;
      } else {
        httpPreRollRef.current.push(int16Chunk);
        if (httpPreRollRef.current.length > 2) {
          httpPreRollRef.current.shift();
        }
        return;
      }

      if (
        httpSilenceMsRef.current >= HTTP_SILENCE_COMMIT_MS ||
        httpUtteranceMsRef.current >= HTTP_MAX_UTTERANCE_MS
      ) {
        flushHttpChunkBuffer(true);
      } else if (
        httpUtteranceMsRef.current >= 650 &&
        httpSincePartialMsRef.current >= HTTP_PARTIAL_INTERVAL_MS
      ) {
        httpSincePartialMsRef.current = 0;
        flushHttpChunkBuffer(false);
      }
    },
    [flushHttpChunkBuffer]
  );

  const startBrowserSpeech = useCallback(
    (languageMode) => {
      const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Recognition) {
        throw new Error(
          "Web Speech API is unsupported in this browser. Configure WHISPER_API_KEY on Vercel or use Chrome/Edge"
        );
      }

      const rec = new Recognition();
      rec.continuous = true;
      rec.interimResults = true;
      rec.maxAlternatives = 1;

      if (languageMode === "hi") {
        rec.lang = "hi-IN";
      } else if (languageMode === "en") {
        rec.lang = "en-US";
      } else {
        rec.lang = "en-IN";
      }

      rec.onresult = (event) => {
        let liveInterim = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const res = event.results[i];
          const transcript = res[0]?.transcript?.trim() || "";
          if (!transcript) continue;
          if (res.isFinal) {
            appendFinalSegment({
              text: transcript,
              detected_language:
                languageMode === "hi" ? "hi" : languageMode === "en" ? "en" : "hi-en",
              provider: "browser-speech",
              model_name: rec.lang,
            });
          } else {
            liveInterim = `${liveInterim} ${transcript}`.trim();
          }
        }
        setInterimText(liveInterim);
      };

      rec.onerror = (event) => {
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          setErrorMessage("Microphone permission denied for speech recognition");
        } else if (event.error !== "no-speech" && event.error !== "aborted") {
          setErrorMessage(`Browser speech error: ${event.error}`);
        }
      };

      rec.onend = () => {
        if (statusRef.current === "recording" && transportRef.current === "browser_speech") {
          try {
            rec.start();
          } catch {
            // ignore restart race
          }
        }
      };

      speechRecRef.current = rec;
      setActiveProviderInfo({ provider: "browser-speech", model: rec.lang });
      rec.start();
    },
    [appendFinalSegment]
  );

  const start = useCallback(
    async ({ languageMode = "multilingual", model = "tiny" } = {}) => {
      setErrorMessage("");
      intentionalCloseRef.current = false;
      languageModeRef.current = languageMode;
      modelRef.current = model;
      setDetectedLanguage(languageMode === "hinglish_latin" ? "hi-en" : languageMode);
      setStatus("connecting");
      statusRef.current = "connecting";

      const startTimer = () => {
        if (timerRef.current) clearInterval(timerRef.current);
        timerRef.current = setInterval(() => {
          elapsedRef.current += 0.25;
          setElapsedSeconds(Number(elapsedRef.current.toFixed(1)));
        }, 250);
      };

      // Mode 3: Browser Speech fallback when running serverless without external Whisper API
      if (capabilities && !capabilities.stt_available) {
        try {
          transportRef.current = "browser_speech";
          setTransport("browser_speech");
          startBrowserSpeech(languageMode);

          if (navigator.mediaDevices?.getUserMedia) {
            try {
              const micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
              streamRef.current = micStream;
              const Ctx = window.AudioContext || window.webkitAudioContext;
              if (Ctx) {
                const ctx = new Ctx();
                audioCtxRef.current = ctx;
                const src = ctx.createMediaStreamSource(micStream);
                const analyser = ctx.createAnalyser();
                analyser.fftSize = 256;
                src.connect(analyser);
                analyserRef.current = analyser;
              }
            } catch {
              // Waveform optional when Web Speech manages mic directly
            }
          }

          setStatus("recording");
          statusRef.current = "recording";
          startTimer();
        } catch (err) {
          cleanupAudioPipeline();
          setStatus("error");
          statusRef.current = "error";
          setErrorMessage(err?.message || "Unable to start browser speech recognition");
        }
        return;
      }

      if (!navigator.mediaDevices?.getUserMedia) {
        setStatus("error");
        statusRef.current = "error";
        setErrorMessage("Microphone capture is not supported in this browser");
        return;
      }

      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
      } catch (err) {
        setStatus("error");
        statusRef.current = "error";
        setErrorMessage(formatMicError(err));
        return;
      }
      streamRef.current = stream;

      const audioTrack = stream.getAudioTracks()[0];
      if (audioTrack) {
        audioTrack.onended = () => {
          if (statusRef.current === "recording" || statusRef.current === "connecting") {
            intentionalCloseRef.current = true;
            if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
              try {
                wsRef.current.send(JSON.stringify({ type: "stop" }));
              } catch {
                // ignore
              }
              wsRef.current.close();
            }
            wsRef.current = null;
            cleanupAudioPipeline();
            setStatus("error");
            statusRef.current = "error";
            setErrorMessage("Microphone disconnected or permission revoked during recording");
          }
        };
      }

      const useWs = capabilities?.websocket_supported !== false;
      transportRef.current = useWs ? "ws" : "http_chunk";
      setTransport(transportRef.current);

      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) {
          throw new Error("Web Audio API is unavailable in this browser");
        }
        const audioCtx = new AudioCtx({ sampleRate: TARGET_SAMPLE_RATE });
        audioCtxRef.current = audioCtx;
        if (audioCtx.state === "suspended") {
          await audioCtx.resume();
        }

        const source = audioCtx.createMediaStreamSource(stream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 256;
        analyserRef.current = analyser;

        const processor = audioCtx.createScriptProcessor(4096, 1, 1);
        processorRef.current = processor;

        const silentGain = audioCtx.createGain();
        silentGain.gain.value = 0;

        source.connect(analyser);
        analyser.connect(processor);
        processor.connect(silentGain);
        silentGain.connect(audioCtx.destination);

        processor.onaudioprocess = (event) => {
          if (statusRef.current !== "recording") return;
          try {
            const input = event.inputBuffer.getChannelData(0);
            const downsampled = downsampleFloat32(input, audioCtx.sampleRate, TARGET_SAMPLE_RATE);
            const rms = computeFloat32Rms(downsampled);
            setRmsLevel(Math.min(1, rms * 6));

            const int16 = float32ToInt16(downsampled);
            const frameDurationMs = (int16.length / TARGET_SAMPLE_RATE) * 1000;

            if (transportRef.current === "ws" && wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(int16.buffer);
            } else if (transportRef.current === "http_chunk") {
              handleHttpPcmFrame(int16, rms, frameDurationMs);
            }
          } catch (procErr) {
            setErrorMessage(procErr?.message || "Audio frame processing failed");
          }
        };

        if (useWs) {
          await new Promise((resolve, reject) => {
            const query = new URLSearchParams({
              language_mode: languageMode,
              model: model || "tiny",
            });
            const socket = new WebSocket(wsUrl(`/ws/transcribe?${query.toString()}`));
            wsRef.current = socket;
            let settled = false;

            const timeout = setTimeout(() => {
              if (!settled) {
                settled = true;
                try {
                  socket.close();
                } catch {
                  // ignore
                }
                reject(new Error("WebSocket handshake timed out while connecting to FastAPI"));
              }
            }, 10000);

            socket.onmessage = (evt) => {
              let msg;
              try {
                msg = JSON.parse(evt.data);
              } catch {
                return;
              }

              if (msg.type === "ready" && !settled) {
                settled = true;
                clearTimeout(timeout);
                setActiveProviderInfo({
                  provider: msg.provider || "faster-whisper",
                  model: msg.model_name || "tiny",
                });
                resolve();
                return;
              }

              if (msg.type === "error" && !settled) {
                settled = true;
                clearTimeout(timeout);
                reject(new Error(msg.message || "Whisper WebSocket initialization failed"));
                return;
              }

              if (msg.type === "partial") {
                setInterimText(msg.text || "");
                if (msg.detected_language) setDetectedLanguage(msg.detected_language);
              } else if (msg.type === "final") {
                appendFinalSegment(msg);
              } else if (msg.type === "error") {
                setErrorMessage(msg.message || "Audio processing error on server");
              }
            };

            socket.onerror = () => {
              if (!settled) {
                settled = true;
                clearTimeout(timeout);
                reject(new Error("WebSocket connection failed"));
              } else if (!intentionalCloseRef.current && statusRef.current === "recording") {
                setErrorMessage("WebSocket stream encountered a connection error");
              }
            };

            socket.onclose = (evt) => {
              if (!settled) {
                settled = true;
                clearTimeout(timeout);
                reject(new Error(`WebSocket closed before ready (code ${evt.code || 1006})`));
                return;
              }

              if (!intentionalCloseRef.current && statusRef.current === "recording") {
                cleanupAudioPipeline();
                wsRef.current = null;
                setInterimText("");
                setStatus("error");
                statusRef.current = "error";
                setErrorMessage(
                  `WebSocket connection lost (code ${evt.code || 1006}). Captured text was preserved`
                );
              }
            };
          });
        }

        setStatus("recording");
        statusRef.current = "recording";
        startTimer();
      } catch (err) {
        intentionalCloseRef.current = true;
        if (wsRef.current) {
          try {
            wsRef.current.close();
          } catch {
            // ignore
          }
          wsRef.current = null;
        }
        cleanupAudioPipeline();
        setStatus("error");
        statusRef.current = "error";
        setErrorMessage(err?.message || "Failed to initialize audio processing pipeline");
      }
    },
    [
      appendFinalSegment,
      capabilities,
      cleanupAudioPipeline,
      handleHttpPcmFrame,
      startBrowserSpeech,
    ]
  );

  const stop = useCallback(async () => {
    if (statusRef.current !== "recording" && statusRef.current !== "connecting") {
      return;
    }
    intentionalCloseRef.current = true;
    setStatus("finalizing");
    statusRef.current = "finalizing";

    if (speechRecRef.current) {
      try {
        speechRecRef.current.onend = null;
        speechRecRef.current.stop();
      } catch {
        // ignore
      }
      speechRecRef.current = null;
    }

    const socket = wsRef.current;
    if (socket) {
      await new Promise((resolve) => {
        if (socket.readyState !== WebSocket.OPEN) {
          resolve();
          return;
        }
        const timer = setTimeout(resolve, 4000);
        const origOnMessage = socket.onmessage;
        socket.onmessage = (evt) => {
          origOnMessage?.(evt);
          try {
            const msg = JSON.parse(evt.data);
            if (msg.type === "stopped") {
              clearTimeout(timer);
              resolve();
            }
          } catch {
            // ignore
          }
        };
        try {
          socket.send(JSON.stringify({ type: "stop" }));
        } catch {
          clearTimeout(timer);
          resolve();
        }
      });
      try {
        socket.close(1000, "Client stopped recording");
      } catch {
        // ignore
      }
      wsRef.current = null;
    } else if (transportRef.current === "http_chunk") {
      await flushHttpChunkBuffer(true);
    }

    cleanupAudioPipeline();
    setInterimText("");
    setStatus("idle");
    statusRef.current = "idle";
  }, [cleanupAudioPipeline, flushHttpChunkBuffer]);

  const resetTranscript = useCallback(() => {
    setSegments([]);
    setInterimText("");
    setElapsedSeconds(0);
    elapsedRef.current = 0;
    committedContextRef.current = "";
    segmentSeqRef.current = 0;
    httpChunksRef.current = [];
    httpPreRollRef.current = [];
    setErrorMessage("");
  }, []);

  const updateLanguageMidStream = useCallback((nextMode) => {
    languageModeRef.current = nextMode;
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "config", language_mode: nextMode }));
    }
  }, []);

  useEffect(
    () => () => {
      intentionalCloseRef.current = true;
      cleanupAudioPipeline();
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {
          // ignore
        }
      }
      if (speechRecRef.current) {
        try {
          speechRecRef.current.onend = null;
          speechRecRef.current.stop();
        } catch {
          // ignore
        }
      }
    },
    [cleanupAudioPipeline]
  );

  const fullText = segments.map((s) => s.text).join(" ").trim();

  return {
    status,
    transport,
    segments,
    setSegments,
    fullText,
    interimText,
    detectedLanguage,
    elapsedSeconds,
    rmsLevel,
    errorMessage,
    setErrorMessage,
    activeProviderInfo,
    analyserRef,
    start,
    stop,
    resetTranscript,
    updateLanguageMidStream,
  };
}
