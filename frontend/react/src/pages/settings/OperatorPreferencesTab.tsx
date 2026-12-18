import { useState, useEffect } from 'react';
import {
  Check,
  Info,
  Moon,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { usePlatform } from '../../platform/PlatformContext';
import { FormField, Select } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import { playSyntheticAlertSound } from './audio';

export interface WorkstationPrefs {
  themeMode: 'light' | 'dark' | 'high-contrast';
  density: 'compact' | 'comfortable';
  reducedMotion: boolean;
  alertChimeEnabled: boolean;
  alertVolume: number;
  alertRepeatInterval: number;
  telemetryRefreshRate: number;
}

const STORAGE_KEY = 'compallette_workstation_prefs';

function loadStoredPrefs(currentTheme: 'light' | 'dark'): WorkstationPrefs {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        themeMode: parsed.themeMode ?? currentTheme,
        density: parsed.density ?? 'comfortable',
        reducedMotion: parsed.reducedMotion ?? false,
        alertChimeEnabled: parsed.alertChimeEnabled ?? true,
        alertVolume: parsed.alertVolume ?? 0.7,
        alertRepeatInterval: parsed.alertRepeatInterval ?? 30,
        telemetryRefreshRate: parsed.telemetryRefreshRate ?? 15,
      };
    }
  } catch {
    // fallback below
  }
  return {
    themeMode: currentTheme,
    density: 'comfortable',
    reducedMotion: false,
    alertChimeEnabled: true,
    alertVolume: 0.7,
    alertRepeatInterval: 30,
    telemetryRefreshRate: 15,
  };
}

