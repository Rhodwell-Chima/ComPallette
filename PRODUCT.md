# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Control-room safety operators & shift supervisors** (equal primary): Monitor live personnel and asset zone occupancy, environmental telemetry, gateway health, and execute alert remediation during active shifts in GPS-denied sites.
- **Field commissioning engineers & technicians** (equal primary): Enroll and commission gateways and wearable/anchor nodes, inspect link and storage health, and diagnose hardware or uplink issues in the field.

## Product Purpose

ComPallette is an on-site industrial safety platform for personnel and asset zone tracking, truthful environmental monitoring, and resilient store-and-forward telemetry in subterranean and GPS-denied environments (with mining as the initial production context). Success means operators and commissioning engineers can verify live zone occupancy, resolve safety alerts with keyboard-accessible workflows, trust every displayed measurement and evidence state, and diagnose or commission devices reliably across intermittent mesh or uplink outages.

## Positioning

- **Direct-anchor zone evidence & relay non-inheritance**: Wearable location requires a direct RF link (`hop = 1`) to a qualified stationary anchor; mesh relays carry packets without transferring their own physical zone to originating wearables.
- **Truthful sensing**: Environmental channels preserve canonical physical units (°C, %, Pa, Ω, and legacy MQ-7 CO ppm) without cross-channel substitution or fabricated readings; unavailable channels remain explicitly unavailable, while valid zero readings remain measurements.
- **Bounded store-and-forward safety retention**: Priority events are retained on LittleFS and retried until verified by an HMAC-signed database-persistence proof, rather than deleting on mesh or broker acceptance.

## Operating Context

- Subterranean and GPS-denied industrial environments (mining initial context) running an on-site Django REST + PostgreSQL backend, HTTP/REST or MQTT/TLS gateway uplinks, and ESP32 / ESP32-S3 mesh hardware.
- The React/TypeScript/Vite web cockpit (`frontend/react/`) polls live state on a 5-second cadence and provides views for dashboard overview, personnel, assets, environment, infrastructure, gateways, alerts, entity details, settings, and an experimental 3D twin.
- Field commissioning and maintenance workflows span SoftAP captive portal setup, interactive serial CLI (115200 baud), and `/device-trust.json` / `/gateway-credentials.json` enrollment.

## Capabilities and Constraints

- **Location evidence states**: Distinguishes `CURRENT`, `CONFIRMED`, `TRANSITIONING`, `AMBIGUOUS`, `LAST_KNOWN`, `ESTIMATED`, and `UNKNOWN`, keeping source and simulation metadata separate. `CURRENT` wearable location requires qualified direct infrastructure and a trustworthy capture age of at most 45 seconds.
- **Canonical environmental units**: Temperature (°C), Relative Humidity (%), Barometric Pressure (Pa), Gas Resistance (Ω), and Carbon Monoxide (ppm, legacy MQ-7 hardware only; BME688 gas resistance never populates CO ppm).
- **Retention & frame limits**: Pilot targets of 120 retained priority events per gateway, 12 per originating wearable, 2,048-byte max frame, and >= 128 KiB free LittleFS reserve.
- **Security & multi-site isolation**: Packet envelopes require installation UUID (`COMPALLETTE_INSTALLATION_ID`) and boot nonce; gateway uplinks validate against `GatewayRegistration`.
- **Open / undecided gates**: Physical hardware, storage (`ffat`/`spiffs` partition alignment on Feather ESP32-S3), battery, radio, and site acceptance gates remain open.

## Brand Commitments

- **Product name**: `ComPallette` (double-t), distinct from the repository folder name `ComPallete`.
- **Voice & tone**: Truthful-first, clinical/industrial clarity—never fabricate readings, smooth over uncertainty, or present unverified status as confirmed.

## Evidence on Hand

- `README.md`: System operating model, hardware profiles, and verification summary.
- `docs/pilot-hardening.md` and `docs/pilot-goal-f-handoff.md`: Bounded-pilot implementation register, database capacity, recovery, and offline queue/partition audits.
- Software verification suites in repository: Django REST (`manage.py test`), Vitest (`frontend/react/npm test`), Playwright (`tests/navigation`, `tests/dashboard`), and Arduino CLI firmware build.
- **Explicit absences**: Physical hardware, storage, battery, radio, and site acceptance evidence remain open and must not be fabricated or implied as passed.

## Product Principles

1. **Truthfulness over smoothness**: Never interpolate, fabricate, or mask missing/stale telemetry or ambiguous location evidence.
2. **Equal-footing dual workflow**: Serve both live shift safety monitoring and field commissioning/diagnostics cleanly without burying either.
3. **Resilience under degraded links**: Surface offline buffering, capture age, and persistence-proof status clearly so users know what is live versus retained.
4. **Control-room ergonomics first**: Prioritize rapid scanability, low-glare legibility, and full keyboard operability for high-stakes alert remediation.

## Accessibility & Inclusion

- High-contrast, low-glare visibility suited to control-room monitoring conditions.
- Full keyboard navigation for alert remediation and primary cockpit workflows.
