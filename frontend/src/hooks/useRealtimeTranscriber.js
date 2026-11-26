import { useCallback, useEffect, useRef, useState } from "react";
import { wsUrl } from "../api/client";
import {
  computeFloat32Rms,
  downsampleFloat32,
  float32ToInt16,
} from "../utils/wavEncoder";

const TARGET_SAMPLE_RATE = 16000;

function formatMicError(err) {
  const name = err?.name || "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone permission was denied. Please allow microphone access in your browser site settings and try again.";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone was detected. Connect an audio input device and try again.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "Microphone is currently unavailable or in use by another application.";
  }
  if (name === "OverconstrainedError" || name === "ConstraintNotSatisfiedError") {
    return "Microphone does not support the requested audio constraints.";
  }
  if (name === "SecurityError") {
    return "Microphone access requires a secure context (HTTPS or localhost).";
  }
  return err?.message || "Unable to access microphone.";
}

export function useRealtimeTranscriber({ capabilities }) {
  const [status, setStatus] = useState("idle"); // idle | connecting | recording | finalizing | error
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
  const timerRef = useRef(null);

  const statusRef = useRef("idle");
  const intentionalCloseRef = useRef(false);
  const languageModeRef = useRef("multilingual");
  const elapsedRef = useRef(0);
  const segmentSeqRef = useRef(0);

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

  const start = useCallback(
    async ({ languageMode = "multilingual", model = "tiny" } = {}) => {
      setErrorMessage("");
      intentionalCloseRef.current = false;
      languageModeRef.current = languageMode;
      setDetectedLanguage(languageMode === "hinglish_latin" ? "hi-en" : languageMode);
      setStatus("connecting");
      statusRef.current = "connecting";

      if (!navigator.mediaDevices?.getUserMedia) {
        setStatus("error");
        statusRef.current = "error";
        setErrorMessage("Microphone capture is not supported in this browser.");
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
            setErrorMessage(
              "Microphone input was disconnected or permission was revoked during recording."
            );
          }
        };
      }

      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) {
          throw new Error("Web Audio API is unavailable in this browser.");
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

        // Route through zero-gain node so ScriptProcessor executes without mic loopback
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
            if (wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(int16.buffer);
            }
          } catch (procErr) {
            setErrorMessage(procErr?.message || "Audio frame processing failed.");
          }
        };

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
              reject(new Error("WebSocket handshake timed out while connecting to FastAPI."));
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
              reject(new Error(msg.message || "Faster-Whisper WebSocket initialization failed."));
              return;
            }

            if (msg.type === "partial") {
              setInterimText(msg.text || "");
              if (msg.detected_language) setDetectedLanguage(msg.detected_language);
            } else if (msg.type === "final") {
              appendFinalSegment(msg);
            } else if (msg.type === "error") {
              setErrorMessage(msg.message || "Audio processing error on server.");
            }
          };

          socket.onerror = () => {
            if (!settled) {
              settled = true;
              clearTimeout(timeout);
              reject(new Error("WebSocket connection failed. Verify FastAPI backend is running."));
            } else if (!intentionalCloseRef.current && statusRef.current === "recording") {
              setErrorMessage("WebSocket stream encountered a connection error.");
            }
          };

          socket.onclose = (evt) => {
            if (!settled) {
              settled = true;
              clearTimeout(timeout);
              reject(
                new Error(
                  `WebSocket closed before ready (code ${evt.code || 1006}). Check backend logs.`
                )
              );
              return;
            }

            if (!intentionalCloseRef.current && statusRef.current === "recording") {
              cleanupAudioPipeline();
              wsRef.current = null;
              setInterimText("");
              setStatus("error");
              statusRef.current = "error";
              setErrorMessage(
                `WebSocket connection lost (code ${evt.code || 1006}). Captured text above was preserved.`
              );
            }
          };
        });

        setStatus("recording");
        statusRef.current = "recording";
        if (timerRef.current) clearInterval(timerRef.current);
        timerRef.current = setInterval(() => {
          elapsedRef.current += 0.25;
          setElapsedSeconds(Number(elapsedRef.current.toFixed(1)));
        }, 250);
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
        setErrorMessage(err?.message || "Failed to initialize audio processing pipeline.");
      }
    },
    [appendFinalSegment, cleanupAudioPipeline]
  );

  const stop = useCallback(async () => {
    if (statusRef.current !== "recording" && statusRef.current !== "connecting") {
      return;
    }
    intentionalCloseRef.current = true;
    setStatus("finalizing");
    statusRef.current = "finalizing";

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
    }

    cleanupAudioPipeline();
    setInterimText("");
    setStatus("idle");
    statusRef.current = "idle";
  }, [cleanupAudioPipeline]);

  const resetTranscript = useCallback(() => {
    setSegments([]);
    setInterimText("");
    setElapsedSeconds(0);
    elapsedRef.current = 0;
    segmentSeqRef.current = 0;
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
    },
    [cleanupAudioPipeline]
  );

  const fullText = segments.map((s) => s.text).join(" ").trim();

  return {
    status,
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