export function OperatorPreferencesTab({
  onDirtyChange,
}: {
  onDirtyChange?: (isDirty: boolean) => void;
}) {
  const { theme, toggleTheme } = usePlatform();
  const [initialPrefs, setInitialPrefs] = useState<WorkstationPrefs>(() => loadStoredPrefs(theme));
  const [prefs, setPrefs] = useState<WorkstationPrefs>(initialPrefs);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  // Check dirty state
  const isDirty = JSON.stringify(prefs) !== JSON.stringify(initialPrefs);

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  const handleSave = () => {
    setIsSaving(true);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
      // Sync theme with PlatformContext if user changed it in tab
      if (prefs.themeMode !== 'high-contrast' && prefs.themeMode !== theme) {
        toggleTheme();
      }
      setInitialPrefs(prefs);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } finally {
      setIsSaving(false);
    }
  };

  const handleTestAudio = () => {
    playSyntheticAlertSound(prefs.alertVolume);
  };

  return (
    <div className="settings-tab-content">
      <div className="settings-section-header">
        <div>
          <h2 className="settings-section-title">Workstation Preferences</h2>
          <p className="settings-section-desc">
            Local control-room terminal display settings, emergency audio chimes, and live polling cadence.
          </p>
        </div>
        {isDirty && <span className="status-pill warning">Unsaved Changes</span>}
      </div>

      <div className="callout-muted">
        <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          Preferences here apply only to <strong>this workstation browser</strong> and do not alter other operators or site hardware thresholds.
        </span>
      </div>

      {/* Display & Ergonomics */}
      <section className="settings-divider-section" aria-labelledby="prefs-display-heading">
        <div className="settings-divider-section-header">
          <h3 id="prefs-display-heading">Display &amp; Ergonomics</h3>
          <p>Tailor the cockpit interface for high-ambient daylight or darkened control rooms.</p>
        </div>

        <div className="grid gap-4">
          <div className="settings-field-row">
            <label className="field-meta">
              <strong>Color Theme</strong>
              <span>Controls surface luminosity and data contrast across all pages.</span>
            </label>
            <div className="segmented" style={{ margin: 0 }}>
              <button
                type="button"
                className={prefs.themeMode === 'light' ? 'active' : ''}
                onClick={() => setPrefs(p => ({ ...p, themeMode: 'light' }))}
              >
                <Sun size={14} aria-hidden="true" /> Light
              </button>
              <button
                type="button"
                className={prefs.themeMode === 'dark' ? 'active' : ''}
                onClick={() => setPrefs(p => ({ ...p, themeMode: 'dark' }))}
              >
                <Moon size={14} aria-hidden="true" /> Dark
              </button>
              <button
                type="button"
                className={prefs.themeMode === 'high-contrast' ? 'active' : ''}
                onClick={() => setPrefs(p => ({ ...p, themeMode: 'high-contrast' }))}
              >
                High Contrast
              </button>
            </div>
          </div>

          <div className="settings-field-row">
            <label className="field-meta">
              <strong>Information Density</strong>
              <span>Compact mode tightens table row height for multi-monitor layouts.</span>
            </label>
            <div className="segmented" style={{ margin: 0 }}>
              <button
                type="button"
                className={prefs.density === 'comfortable' ? 'active' : ''}
                onClick={() => setPrefs(p => ({ ...p, density: 'comfortable' }))}
              >
                Comfortable
              </button>
              <button
                type="button"
                className={prefs.density === 'compact' ? 'active' : ''}
                onClick={() => setPrefs(p => ({ ...p, density: 'compact' }))}
              >
                Compact
              </button>
            </div>
          </div>

          <div className="settings-field-row">
            <label className="field-meta" htmlFor="preferences-reduced-motion">
              <strong>Reduced Motion</strong>
              <span>Disables smooth 3D camera sweeps and fluid graph transitions.</span>
            </label>
            <label className="toggle-switch">
              <input
                type="checkbox"
                id="preferences-reduced-motion"
                checked={prefs.reducedMotion}
                onChange={(e) => setPrefs(p => ({ ...p, reducedMotion: e.target.checked }))}
              />
              <span className="toggle-slider" />
            </label>
          </div>
        </div>
      </section>

      {/* Audio & Polling */}
      <section className="settings-divider-section" aria-labelledby="prefs-acoustics-heading">
        <div className="settings-divider-section-header">
          <h3 id="prefs-acoustics-heading">Acoustic Alarms &amp; Polling</h3>
          <p>Web Audio emergency alerts and background telemetry refresh cadence.</p>
        </div>

        <div className="grid gap-4">
          <div className="settings-field-row">
            <label className="field-meta" htmlFor="preferences-alert-chime">
              <strong>Emergency Alert Chime</strong>
              <span>Plays a high-priority synthetic buzzer when critical events arrive.</span>
            </label>
            <label className="toggle-switch">
              <input
                type="checkbox"
                id="preferences-alert-chime"
                checked={prefs.alertChimeEnabled}
                onChange={(e) => setPrefs(p => ({ ...p, alertChimeEnabled: e.target.checked }))}
              />
              <span className="toggle-slider" />
            </label>
          </div>

          <div className="settings-field-row">
            <label className="field-meta" htmlFor="preferences-buzzer-volume">
              <strong className="tabular-nums">Buzzer Volume ({Math.round(prefs.alertVolume * 100)}%)</strong>
              <span>Speaker output level for synthesized emergency alerts.</span>
            </label>
            <div className="grid gap-2">
              <div className="flex items-center gap-3 min-w-[220px]">
                <VolumeX size={15} className="text-[var(--muted)]" aria-hidden="true" />
                <input
                  type="range"
                  id="preferences-buzzer-volume"
                  min="0.1"
                  max="1.0"
                  step="0.05"
                  value={prefs.alertVolume}
                  onChange={(e) => setPrefs(p => ({ ...p, alertVolume: Number(e.target.value) }))}
                  disabled={!prefs.alertChimeEnabled}
                  style={{ flex: 1 }}
                />
                <Volume2 size={15} className="text-[var(--muted)]" aria-hidden="true" />
                <button
                  type="button"
                  className="button secondary cp-btn-compact"
                  onClick={handleTestAudio}
                  disabled={!prefs.alertChimeEnabled}
                >
                  Test Sound
                </button>
              </div>
              <div className="capsule-meter" aria-hidden="true">
                <div
                  className="capsule-meter-fill"
                  style={{ width: `${prefs.alertChimeEnabled ? Math.round(prefs.alertVolume * 100) : 0}%` }}
                />
              </div>
            </div>
          </div>

          <div className="settings-grid-2">
            <FormField
              label="Alarm Repeat Cadence"
              helperText="Repeats until acknowledged by an operator"
            >
              <Select
                value={prefs.alertRepeatInterval}
                onChange={(e) => setPrefs(p => ({ ...p, alertRepeatInterval: Number(e.target.value) }))}
                disabled={!prefs.alertChimeEnabled}
                options={[
                  { value: 15, label: 'Every 15 seconds' },
                  { value: 30, label: 'Every 30 seconds (Standard)' },
                  { value: 60, label: 'Every 60 seconds' },
                  { value: 120, label: 'Every 2 minutes' },
                ]}
              />
            </FormField>

            <FormField
              label="Live Refresh Interval"
              helperText="Background React Query telemetry cadence"
            >
              <Select
                value={prefs.telemetryRefreshRate}
                onChange={(e) => setPrefs(p => ({ ...p, telemetryRefreshRate: Number(e.target.value) }))}
                options={[
                  { value: 5, label: '5 seconds (Incident Mode)' },
                  { value: 10, label: '10 seconds (Active Shift)' },
                  { value: 15, label: '15 seconds (Standard Default)' },
                  { value: 30, label: '30 seconds (Conserving)' },
                  { value: 0, label: 'Manual Refresh Only' },
                ]}
              />
            </FormField>
          </div>
        </div>
      </section>

      {/* Save Action Footer */}
      <div className="settings-action-bar">
        {saveSuccess && (
          <span className="save-feedback-message">
            <Check size={14} /> Workstation preferences saved successfully.
          </span>
        )}
        <LoadingButton
          className="button primary"
          onClick={handleSave}
          isLoading={isSaving}
          disabled={!isDirty}
        >
          Save Preferences
        </LoadingButton>
      </div>
    </div>
  );
}
