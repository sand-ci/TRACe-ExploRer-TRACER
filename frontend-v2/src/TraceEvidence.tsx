import type { TraceDetailResponse } from "./types";

/**
 * Authoritative raw-trace evidence: ordered TTL replies with explicit no-reply
 * rows for missing TTLs. Gaps are shown as gaps and incomplete traces never
 * gain a final relationship to the destination.
 */
export default function TraceEvidence({ detail }: { detail: TraceDetailResponse }) {
  return (
    <div className="trace-detail">
      <div className="trace-detail-summary">
        <span>{detail.ipv6 ? "IPv6" : "IPv4"}</span>
        <span>{detail.destination_reached ? "Destination reached" : "Incomplete trace"}</span>
        <span>
          {detail.source.authoritative
            ? "Raw source authoritative"
            : "Reconstructed from observations (representative trace)"}
        </span>
      </div>

      {!detail.destination_reached && (
        <p className="trace-warning">
          No final hop-to-destination relationship is inferred for this incomplete trace.
        </p>
      )}

      <ol className="hop-list">
        {detail.hops.map((hop, index) => {
          const relationship = detail.relationships[index];
          const missingTtls =
            relationship && relationship.missing_hops > 0
              ? Array.from(
                  { length: relationship.missing_hops },
                  (_, offset) => relationship.from_ttl + offset + 1,
                )
              : [];

          return (
            <li key={`${hop.ttl}-${hop.ip}-${index}`}>
              {relationship && (
                <div className={`hop-relationship ${relationship.adjacency}`}>
                  <span>{relationship.adjacency}</span>
                  {relationship.missing_hops > 0 && (
                    <strong>
                      {relationship.missing_hops} missing hop
                      {relationship.missing_hops === 1 ? "" : "s"}
                    </strong>
                  )}
                </div>
              )}

              {missingTtls.map((ttl) => (
                <div
                  className="hop-card missing-hop-card"
                  key={`missing-${relationship?.from_ttl}-${ttl}`}
                  aria-label={`TTL ${ttl} no reply`}
                >
                  <strong>TTL {ttl}</strong>
                  <code>No reply</code>
                  <span>ASN unknown</span>
                  <span>Source RTT unavailable</span>
                </div>
              ))}

              <div className="hop-card">
                <strong>TTL {hop.ttl}</strong>
                <code>{hop.ip}</code>
                <span>ASN {hop.asn ?? "unknown"}</span>
                <span>
                  Source RTT {hop.rtt_ms === null ? "unknown" : `${hop.rtt_ms.toFixed(3)} ms`}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
