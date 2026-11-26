import { useEffect, useRef } from "react";

export function WaveformVisualizer({ analyserRef, isRecording }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cssWidth = 520;
    const cssHeight = 64;
    canvas.width = cssWidth * dpr;
    canvas.height = cssHeight * dpr;

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    let animId = null;

    const render = () => {
      ctx.clearRect(0, 0, cssWidth, cssHeight);

      // Center calibration hairline
      ctx.fillStyle = "rgba(237, 237, 237, 0.08)";
      ctx.fillRect(0, cssHeight / 2 - 0.5, cssWidth, 1);

      const bars = 48;
      const gap = 4;
      const barWidth = (cssWidth - gap * (bars - 1)) / bars;

      let freqData = null;
      if (isRecording && analyserRef?.current) {
        freqData = new Uint8Array(analyserRef.current.frequencyBinCount);
        analyserRef.current.getByteFrequencyData(freqData);
      }

      for (let i = 0; i < bars; i += 1) {
        let ratio = 0.08;
        if (freqData) {
          const binIndex = Math.min(
            freqData.length - 1,
            Math.floor((i / bars) * (freqData.length * 0.7))
          );
          ratio = Math.max(0.08, freqData[binIndex] / 255);
        }

        const barHeight = Math.max(4, ratio * (cssHeight - 8));
        const x = i * (barWidth + gap);
        const y = (cssHeight - barHeight) / 2;

        if (isRecording) {
          ctx.fillStyle = ratio > 0.45 ? "#e5993e" : "#ededed";
        } else {
          ctx.fillStyle = "#3f3f46";
        }

        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, barHeight, 2);
        ctx.fill();
      }

      if (isRecording) {
        animId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      if (animId) cancelAnimationFrame(animId);
    };
  }, [analyserRef, isRecording]);

  return (
    <div className="waveform-wrap">
      <canvas
        ref={canvasRef}
        className="waveform-canvas"
        aria-label="Live microphone audio level meter"
      />
    </div>
  );
}
