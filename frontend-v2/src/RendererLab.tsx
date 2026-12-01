import { useMemo, useState } from "react";

import TopologyGraph, { type RendererTelemetry } from "./TopologyGraph";
import {
  buildRendererLabTopology,
  rendererLabProfiles,
  type RendererLabProfile,
} from "./rendererFixtures";

function initialProfile(): RendererLabProfile {
  const requested = new URLSearchParams(window.location.search).get("renderer_lab");
  return rendererLabProfiles.some((profile) => profile.id === requested)
    ? (requested as RendererLabProfile)
    : "semantic";
}

export default function RendererLab() {
  const [profile, setProfile] = useState<RendererLabProfile>(initialProfile);
  const [generation, setGeneration] = useState(0);
  const [telemetry, setTelemetry] = useState<RendererTelemetry | null>(null);

  const data = useMemo(() => buildRendererLabTopology(profile), [profile, generation]);
  const profileInfo = rendererLabProfiles.find((item) => item.id === profile)!;

  const deviceMemory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory;

  function changeProfile(next: RendererLabProfile) {
    setTelemetry(null);
    setProfile(next);
    const params = new URLSearchParams(window.location.search);
    params.set("renderer_lab", next);
    window.history.replaceState({}, "", `${window.location.pathname}?${params.toString()}`);
  }

  return (
    <main className="app-shell renderer-lab">
      <header className="renderer-lab-header">
        <div>
          <p className="eyebrow">TRACER v2 renderer validation lab</p>
          <h1>Sigma / Graphology acceptance harness</h1>
          <p className="lede">
            Deterministic semantic and scale fixtures for browser-side renderer validation.
            This mode does not call Elasticsearch or the FastAPI topology endpoint.
          </p>
        </div>
        <a className="lab-exit-link" href={window.location.pathname}>
          Exit lab
        </a>
      </header>

      <section className="panel renderer-lab-controls">
        <label>
          Validation profile
          <select
            value={profile}
            onChange={(event) => changeProfile(event.target.value as RendererLabProfile)}
          >
            {rendererLabProfiles.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>

        <div className="renderer-lab-profile">
          <span className="metric-label">Fixture size</span>
          <strong>
            {profileInfo.nodes.toLocaleString()} nodes · {profileInfo.edges.toLocaleString()} edges
          </strong>
          <span>{profileInfo.purpose}</span>
        </div>

        <button
          type="button"
          className="secondary-button"
          onClick={() => {
            setTelemetry(null);
            setGeneration((value) => value + 1);
          }}
        >
          Recreate graph
        </button>
      </section>

      <section className="renderer-lab-evidence">
        <article className="metric">
          <span>Browser</span>
          <strong>{navigator.userAgent}</strong>
        </article>
        <article className="metric">
          <span>Logical CPU cores</span>
          <strong>{navigator.hardwareConcurrency || "unknown"}</strong>
        </article>
        <article className="metric">
          <span>Reported device memory</span>
          <strong>{deviceMemory ? `${deviceMemory} GiB` : "not exposed"}</strong>
        </article>
      </section>

      {telemetry && (
        <section className="renderer-lab-evidence">
          <article className="metric">
            <span>Graph build</span>
            <strong>{telemetry.graphBuildMs.toFixed(1)} ms</strong>
          </article>
          <article className="metric">
            <span>Sigma initialize</span>
            <strong>{telemetry.rendererInitMs.toFixed(1)} ms</strong>
          </article>
          <article className="metric">
            <span>Worker layout run</span>
            <strong>{telemetry.layoutRunMs.toFixed(0)} ms</strong>
          </article>
        </section>
      )}

      <TopologyGraph key={`generation-${generation}`} data={data} onTelemetry={setTelemetry} />

      <section className="panel renderer-lab-checklist">
        <h2>Manual acceptance checks</h2>
        <div className="renderer-lab-check-grid">
          <span>□ pan and zoom stay responsive</span>
          <span>□ hover labels remain sparse</span>
          <span>□ node selection dims unrelated context</span>
          <span>□ Fit graph resets the viewport</span>
          <span>□ semantic fixture gap is dashed</span>
          <span>□ source is cyan and destination is orange</span>
          <span>□ repeated profile changes do not steadily increase memory</span>
          <span>□ browser remains usable while ForceAtlas2 runs</span>
        </div>
      </section>
    </main>
  );
}
