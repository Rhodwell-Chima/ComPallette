import type { LocationEvidence, LocationProjection, ObservationMetadata } from '../types';

export const observationTimestamp = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 && value <= 8.64e15;
export const knownAge = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0;

export function projectionIsCurrent(flag: boolean | undefined, captured: unknown, age: unknown, maximumAge = 60_000) {
  return flag === true && observationTimestamp(captured) && knownAge(age) && age <= maximumAge;
}

export function trustedObservation(value: ObservationMetadata) {
  return value.authenticated === true && value.time_quality === 'TRUSTED'
    && value.clock_quality === 'SIGNED_SYNC' && observationTimestamp(value.captured_at_ms)
    && knownAge(value.observation_age_ms);
}

export function isCurrentObservation(value: ObservationMetadata, maximumAge = 60_000) {
  return value.is_current === true && trustedObservation(value) && value.observation_age_ms! <= maximumAge;
}

export function locationObservation(value: LocationProjection): ObservationMetadata {
  return {
    ...value,
    captured_at_ms: value.location_captured_at_ms !== undefined ? value.location_captured_at_ms : value.captured_at_ms,
    observation_age_ms: value.location_observation_age_ms !== undefined ? value.location_observation_age_ms : value.observation_age_ms,
    is_current: value.location_is_current !== undefined ? value.location_is_current : value.is_current,
  };
}

export function currentLocation(value: LocationProjection) {
  const location = locationObservation(value);
  // Node projections have their own authoritative current flag; detailed
  // location observations additionally carry authentication/time provenance.
  return value.location_is_current !== undefined
    ? projectionIsCurrent(value.location_is_current, location.captured_at_ms, location.observation_age_ms, 45_000)
    : isCurrentObservation(location) && location.observation_age_ms! <= 45_000;
}

export function qualifiedEvidence(evidence: LocationEvidence | undefined, current: boolean): LocationEvidence {
  if ((evidence === 'CURRENT' || evidence === 'CONFIRMED') && !current) return 'LAST_KNOWN';
  return evidence ?? 'UNKNOWN';
}

export function ageLabel(age: number | null | undefined) {
  if (!knownAge(age)) return 'Observation age unknown';
  return age < 1000 ? 'Observation age under 1 s' : age < 60_000 ? `Observation age ${Math.floor(age / 1000)} s`
    : `Observation age ${Math.floor(age / 60_000)} min`;
}

export function ObservationText({ observation, formatTime, maximumAge = 60_000 }: {
  observation: ObservationMetadata; formatTime?: (value: number) => string; maximumAge?: number;
}) {
  const captured = observationTimestamp(observation.captured_at_ms) ? observation.captured_at_ms : null;
  const current = isCurrentObservation(observation, maximumAge);
  return <span className="observation-evidence">
    {current ? 'Current observation' : 'Historical observation'}
    {' · '}{observation.time_quality === 'INVALID_FUTURE' ? 'Invalid future capture time'
      : observation.clock_quality === 'UNSYNCHRONIZED' || observation.time_quality === 'UNSYNCHRONIZED' ? 'Clock unsynchronized'
      : captured === null ? 'Capture time unknown' : <>Captured <time dateTime={new Date(captured).toISOString()}>
        {formatTime ? formatTime(captured) : new Date(captured).toLocaleString()}
      </time></>}
    {' · '}{ageLabel(observation.observation_age_ms)}
    {' · '}As of last refresh
  </span>;
}
