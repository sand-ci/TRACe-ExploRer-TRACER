import { useEffect, useRef } from "react";

interface HelpDrawerProps {
  open: boolean;
  onClose: () => void;
  /** Observation-stream retention reported by the API, e.g. "10 days". */
  retention?: string | null;
}

export default function HelpDrawer({ open, onClose, retention }: HelpDrawerProps) {
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;

    closeButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="help-drawer-backdrop" role="presentation" onMouseDown={onClose}>
      <aside
        className="help-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="help-drawer-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="help-drawer-header">
          <div>
            <p className="eyebrow">TRACER v2 help</p>
            <h2 id="help-drawer-title">How to read the topology workspace</h2>
          </div>
          <button
            ref={closeButtonRef}
            className="secondary-button"
            type="button"
            onClick={onClose}
          >
            Close help
          </button>
        </header>

        <div className="help-drawer-body">
          <section>
            <h3>Start with the query rail</h3>
            <p>
              Choose the time window, coverage, topology level, address family, and
              optional source/destination context. Coverage keeps the busiest links
              until they carry that share of all observations; excluded edges are not
              kept as faded geometry. <strong>Auto</strong> (the default) shows every
              observed link (100%) once a site, netsite or IP is selected, because
              rare links such as a minority route or a reroute are often what you are
              looking for, and 90% for the unscoped overview, where the last 10% of
              observations add roughly two thirds of the links.
            </p>
          </section>

          <section>
            <h3>Investigate a site corridor</h3>
            <p>
              Choose a source and destination site, then load the corridor. The site
              list shows sites measured in the last two hours; any site ID can be typed,
              and the selected sites are resolved against your chosen window.
            </p>
            <p>
              Each site shows where its identity comes from: <strong>CRIC</strong>, a
              reviewed override, producer metadata, or a host-name / IP-only fallback.
              A fallback may be just one endpoint of a larger institution.
            </p>
            <p>
              <strong>AS paths</strong> group traces by the networks crossed. Several
              router-level variants on one AS path mean routing changed inside those
              networks (for example load balancing), not between them. Route variants
              are ranked by distinct traces across the whole window, and a ranking that
              hit its scan limit is labelled incomplete.
            </p>
            <p>
              Site, route and trace evidence comes from TRACER&apos;s observation stream
              {retention ? `, which keeps the last ${retention}` : ""}; each result says
              when a window reaches back further than the evidence.
              The page address records the corridor and window, so it can be shared.
            </p>
            <p>
              Links from ps-triage may select a <strong>netsite</strong> (for example
              AGLT2_UM): the producer&apos;s network-site label, narrower than the site
              that contains it. Only endpoints reporting that netsite are used;
              <strong> Use whole site</strong> widens to the parent site.
            </p>
          </section>

          <section>
            <h3>Did the route change?</h3>
            <p>
              <strong>Compare periods</strong> compares two time periods of the corridor,
              using only host pairs measured in both so a new or missing test host is
              not mistaken for a route change. Pick a preset, edit the periods, or click
              a timeline column to split the window there.
            </p>
            <p>
              The verdict separates an <strong>AS-path change</strong> (different networks
              crossed) from a <strong>router-level change</strong> inside the same networks.
              An item is gained or lost when it carries at least 5% of one period&apos;s
              traces and under 1% of the other&apos;s; smaller moves of 5 points or more
              are shown as shifted.
            </p>
            <p>
              The graph then shows every relationship from either period: green was seen
              only after, magenta only before, blue shifted share, grey unchanged. Gaps
              stay dashed. Each gained or lost item links to an authoritative raw trace.
            </p>
          </section>

          <section>
            <h3>Topology semantics</h3>
            <dl className="help-semantics">
              <div>
                <dt>
                  <i className="link-swatch observed" aria-hidden="true" />
                  Observed link
                </dt>
                <dd>Consecutive responding TTLs; rendered as a solid relationship.</dd>
              </div>
              <div>
                <dt>
                  <i className="link-swatch gap" aria-hidden="true" />
                  Gap relationship
                </dt>
                <dd>
                  One or more TTL replies are missing. Intermediate routers are unknown,
                  so this is never presented as a physical adjacency.
                </dd>
              </div>
              <div>
                <dt>
                  <i className="link-swatch active" aria-hidden="true" />
                  Selected path
                </dt>
                <dd>
                  The active edge, route, or trace is emphasized while unrelated topology
                  is dimmed.
                </dd>
              </div>
            </dl>
          </section>

          <section>
            <h3>Investigate from topology to evidence</h3>
            <ol>
              <li>Select a router, ASN, or relationship in the graph or left rail.</li>
              <li>
                Use the context inspector to confirm endpoints, counts, semantics, and
                RTT-to-hop values.
              </li>
              <li>
                For a relationship, use the evidence drawer below the graph to choose a
                canonical route, then a specific traceroute.
              </li>
              <li>
                Raw trace detail is authoritative for hop order, TTL gaps, and
                source-to-hop RTT values.
              </li>
            </ol>
          </section>

          <section>
            <h3>Important interpretation rules</h3>
            <ul>
              <li>RTT is source-to-hop RTT, not measured physical link latency.</li>
              <li>Missing TTLs never create synthetic routers or ordinary links.</li>
              <li>
                An incomplete trace never implies that the last responding hop is adjacent
                to the destination.
              </li>
              <li>
                ASN overview shows observed inter-AS transitions; arrows indicate
                transition direction.
              </li>
            </ul>
          </section>

          <section>
            <h3>Export</h3>
            <p>
              Export JSON saves the active query, selection identifiers, and returned
              topology response. It intentionally does not bundle authoritative raw
              trace-detail payloads.
            </p>
          </section>
        </div>
      </aside>
    </div>
  );
}
