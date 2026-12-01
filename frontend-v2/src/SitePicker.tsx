import { KeyboardEvent, useEffect, useId, useMemo, useState } from "react";

import { provenance } from "./siteIdentity";
import type { IdentitySource } from "./types";

export interface SiteOption {
  site_id: string;
  site_name: string;
  identity_source: IdentitySource;
  /** Extra searchable text: hosts, IPs, institutes, countries, netsites. */
  search: string[];
  /** Trace count shown beside the option (directory or measured corridor). */
  traces?: number;
  detail?: string;
}

interface SitePickerProps {
  label: string;
  value: string;
  options: SiteOption[];
  onChange: (siteId: string) => void;
  placeholder?: string;
  hint?: string;
  disabled?: boolean;
}

const MAX_VISIBLE = 40;

function optionMatches(option: SiteOption, needle: string): boolean {
  if (!needle) return true;
  if (option.site_id.toLowerCase().includes(needle)) return true;
  if (option.site_name.toLowerCase().includes(needle)) return true;
  return option.search.some((value) => value.toLowerCase().includes(needle));
}

/**
 * Accessible site combobox (WAI-ARIA combobox + listbox pattern).
 *
 * The list is the recent site directory, filtered in the browser. A typed
 * site_id that is not listed can still be used: selected sites are resolved
 * by the API against the actual investigation window, so a site that was quiet
 * in the recent directory window remains investigable.
 */
export default function SitePicker({
  label,
  value,
  options,
  onChange,
  placeholder,
  hint,
  disabled = false,
}: SitePickerProps) {
  const baseId = useId();
  const inputId = `${baseId}-input`;
  const listId = `${baseId}-list`;
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  const selected = options.find((option) => option.site_id === value) ?? null;

  useEffect(() => {
    // Reflect external value changes (deep links, swap, clear) in the input.
    setQuery(value ? selected?.site_name ?? value : "");
  }, [value, selected?.site_name]);

  const needle = query.trim().toLowerCase();
  const showingSelection = Boolean(value) && query === (selected?.site_name ?? value);
  const matches = useMemo(
    () => options.filter((option) => optionMatches(option, showingSelection ? "" : needle)),
    [options, needle, showingSelection],
  );
  const visible = matches.slice(0, MAX_VISIBLE);
  const typedId = query.trim();
  const offerTyped =
    Boolean(typedId) &&
    !showingSelection &&
    !options.some((option) => option.site_id.toLowerCase() === typedId.toLowerCase());
  const rowCount = visible.length + (offerTyped ? 1 : 0);

  function choose(siteId: string) {
    onChange(siteId);
    setOpen(false);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((current) => Math.min(current + 1, Math.max(0, rowCount - 1)));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((current) => Math.max(current - 1, 0));
    } else if (event.key === "Enter") {
      if (!open || rowCount === 0) return;
      event.preventDefault();
      if (active < visible.length) choose(visible[active].site_id);
      else if (offerTyped) choose(typedId);
    } else if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        setOpen(false);
      }
    }
  }

  const selectedProvenance = selected ? provenance(selected.identity_source) : null;

  return (
    <div className="site-picker">
      <label htmlFor={inputId}>{label}</label>
      <div className="site-picker-field">
        <input
          id={inputId}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={listId}
          aria-activedescendant={open && rowCount > 0 ? `${listId}-${active}` : undefined}
          autoComplete="off"
          spellCheck={false}
          disabled={disabled}
          value={query}
          placeholder={placeholder}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
        {value && (
          <button
            className="text-button site-picker-clear"
            type="button"
            aria-label={`Clear ${label.toLowerCase()}`}
            onClick={() => {
              onChange("");
              setQuery("");
            }}
          >
            Clear
          </button>
        )}
      </div>

      {open && !disabled && (
        <ul id={listId} className="site-picker-list" role="listbox" aria-label={`${label} options`}>
          {visible.map((option, index) => {
            const badge = provenance(option.identity_source);
            return (
              <li
                key={option.site_id}
                id={`${listId}-${index}`}
                role="option"
                aria-selected={index === active}
                className={`site-picker-option ${index === active ? "active" : ""}`}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(index)}
                onClick={() => choose(option.site_id)}
              >
                <span className="site-picker-name">
                  <strong>{option.site_name}</strong>
                  {option.site_name !== option.site_id && <code>{option.site_id}</code>}
                </span>
                <span className="site-picker-meta">
                  <span className={`provenance-badge ${badge.tone}`} title={badge.description}>
                    {badge.short}
                  </span>
                  {option.traces !== undefined && (
                    <span>{option.traces.toLocaleString()} traces</span>
                  )}
                  {option.detail && <span>{option.detail}</span>}
                </span>
              </li>
            );
          })}
          {offerTyped && (
            <li
              id={`${listId}-${visible.length}`}
              role="option"
              aria-selected={active === visible.length}
              className={`site-picker-option typed ${active === visible.length ? "active" : ""}`}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActive(visible.length)}
              onClick={() => choose(typedId)}
            >
              <span className="site-picker-name">
                Use site ID <code>{typedId}</code>
              </span>
              <span className="site-picker-meta">
                <span>not in the recent directory; resolved against the selected window</span>
              </span>
            </li>
          )}
          {rowCount === 0 && (
            <li className="site-picker-empty" role="presentation">
              No sites match “{query}”.
            </li>
          )}
          {matches.length > MAX_VISIBLE && (
            <li className="site-picker-empty" role="presentation">
              Showing {MAX_VISIBLE} of {matches.length.toLocaleString()} matches; type to narrow.
            </li>
          )}
        </ul>
      )}

      {selected && selectedProvenance ? (
        <p className="site-picker-hint">
          <span className={`provenance-badge ${selectedProvenance.tone}`} title={selectedProvenance.description}>
            {selectedProvenance.short}
          </span>{" "}
          <code>{selected.site_id}</code>
          {selected.detail ? ` · ${selected.detail}` : ""}
        </p>
      ) : value ? (
        <p className="site-picker-hint">
          <code>{value}</code> · not in the recent directory; resolved when loaded
        </p>
      ) : hint ? (
        <p className="site-picker-hint">{hint}</p>
      ) : null}
    </div>
  );
}
