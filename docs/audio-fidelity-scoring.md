# Offline audio fidelity scoring

`fidelity-v1` provides deterministic, offline, reference-aligned evidence for
supported MIDI-to-audio candidates. It is an admission check, not a general
audio-quality or musical-taste score. See
[audio configuration](audio-config-skeleton.md#offline-fidelity-scoring-profile)
for its disabled-by-default profile and support matrix.

## Direct reference requirements

Target derivation consumes the exact renderer-input MIDI bytes together with a
path, SHA-256 digest, byte size, and kind. Type 0 and type 1 PPQN MIDI are
supported. The reference must contain deterministically paired notes; ambiguous
overlap, unmatched notes, unreleased sustain, unsupported lifetime controls,
or contradictory tempo/tuning evidence is rejected. Candidate audio is not an
input to target derivation.

When the renderer-input MIDI differs from the admitted original, every step
must be connected by digest-bound transformation provenance. Target times come
from the final renderer-input MIDI—not from the pre-expressivization Score.

An admitted RenderPackage can prove more than a standalone MIDI file. Its
private snapshot binds and cross-checks `score.json`, `structure.json`,
`tuning.json`, `manifest.json`, the original MIDI, reconciliation evidence, and
optional BeatState bytes. Package roles are authoritative only while each
renderer source-track identity remains linked to the reconciled original track.

For imported MIDI, role mappings are explicit caller declarations. Track names,
programs, and caller labels do not manufacture Score provenance or controlled
tuning intent. Imported references therefore record those evidence limits even
when event-level channel pitch can be represented.

The generated sidecar uses schema `aimusic.audio-fidelity-targets/1` and binds:

- `renderer_input`, `original`, and ordered `transformations` identities;
- MIDI type and ticks per beat;
- per-note onset, release, sustain-expanded sounding end, track, role, drum key,
  and supported event-pitch state;
- source-track records and exact-tick onset groups; and
- explicit limitations.

Canonical bytes and their SHA-256 digest are independent of candidate audio.

## Metric states

The complete metric-state vocabulary is: `passed`, `failed`, `unmeasured`, and
`not_applicable`.

- `passed`: a supported finite measurement satisfies its declared hard floor.
- `failed`: a supported finite measurement violates its hard floor.
- `unmeasured`: the metric could not make a supported claim for this artifact.
- `not_applicable`: the metric does not apply to the declared artifact domain.

Required evidence that is absent, malformed, non-finite, `unmeasured`, or
`not_applicable` cannot be admitted. A weighted value never changes that
decision.

## Rhythm evidence means onset fidelity

The rhythm metric compares independently detected candidate-audio onset times
with onset groups derived from the exact MIDI sent to the renderer. Matching is
one-to-one within the configured onset tolerance. Its precision, recall, and
F-score therefore answer only whether expected attacks occurred at the expected
times and whether unsupported extra attacks appeared.

The metric does **not** claim that groove feels good, timing is stylistically
appropriate, instruments are recognizable, a mix is balanced, or audio has
production/mastering quality. It does not measure CLAP similarity, FAD,
polyphonic transcription, or aesthetics. Silence and truncated media cannot be
promoted to passing evidence, and unsupported analysis remains explicitly
`unmeasured`.

The report binds the onset tolerance, numerical epsilon, analysis identity,
raw true-positive/false-positive/false-negative counts, hard floor, metric
state, and input digests. Those fields—not prose or a listening impression—are
the authoritative rhythm-fidelity evidence.
