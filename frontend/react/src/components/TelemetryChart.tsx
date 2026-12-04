import { measurement } from '../utils/measurement';
import React, { useEffect, useRef } from 'react';
import { TelemetryItem } from '../types';

interface TelemetryChartProps {
  minerId: string;
  history: TelemetryItem[];
}

export const TelemetryChart: React.FC<TelemetryChartProps> = ({ minerId, history }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const w = canvas.width = canvas.parentElement?.clientWidth ? canvas.parentElement.clientWidth : 320;
    const h = canvas.height = 140;

    ctx.clearRect(0, 0, w, h);

    if (history.length === 0) {
      ctx.fillStyle = '#71717a';
      ctx.font = '12px "Inter", sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('No telemetry records available', w / 2, h / 2);
      return;
    }

    const points = [...history].reverse();
    const maxVal = Math.max(60.0, ...points.flatMap(p => p.co_ppm == null ? [] : [p.co_ppm]));

    // Threshold lines
    const y25 = h - (25.0 / maxVal) * (h - 20) - 10;
    const y50 = h - (50.0 / maxVal) * (h - 20) - 10;

    // 25 ppm line (warning)
    ctx.strokeStyle = 'rgba(234, 179, 8, 0.4)';
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(0, y25);
    ctx.lineTo(w, y25);
    ctx.stroke();

    // 50 ppm line (evacuation)
    ctx.strokeStyle = 'rgba(239, 68, 68, 0.5)';
    ctx.beginPath();
    ctx.moveTo(0, y50);
    ctx.lineTo(w, y50);
    ctx.stroke();
    ctx.setLineDash([]);

    // Trend line
    ctx.strokeStyle = '#3b82f6';
    ctx.lineWidth = 2;
    ctx.beginPath();

    const stepX = (w - 20) / Math.max(1, points.length - 1);
    let drawing = false;
    points.forEach((p, idx) => {
      if (p.co_ppm == null) { drawing = false; return; }
      const x = 10 + idx * stepX;
      const y = h - (p.co_ppm / maxVal) * (h - 20) - 10;
      if (!drawing) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
      drawing = true;
    });
    ctx.stroke();

    // Point dots
    points.forEach((p, idx) => {
      if (p.co_ppm == null) return;
      const x = 10 + idx * stepX;
      const y = h - (p.co_ppm / maxVal) * (h - 20) - 10;
      ctx.fillStyle = p.co_ppm >= 50 ? '#ef4444' : p.co_ppm >= 25 ? '#eab308' : '#3b82f6';
      ctx.beginPath();
      ctx.arc(x, y, 3, 0, Math.PI * 2);
      ctx.fill();
    });
  }, [history]);

  const latestCo = measurement(history[0]?.co_ppm, 1, ' ppm');

  return (
    <div className="chart-card">
      <div className="chart-header">
        <span className="chart-label">
          {minerId ? `${minerId} CO Concentration` : 'CO Concentration'}
        </span>
        <span className="chart-value mono" style={{ fontWeight: 600 }}>
          {latestCo}
        </span>
      </div>

      <canvas ref={canvasRef} style={{ display: 'block', width: '100%' }} />

      <div className="chart-footer">
        <span>Warning: 25 ppm</span>
        <span>Evacuation: 50 ppm</span>
      </div>
    </div>
  );
};
